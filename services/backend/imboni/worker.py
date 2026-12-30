"""Background jobs, run as imboni_worker: a role that can only call these functions.

Usage: python -m imboni.worker [--once]
Every job is safe to repeat, so two workers or a restart do no harm.
"""

import logging
import sys
import time
from collections.abc import Callable
from typing import LiteralString

import psycopg

from imboni.core import logs
from imboni.core.config import WorkerSettings

log = logging.getLogger("imboni.worker")
INTERVAL_SECONDS = 300


# A job answers False if it wasn't its time yet.
Job = Callable[[psycopg.Connection], bool]


def _call(statement: LiteralString) -> Job:
    def job(conn: psycopg.Connection) -> bool:
        conn.execute(statement)
        return True

    return job


def _bill(conn: psycopg.Connection) -> bool:
    """Renewals, late payments and ends of trials. Each company in a transaction of its own."""
    failed: psycopg.Error | None = None
    for (tenant_id,) in conn.execute("select app.worker_companies_to_bill()").fetchall():
        try:
            conn.execute("select app.worker_bill(%s)", (tenant_id,))
        except psycopg.OperationalError:
            raise
        except psycopg.Error as exc:
            log.warning("billing of company %s failed: %s", tenant_id, exc)
            failed = exc
    conn.execute("select app.worker_count_revenue()")
    if failed:
        raise failed
    return True


def _lost_files(conn: psycopg.Connection) -> bool:
    row = conn.execute("select app.worker_find_lost_files()").fetchone()
    found = row[0] if row else None
    if found:
        log.warning("%s files had no record and will be deleted", found)
    return found is not None


JOBS: dict[str, Job] = {
    "expire_invitations": _call("select app.worker_expire_invitations()"),
    "record_usage": _call("select app.worker_record_usage()"),
    "billing": _bill,
    "tidy_measurements": _call("select app.worker_tidy_measurements()"),
    "lost_files": _lost_files,
}


def run_once(database_url: str) -> bool:
    """Run every job. One failing job does not stop the others."""
    healthy = True
    with psycopg.connect(
        database_url, autocommit=True, connect_timeout=10, prepare_threshold=None
    ) as conn:
        for name, job in JOBS.items():
            error: str | None = None
            try:
                if not job(conn):
                    continue
            except psycopg.OperationalError:
                raise
            except psycopg.Error as exc:
                healthy, error = False, type(exc).__name__
                log.exception("job %s failed", name)
            conn.execute("select app.worker_report(%s, %s)", (name, error))
    return healthy


def main() -> int:
    logs.set_up("worker")
    url = WorkerSettings().worker_database_url  # type: ignore[call-arg]
    if "--once" in sys.argv:
        return 0 if run_once(url) else 1
    while True:
        try:
            run_once(url)
        except psycopg.OperationalError:
            log.exception("database unavailable; trying again later")
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
