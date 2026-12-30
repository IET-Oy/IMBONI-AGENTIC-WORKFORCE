"""Counts each company's API requests, for its plan's daily limit.

Counting in memory and handing in the sum every few seconds keeps requests fast. With several API
processes, a company can go over its limit by what arrives in those seconds."""

import asyncio
import logging
from collections import Counter
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from imboni.core.db import Pool, fetch_all

log = logging.getLogger("imboni")
EVERY_SECONDS = 5


class RequestMeter:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool
        self._counts: Counter[UUID] = Counter()
        self._over: set[UUID] = set()

    def allow(self, tenant_id: UUID) -> bool:
        """Only call for someone who belongs to the company, or anyone could use up its limit."""
        if tenant_id in self._over:
            return False
        self._counts[tenant_id] += 1
        return True

    async def hand_in(self) -> None:
        counts, self._counts = self._counts, Counter()
        # Asking with nothing new shows when a new day or a better plan ends the block.
        asked = {str(t): counts[t] for t in {*counts, *self._over}}
        if not asked:
            return
        try:
            async with self._pool.connection() as conn:
                rows = await fetch_all(
                    conn, "select tenant_id from app.count_api_requests(%s)", (Jsonb(asked),)
                )
        except (psycopg.Error, PoolTimeout):
            self._counts.update(counts)
            log.warning("could not save the request counts; trying again")
            return
        self._over = {row["tenant_id"] for row in rows}

    async def run(self) -> None:
        while True:
            await asyncio.sleep(EVERY_SECONDS)
            await self.hand_in()
