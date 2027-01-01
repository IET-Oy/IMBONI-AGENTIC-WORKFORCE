"""The engine: does the work that people ask AI employees for, and reads uploaded documents.

Usage: python -m imboni.engine
It finds work as imboni_worker, which can only call a few functions, and does the work as
imboni_api, under the same row level security as the API. Run as many engines as needed.
"""

import asyncio
import contextlib
import logging
import signal
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import LiteralString
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from imboni.adapters.scanner import Scanner
from imboni.adapters.storage import Storage
from imboni.adapters.webhooks import Webhooks
from imboni.ai.embedding import EMBEDDERS
from imboni.ai.providers import Providers
from imboni.core import logs
from imboni.core.config import EngineSettings
from imboni.core.db import (
    assert_restricted_role,
    create_pool,
    fetch_one,
)
from imboni.core.errors import AppError
from imboni.core.monitoring import EVERY_SECONDS, Monitor
from imboni.modules.delivery.service import EmailClaim, send
from imboni.modules.execution.coordinator import InitiativeClaim, coordinate
from imboni.modules.execution.flows import RunClaim, move
from imboni.modules.execution.rounds import RoundClaim, move_round
from imboni.modules.execution.runner import give_back, run_claim
from imboni.modules.execution.schedules import ScheduleClaim, ScheduleRunClaim, plan
from imboni.modules.execution.schedules import run as run_schedule
from imboni.modules.execution.session import Claim, SystemSession
from imboni.modules.execution.starts import StartClaim, begin
from imboni.modules.information.looking import InformationClaim
from imboni.modules.information.looking import move as look_for_information
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.vault import Vault
from imboni.modules.knowledge.processing import IndexClaim, ReadClaim, index, read, save_text

log = logging.getLogger("imboni.engine")
LEASE_SECONDS = 60
RENEW_SECONDS = 5
IDLE_SECONDS = 1
HOUSEKEEPING_SECONDS = 30
# A new list of viruses comes out nearly every day.
OLD_LIST_DAYS = 4

DUTIES: dict[str, LiteralString] = {
    "engine_approvals": "select app.engine_expire_approvals()",
    "engine_overdue_tasks": "select app.engine_overdue_tasks()",
    "engine_report_days": "select app.engine_open_report_rounds()",
    "engine_report_weeks": "select app.engine_open_report_weeks()",
    "engine_missed": "select app.engine_note_missed()",
    "engine_retention": "select app.engine_apply_retention()",
}


