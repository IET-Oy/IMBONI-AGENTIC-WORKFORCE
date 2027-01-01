"""Whether the platform itself works: its processes, jobs, queues, database and AI providers.

Measured numbers only. What was never measured is said to be unknown, not fine."""

import asyncio
import time
from datetime import datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from imboni.core.db import fetch_all, fetch_one
from imboni.core.monitoring import STEPS, percentile
from imboni.platform.context import StaffContext

State = Literal["ok", "late", "down", "unknown"]
Process = Literal["company_api", "platform_api", "engine"]


class ServiceState(BaseModel):
    name: Literal[
        "database",
        "sign_in",
        "file_storage",
        "company_api",
        "platform_api",
        "worker",
        "engine",
        "ai_work",
        "files",
        "workflows",
        "starts",
        "schedules",
        "emails",
        "removals",
        "virus_scanner",
    ]
    state: State
    detail: str
    last_seen_at: datetime | None = None


class Instance(BaseModel):
    """One running process."""

    service: Process
    started_at: datetime
    seen_at: datetime
    memory_bytes: int
    # Of one processor.
    cpu_percent: float
    connections: int
    connections_max: int
    waiting: int


class Traffic(BaseModel):
    service: Process
    requests: int
    # Answered with "you can't" or "this isn't right".
    refused: int
    # Refused because someone sent too many.
    limited: int
    errors: int
    # Half, and 95 of 100 answers, took no longer than this. None: slower than can be told.
    half_ms: int | None
    most_ms: int | None


class Moment(BaseModel):
    at: datetime
    requests: int
    errors: int
    most_ms: int | None


class Problem(BaseModel):
    service: Process
    place: str
    kind: str
    times: int
    last_at: datetime
    last_reference: str


class Job(BaseModel):
    name: str
    state: State
    every_minutes: int
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_error: str | None


class Provider(BaseModel):
    """In the last hour, without simulated requests. Problems at the provider only."""

    provider: str
    state: State
    requests: int
    failed: int
    latency_ms: int | None
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_problem: str | None


class Database(BaseModel):
    size_bytes: int
    connections: int
    connections_max: int
    # The share of reads that didn't need the disk.
    cache_hits: float | None
    longest_seconds: int
    blocked: int


class Operations(BaseModel):
    since: datetime
    slowest_step_ms: int
    instances: list[Instance]
    traffic: list[Traffic]
    # The two APIs together, in equal steps of time.
    moments: list[Moment]
    problems: list[Problem]
    jobs: list[Job]
    providers: list[Provider]
    database: Database


# How often each job runs, in minutes. The engine's own come every half minute.
JOBS = {
    "expire_invitations": 5,
    "record_usage": 5,
    "billing": 5,
    "tidy_measurements": 5,
    "lost_files": 24 * 60,
    "engine": 1,
    "engine_approvals": 1,
    "engine_overdue_tasks": 1,
    "engine_report_days": 1,
    "engine_report_weeks": 1,
    "engine_missed": 1,
    "engine_retention": 1,
}
# A process writes every 15 seconds.
_GONE = timedelta(minutes=2)
_STOPPED = timedelta(minutes=15)
_WAIT = timedelta(minutes=10)
# Of the last 15 minutes' answers. With only a few, one failure would already look bad.
_BAD_SHARE, _FEW = 0.05, 20


def _failing(job: dict[str, Any]) -> bool:
    failed, worked = job["last_failure_at"], job["last_success_at"]
    return bool(failed and (worked is None or failed > worked))


def _job_state(job: dict[str, Any], now: datetime) -> State:
    seen = max((t for t in (job["last_success_at"], job["last_failure_at"]) if t), default=None)
    if seen is None:
        return "unknown"
    every = timedelta(minutes=JOBS.get(job["name"], 5))
    if now - seen > every + _STOPPED:
        return "down"
    return "late" if _failing(job) else "ok"


