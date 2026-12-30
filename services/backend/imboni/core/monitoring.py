"""Measures a running service and writes the sums down every few seconds.

Only numbers and kinds of errors: nothing that a company wrote, and no company's name."""

import asyncio
import logging
import resource
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from imboni.core.db import Pool

log = logging.getLogger("imboni")
Service = Literal["company_api", "platform_api", "engine"]
EVERY_SECONDS = 15
# Milliseconds. The last place counts everything slower.
STEPS = (10, 25, 50, 100, 250, 500, 1000, 2500, 5000)
_PLACES = 200


@dataclass
class _Minute:
    requests: int = 0
    refused: int = 0
    limited: int = 0
    errors: int = 0
    took: list[int] = field(default_factory=lambda: [0] * (len(STEPS) + 1))


def percentile(took: list[int], share: float) -> int | None:
    """The step that this share of answers stayed under. None if nothing was measured or it was
    slower than every step."""
    total, seen = sum(took), 0
    for step, count in zip(STEPS, took, strict=False):
        seen += count
        if total and seen >= total * share:
            return step
    return None


def _memory() -> int:
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * resource.getpagesize()
    except (OSError, IndexError, ValueError):
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024


class Monitor:
    def __init__(self, service: Service, report: Pool, *busy: Pool) -> None:
        """`report` is the pool to write with. `busy` are more pools to measure."""
        self.service = service
        self._pool, self._pools = report, (report, *busy)
        self._id, self._started = uuid4(), datetime.now(UTC)
        self._minutes: dict[datetime, _Minute] = {}
        self._errors: Counter[tuple[str, str]] = Counter()
        self._references: dict[tuple[str, str], str] = {}
        self._clock, self._cpu = time.monotonic(), time.process_time()

    def answered(self, status: int, seconds: float) -> None:
        minute = self._minutes.setdefault(
            datetime.now(UTC).replace(second=0, microsecond=0), _Minute()
        )
        minute.requests += 1
        minute.errors += status >= 500
        minute.limited += status == 429
        minute.refused += 400 <= status < 500 and status != 429
        took = seconds * 1000
        minute.took[next((i for i, s in enumerate(STEPS) if took <= s), len(STEPS))] += 1

    def failed(self, place: str, kind: str, reference: str = "") -> None:
        key = place[:200], kind[:100]
        if key not in self._errors and len(self._errors) >= _PLACES:
            return
        self._errors[key] += 1
        self._references[key] = reference

    async def hand_in(self) -> None:
        minutes, self._minutes = self._minutes, {}
        errors, self._errors = self._errors, Counter()
        references, self._references = self._references, {}
        clock, cpu = time.monotonic(), time.process_time()
        share = 100 * (cpu - self._cpu) / max(clock - self._clock, 0.001)
        self._clock, self._cpu = clock, cpu
        stats = [pool.get_stats() for pool in self._pools]
        state = {
            "started_at": self._started.isoformat(),
            "memory_bytes": _memory(),
            "cpu_percent": round(share, 1),
            "connections": sum(s["pool_size"] - s["pool_available"] for s in stats),
            "connections_max": sum(s["pool_max"] for s in stats),
            "waiting": sum(s.get("requests_waiting", 0) for s in stats),
        }
        counted = [{"minute": at.isoformat(), **vars(minute)} for at, minute in minutes.items()]
        failed = [
            {"place": key[0], "kind": key[1], "times": n, "reference": references[key]}
            for key, n in errors.items()
        ]
        try:
            async with self._pool.connection(timeout=5) as conn:
                await conn.execute(
                    "select app.report_service(%s, %s, %s, %s, %s)",
                    (self.service, self._id, Jsonb(state), Jsonb(counted), Jsonb(failed)),
                )
        except (psycopg.Error, PoolTimeout):
            # The log has every error too. Counts of these seconds are lost, not doubled.
            log.warning("could not save the measurements")

    async def run(self) -> None:
        while True:
            await self.hand_in()
            await asyncio.sleep(EVERY_SECONDS)