class Engine:
    def __init__(self, settings: EngineSettings) -> None:
        self._settings = settings
        key = settings.imboni_encryption_key
        vault = Vault(key.get_secret_value() if key else None)
        self._ai = AI(Providers.from_settings(settings), vault)
        self._services = Services.from_settings(settings, vault)
        self._queue = create_pool(settings.worker_database_url, settings.engine_workers + 2)
        self._data = create_pool(settings.database_url, settings.engine_workers * 2 + 2)
        self._storage = Storage(
            settings.supabase_url, settings.supabase_secret_key.get_secret_value()
        )
        address = settings.imboni_virus_scanner
        self._scanner = Scanner(address) if address else None
        self._webhooks = Webhooks(settings.imboni_webhook_test_server)
        self._pictures = Storage(
            settings.supabase_url,
            settings.supabase_secret_key.get_secret_value(),
            bucket="portraits",
        )
        self._monitor = Monitor("engine", self._queue, self._data)
        self.stopping = asyncio.Event()

    @contextlib.asynccontextmanager
    async def open(self) -> AsyncIterator[None]:
        async with contextlib.AsyncExitStack() as stack:
            stack.push_async_callback(self._storage.close)
            stack.push_async_callback(self._pictures.close)
            for pool in (self._queue, self._data):
                await pool.open(wait=True, timeout=30)
                stack.push_async_callback(pool.close)
                await assert_restricted_role(pool)
            yield

    async def run(self) -> None:
        async with self.open(), asyncio.TaskGroup() as group:
            log.info("engine started%s", " (simulated AI)" if self._ai.providers.simulated else "")
            for _ in range(self._settings.engine_workers):
                group.create_task(self._forever(self.work_once, IDLE_SECONDS))
            group.create_task(self._forever(self.coordinate_once, IDLE_SECONDS))
            group.create_task(self._forever(self.report_once, IDLE_SECONDS))
            group.create_task(self._forever(self.look_once, IDLE_SECONDS))
            group.create_task(self._forever(self.start_workflow_once, IDLE_SECONDS))
            # Two, so that a slow receiver outside doesn't hold up every other workflow.
            for _ in range(2):
                group.create_task(self._forever(self.move_workflow_once, IDLE_SECONDS))
            group.create_task(self._forever(self.plan_schedule_once, IDLE_SECONDS))
            group.create_task(self._forever(self.run_schedule_once, IDLE_SECONDS))
            group.create_task(self._forever(self.mail_once, IDLE_SECONDS))
            group.create_task(self._forever(self.read_once, IDLE_SECONDS))
            group.create_task(self._forever(self.index_once, IDLE_SECONDS))
            group.create_task(self._forever(self.remove_file_once, IDLE_SECONDS))
            if self._scanner:
                group.create_task(self._forever(self.check_file_once, IDLE_SECONDS))
                group.create_task(self._forever(self.watch_scanner, HOUSEKEEPING_SECONDS))
            group.create_task(self._forever(self.housekeeping, HOUSEKEEPING_SECONDS))
            group.create_task(self._forever(self.measure, EVERY_SECONDS))

    async def _forever(self, job: Callable[[], Awaitable[bool]], pause: float) -> None:
        while not self.stopping.is_set():
            busy = False
            try:
                busy = await job()
            except (psycopg.OperationalError, PoolTimeout) as exc:
                self._note(job, exc)
                log.exception("database unavailable; trying again")
                await self._pause(5)
            except Exception as exc:
                self._note(job, exc)
                log.exception("a job failed; the engine goes on")
            if not busy:
                await self._pause(pause)

    def _note(self, job: Callable[[], Awaitable[bool]], exc: Exception) -> None:
        self._monitor.failed(getattr(job, "__name__", "job"), type(exc).__name__)

    async def measure(self) -> bool:
        await self._monitor.hand_in()
        return False

    async def _pause(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.stopping.wait(), seconds)

    # AI work ---------------------------------------------------------------------------

    async def work_once(self) -> bool:
        """Do one piece of work, if there is one. True if there was."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim(%s)", (LEASE_SECONDS,))
        if row is None:
            return False
        claim = Claim(**row)
        work = asyncio.create_task(
            run_claim(
                self._data,
                claim,
                self._ai,
                self._services,
                self._settings.engine_retry_seconds,
            )
        )
        reason = await self._watch(claim, work)
        if reason:
            work.cancel()
            await asyncio.wait([work])
            if reason != "lost":
                await give_back(self._data, claim, cancelled=reason == "cancel")
        elif (error := work.exception()) is not None:
            self._monitor.failed("close_run", type(error).__name__)
            log.error("run %s could not be closed", claim.execution_id, exc_info=error)
        return True

    async def _watch(self, claim: Claim, work: "asyncio.Task[None]") -> str | None:
        """Keeps the lease while the work goes on. Returns why it has to stop, if it does."""
        while True:
            stop = asyncio.create_task(self.stopping.wait())
            await asyncio.wait(
                [work, stop], timeout=RENEW_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
            stop.cancel()
            if work.done():
                return None
            if self.stopping.is_set():
                return "stopping"
            try:
                async with self._queue.connection(timeout=5) as conn:
                    row = await fetch_one(
                        conn,
                        "select app.engine_renew(%s, %s, %s) as answer",
                        (claim.execution_id, claim.lease_token, LEASE_SECONDS),
                    )
            except (psycopg.OperationalError, PoolTimeout):
                # The work itself will fail if this lasts. The lease has time to spare.
                log.warning("could not renew the lease of %s", claim.execution_id)
                continue
            if row and row["answer"] != "ok":
                return str(row["answer"])

    # Initiatives -----------------------------------------------------------------------

    async def coordinate_once(self) -> bool:
        """Move one initiative on, if there is one to look at. If this fails, the claim makes
        sure that another try follows in two minutes."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_initiative()")
        if row is None:
            return False
        await coordinate(self._data, InitiativeClaim(**row))
        return True

    # Daily and weekly reports ---------------------------------------------------------------------

    async def report_once(self) -> bool:
        """Move one day or week of reports on. If this fails, the claim makes sure that another try
        follows in two minutes."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_report_round()")
        if row is None:
            return False
        claim = RoundClaim(**row)
        async with self._on_the_record("p_round", claim.round_id):
            await move_round(self._data, claim, self._ai)
        return True

    # Missing information ---------------------------------------------------------------

    async def look_once(self) -> bool:
        """Look after one company's missing information. If this fails, the claim makes sure that
        another try follows in five minutes."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_information()")
        if row is None:
            return False
        claim = InformationClaim(**row)
        async with self._on_the_record("p_information", claim.tenant_id):
            await look_for_information(self._data, claim, self._ai)
        return True

    # Schedules -------------------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def _on_the_record(self, what: str, which: UUID) -> AsyncIterator[None]:
        """If this breaks, its transaction is undone. That it was tried is kept all the same."""
        try:
            yield
        except (psycopg.OperationalError, PoolTimeout):
            raise  # the database is away, and would not take the note either
        except Exception as exc:
            ids = {"p_round": None, "p_information": None, "p_run": None, what: which}
            async with self._queue.connection() as conn:
                await conn.execute(
                    "select app.engine_note_schedule_failure(%(p_round)s, %(p_information)s,"
                    " %(p_run)s, %(error)s)",
                    {**ids, "error": f"Something broke inside Imboni ({type(exc).__name__})."},
                )
            raise

    async def plan_schedule_once(self) -> bool:
        """Write down what one schedule has to do now, and when it is due next."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_schedule()")
        if row is None:
            return False
        await plan(self._data, ScheduleClaim(**row))
        return True

    async def run_schedule_once(self) -> bool:
        """Do one thing that a schedule asks for, or see how its work is going."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_schedule_run()")
        if row is None:
            return False
        claim = ScheduleRunClaim(**row)
        async with self._on_the_record("p_run", claim.run_id):
            await run_schedule(self._data, claim, self._ai)
        return True

    async def mail_once(self) -> bool:
        """Send one notification or summary by email."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_email()")
        if row is None:
            return False
        await send(self._data, EmailClaim(**row), self._services, self._settings.web_origin)
        return True

    # Workflows -------------------------------------------------------------------------

    async def start_workflow_once(self) -> bool:
        """Start one workflow whose schedule is due or whose event happened."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_workflow_start()")
        if row is None:
            return False
        await begin(self._data, StartClaim(**row))
        return True

    async def move_workflow_once(self) -> bool:
        """Move one run on. If this fails, the claim makes sure that another try follows in
        two minutes."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_workflow_run()")
        if row is None:
            return False
        await move(self._data, RunClaim(**row), self._ai.vault, self._webhooks)
        return True

    # Documents -------------------------------------------------------------------------

    async def read_once(self) -> bool:
        """Read the text of one new file."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_document()")
        if row is None:
            return False
        claim = ReadClaim(**row)
        try:
            status, found = await read(self._storage, claim)
        except AppError:
            log.warning("could not fetch document %s; trying again later", claim.document_id)
            return False
        async with SystemSession(self._data, claim.tenant_id).open() as scope:
            await save_text(scope, claim, status, found)
        return True

    async def index_once(self) -> bool:
        """Index one file for search by meaning, for a company that chose that."""
        models = {provider: found.model for provider, found in EMBEDDERS.items()}
        async with self._queue.connection() as conn:
            row = await fetch_one(
                conn, "select * from app.engine_claim_indexing(%s)", (Jsonb(models),)
            )
        if row is None:
            return False
        claim = IndexClaim(**row)
        await index(SystemSession(self._data, claim.tenant_id), self._ai, claim)
        return True

    async def remove_file_once(self) -> bool:
        """Delete one file whose record is gone."""
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_file_removal()")
        if row is None:
            return False
        try:
            store = self._pictures if row["bucket"] == "portraits" else self._storage
            await store.delete(row["storage_key"])
        except AppError:
            log.warning("could not delete a file; trying again later")
            return True
        async with self._queue.connection() as conn:
            await conn.execute("select app.engine_file_removed(%s)", (row["id"],))
        return True

    async def check_file_once(self) -> bool:
        """Look for viruses in one file that was stored before there was a scanner."""
        if self._scanner is None:
            return False
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_virus_check()")
        if row is None:
            return False
        try:
            virus = await self._scanner.find_virus(await self._storage.get(row["storage_key"]))
        except AppError:
            log.warning("could not check a file for viruses; trying again later")
            return False
        async with self._queue.connection() as conn:
            await conn.execute(
                "select app.engine_virus_checked(%s, %s, %s)",
                (row["document_id"], row["number"], virus),
            )
        return True

    async def watch_scanner(self) -> bool:
        """For the health page: whether the scanner answers and knows the newest viruses."""
        if self._scanner is None:
            return False
        try:
            days = await self._scanner.list_age_days()
            problem = f"{days} days" if days > OLD_LIST_DAYS else None
        except AppError:
            problem = "unavailable"
        async with self._queue.connection() as conn:
            await conn.execute("select app.worker_report('engine_virus_scanner', %s)", (problem,))
        return False

    # Housekeeping ------------------------------------------------------------------------

    async def housekeeping(self) -> bool:
        """One duty that fails doesn't stop the others. Each says for itself how it went."""
        async with self._queue.connection() as conn:
            for name, duty in DUTIES.items():
                problem = None
                try:
                    async with conn.transaction():
                        await conn.execute(duty)
                except psycopg.OperationalError:
                    raise
                except psycopg.Error as exc:
                    problem = type(exc).__name__
                    self._monitor.failed(name, problem)
                    log.exception("%s failed", name)
                await conn.execute("select app.worker_report(%s, %s)", (name, problem))
            await conn.execute("select app.worker_report('engine', null)")
        return False


async def _main() -> None:
    engine = Engine(EngineSettings())  # type: ignore[call-arg]  # from the environment
    loop = asyncio.get_running_loop()
    for sign in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sign, engine.stopping.set)
    await engine.run()


if __name__ == "__main__":
    logs.set_up("engine")
    asyncio.run(_main())