def _provider_state(row: dict[str, Any]) -> State:
    if not row["failed"]:
        return "ok"
    worked = row["last_success_at"]
    if worked is None or (row["failed"] >= 3 and row["last_failure_at"] > worked):
        return "down"
    return "late" if row["failed"] > row["requests"] * _BAD_SHARE else "ok"


def _add(rows: list[list[int]]) -> list[int]:
    return [sum(step) for step in zip(*rows, strict=False)]


async def report(staff: StaffContext, hours: int) -> Operations:
    # At most 96 columns, whatever the period.
    step = max(5, hours * 60 // 96)
    first = await fetch_one(
        staff.conn, "select now() as now, now() - make_interval(hours => %s) as since", (hours,)
    )
    assert first is not None  # noqa: S101
    now, since = first["now"], first["since"]
    rows = await fetch_all(
        staff.conn,
        "select service, date_bin(make_interval(mins => %s), minute, 'epoch') as at,"
        " sum(requests)::integer as requests, sum(refused)::integer as refused,"
        " sum(limited)::integer as limited, sum(errors)::integer as errors,"
        " jsonb_agg(took) as took"
        " from app.service_minutes m where minute >= %s group by 1, 2 order by 2",
        (step, since),
    )
    traffic = []
    for service in ("company_api", "platform_api"):
        mine = [r for r in rows if r["service"] == service]
        took = _add([t for r in mine for t in r["took"]])
        traffic.append(
            {k: sum(r[k] for r in mine) for k in ("requests", "refused", "limited", "errors")}
            | {
                "service": service,
                "half_ms": percentile(took, 0.5),
                "most_ms": percentile(took, 0.95),
            }
        )
    moments = [
        {
            "at": at,
            "requests": sum(r["requests"] for r in rows if r["at"] == at),
            "errors": sum(r["errors"] for r in rows if r["at"] == at),
            "most_ms": percentile(
                _add([t for r in rows if r["at"] == at for t in r["took"]]), 0.95
            ),
        }
        for at in sorted({r["at"] for r in rows})
    ]
    known = {r["name"]: r for r in await fetch_all(staff.conn, "select * from app.worker_jobs")}
    never = {"last_success_at": None, "last_failure_at": None, "last_error": None}
    jobs = [known.get(name, {"name": name, **never}) for name in JOBS]
    providers = await fetch_all(staff.conn, "select * from app.platform_providers()")
    return Operations.model_validate(
        {
            "since": since,
            "slowest_step_ms": STEPS[-1],
            "instances": await fetch_all(
                staff.conn,
                "select * from app.service_instances where seen_at > %s"
                " order by service, started_at",
                (now - _GONE,),
            ),
            "traffic": traffic,
            "moments": moments,
            "problems": await fetch_all(
                staff.conn,
                "select service, place, kind, sum(times)::integer as times,"
                " max(last_at) as last_at,"
                " (array_agg(last_reference order by last_at desc))[1] as last_reference"
                " from app.service_errors where last_at >= %s group by 1, 2, 3"
                " order by last_at desc limit 50",
                (since,),
            ),
            "jobs": [
                {**j, "state": _job_state(j, now), "every_minutes": JOBS[j["name"]]} for j in jobs
            ],
            "providers": [{**p, "state": _provider_state(p)} for p in providers],
            "database": await fetch_one(staff.conn, "select * from app.platform_database()"),
        }
    )


async def _answers(name: str, url: str) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            answer = await client.get(url)
    except httpx.HTTPError:
        return {"name": name, "state": "down", "detail": "Didn't answer"}
    # Without a key it may refuse, but then it is there.
    if answer.status_code >= 500:
        detail = f"Answered with code {answer.status_code}"
        return {"name": name, "state": "down", "detail": detail}
    took = round((time.perf_counter() - started) * 1000)
    return {"name": name, "state": "ok", "detail": f"Answered in {took} ms"}


def _scanner_state(job: dict[str, Any] | None, unchecked: int, now: datetime) -> dict[str, Any]:
    """The engine asks the scanner twice a minute and writes down how it went."""
    last = max((t for t in (job or {}).values() if isinstance(t, datetime)), default=None)
    state, detail = "ok", "Working"
    if job is None or last is None:
        state, detail = "unknown", "Not set up, so files aren't checked for viruses"
    elif now - last > _STOPPED:
        state, detail = "down", "It has stopped reporting"
    elif job["last_error"] == "unavailable":
        state, detail = "down", "Didn't answer, so no file can be uploaded"
    elif job["last_error"]:
        state, detail = "late", f"Its list of viruses is {job['last_error']} old"
    if unchecked:
        detail += f". {unchecked} stored {'file' if unchecked == 1 else 'files'} not checked"
    return {"name": "virus_scanner", "state": state, "detail": detail, "last_seen_at": last}


async def health(staff: StaffContext, supabase_url: str) -> list[ServiceState]:
    started = time.perf_counter()
    first = await fetch_one(staff.conn, "select now() as at")
    took = round((time.perf_counter() - started) * 1000)
    assert first is not None  # noqa: S101
    now = first["at"]
    base = supabase_url.rstrip("/")
    found: list[dict[str, Any]] = [
        {"name": "database", "state": "ok", "detail": f"Answered in {took} ms"},
        *await asyncio.gather(
            _answers("sign_in", f"{base}/auth/v1/health"),
            _answers("file_storage", f"{base}/storage/v1/status"),
        ),
    ]
    lately = {
        row["service"]: row
        for row in await fetch_all(
            staff.conn,
            "select service, sum(requests)::integer as requests, sum(errors)::integer as errors"
            " from app.service_minutes where minute > now() - interval '15 minutes' group by 1",
        )
    }
    seen_at = {
        row["service"]: row["at"]
        for row in await fetch_all(
            staff.conn, "select service, max(seen_at) as at from app.service_instances group by 1"
        )
    }
    for name in ("company_api", "platform_api"):
        last, recent = seen_at.get(name), lately.get(name, {"requests": 0, "errors": 0})
        state, detail = "ok", f"{recent['requests']} requests in 15 minutes"
        if last is None:
            state, detail = "unknown", "It has never reported"
        elif now - last > _GONE:
            state, detail = "down", "It has stopped reporting"
        elif recent["errors"]:
            detail += f", {recent['errors']} failed"
            if recent["requests"] >= _FEW and recent["errors"] > recent["requests"] * _BAD_SHARE:
                state = "late"
        found.append({"name": name, "state": state, "detail": detail, "last_seen_at": last})
    jobs = await fetch_all(staff.conn, "select * from app.worker_jobs")
    scanner = next((j for j in jobs if j["name"] == "engine_virus_scanner"), None)
    for name in ("worker", "engine"):
        mine = [
            j
            for j in jobs
            if j is not scanner and j["name"].startswith("engine") == (name == "engine")
        ]
        times = [t for j in mine for t in (j["last_success_at"], j["last_failure_at"]) if t]
        failing = [j["name"].replace("_", " ") for j in mine if _failing(j)]
        last = max(times, default=None)
        state, detail = "ok", "Working"
        if last is None:
            state, detail = "unknown", "It has never reported"
        elif now - last > _STOPPED:
            state, detail = "down", "It has stopped reporting"
        elif failing:
            state, detail = "late", f"Failing: {', '.join(failing)}"
        found.append({"name": name, "state": state, "detail": detail, "last_seen_at": last})
    for queue in await fetch_all(staff.conn, "select * from app.platform_queues()"):
        # A file that can't be deleted at once is tried again. An hour of that is normal.
        most = timedelta(hours=2) if queue["name"] == "removals" else _WAIT
        late = queue["oldest"] is not None and now - queue["oldest"] > most
        detail = f"{queue['waiting']} waiting" if queue["waiting"] else "Nothing waiting"
        found.append({"name": queue["name"], "state": "late" if late else "ok", "detail": detail})
    unchecked = await fetch_one(staff.conn, "select app.platform_unchecked_files() as files")
    assert unchecked is not None  # noqa: S101
    found.append(_scanner_state(scanner, unchecked["files"], now))
    return [ServiceState.model_validate(item) for item in found]
