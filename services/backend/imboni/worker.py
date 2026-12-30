"""Background jobs, run as imboni_worker: a role that can only call these functions.

Usage: python -m imboni.worker [--once]
Every job is safe to repeat, so two workers or a restart do no harm.
"""

import logging
import sys
import time

import psycopg

from imboni.core.config import WorkerSettings

log = logging.getLogger("imboni.worker")
INTERVAL_SECONDS = 300
JOBS = {
    "expire_invitations": "select app.worker_expire_invitations()",
    "record_usage": "select app.worker_record_usage()",
}


def run_once(database_url: str) -> bool:
    """Run every job. One failing job does not stop the others."""
    healthy = True
    with psycopg.connect(
        database_url, autocommit=True, connect_timeout=10, prepare_threshold=None
    ) as conn:
        for name, statement in JOBS.items():
            error: str | None = None
            try:
                conn.execute(statement)
            except psycopg.OperationalError:
                raise
            except psycopg.Error as exc:
                healthy, error = False, type(exc).__name__
                log.exception("job %s failed", name)
            conn.execute("select app.worker_report(%s, %s)", (name, error))
    return healthy


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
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
