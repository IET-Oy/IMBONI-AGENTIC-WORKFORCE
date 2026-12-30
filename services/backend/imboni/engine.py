"""The engine: does the work that people ask AI employees for, and reads uploaded documents.

Usage: python -m imboni.engine
It finds work as imboni_worker, which can only call a few functions, and does the work as
imboni_api, under the same row level security as the API. Run as many engines as needed.
"""

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import UUID

import psycopg
from psycopg_pool import PoolTimeout

from imboni.adapters.storage import Storage
from imboni.adapters.webhooks import Webhooks
from imboni.ai.providers import Providers
from imboni.core.config import EngineSettings
from imboni.core.db import (
    assert_restricted_role,
    create_pool,
    fetch_one,
    set_tenant,
    user_transaction,
)
from imboni.core.errors import AppError
from imboni.modules.execution.coordinator import InitiativeClaim, coordinate
from imboni.modules.execution.flows import RunClaim, move
from imboni.modules.execution.runner import give_back, run_claim
from imboni.modules.execution.session import Claim, SystemScope
from imboni.modules.execution.starts import StartClaim, begin
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.vault import Vault
from imboni.modules.knowledge import extract
from imboni.modules.knowledge.service import TextStatus, save_text, storage_key

log = logging.getLogger("imboni.engine")
LEASE_SECONDS = 60
RENEW_SECONDS = 5
IDLE_SECONDS = 1
HOUSEKEEPING_SECONDS = 30
EXTRACT_SECONDS = 90
_NOBODY = UUID(int=0)


class Engine:
    def __init__(self, settings: EngineSettings) -> None:
        self._settings = settings
        key = settings.imboni_encryption_key
        self._ai = AI(
            Providers.from_settings(settings), Vault(key.get_secret_value() if key else None)
        )
        self._queue = create_pool(settings.worker_database_url, settings.engine_workers + 2)
        self._data = create_pool(settings.database_url, settings.engine_workers * 2 + 2)
        self._storage = Storage(
            settings.supabase_url, settings.supabase_secret_key.get_secret_value()
        )
        self._webhooks = Webhooks(settings.imboni_webhook_test_server)
        self.stopping = asyncio.Event()

    @contextlib.asynccontextmanager
    async def open(self) -> AsyncIterator[None]:
        async with contextlib.AsyncExitStack() as stack:
            stack.push_async_callback(self._storage.close)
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
            group.create_task(self._forever(self.start_workflow_once, IDLE_SECONDS))
            # Two, so that a slow receiver outside doesn't hold up every other workflow.
            for _ in range(2):
                group.create_task(self._forever(self.move_workflow_once, IDLE_SECONDS))
            group.create_task(self._forever(self.read_once, IDLE_SECONDS))
            group.create_task(self._forever(self.housekeeping, HOUSEKEEPING_SECONDS))

    async def _forever(self, job: Callable[[], Awaitable[bool]], pause: float) -> None:
        while not self.stopping.is_set():
            busy = False
            try:
                busy = await job()
            except (psycopg.OperationalError, PoolTimeout):
                log.exception("database unavailable; trying again")
                await self._pause(5)
            except Exception:
                log.exception("a job failed; the engine goes on")
            if not busy:
                await self._pause(pause)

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
            run_claim(self._data, claim, self._ai, self._settings.engine_retry_seconds)
        )
        reason = await self._watch(claim, work)
        if reason:
            work.cancel()
            await asyncio.wait([work])
            if reason != "lost":
                await give_back(self._data, claim, cancelled=reason == "cancel")
        elif (error := work.exception()) is not None:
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
        async with self._queue.connection() as conn:
            row = await fetch_one(conn, "select * from app.engine_claim_document()")
        if row is None:
            return False
        try:
            status, passages = await self._read(row["tenant_id"], row["document_id"], row["name"])
        except AppError:
            log.warning("could not fetch document %s; trying again later", row["document_id"])
            return False
        async with user_transaction(self._data, _NOBODY) as conn:
            # The company comes from the database's own claim function.
            await set_tenant(conn, row["tenant_id"])
            await save_text(
                SystemScope(conn, row["tenant_id"]), row["document_id"], status, passages
            )
        return True

    async def _read(
        self, tenant_id: UUID, document_id: UUID, name: str
    ) -> tuple[TextStatus, list[str]]:
        kind = extract.kind_of(name)
        if kind is None:
            return "unsupported", []
        content = await self._storage.get(storage_key(tenant_id, document_id))
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "imboni.modules.knowledge.extract",
            kind,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            # None of our keys or addresses.
            env={"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"},
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(content), EXTRACT_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
            return "failed", []
        if process.returncode:
            return "failed", []
        passages = json.loads(output)
        # A scanned page has no text to search.
        return ("ready", passages) if passages else ("unsupported", [])

    # Housekeeping ------------------------------------------------------------------------

    async def housekeeping(self) -> bool:
        async with self._queue.connection() as conn:
            await conn.execute("select app.engine_expire_approvals()")
            await conn.execute("select app.engine_overdue_tasks()")
            await conn.execute("select app.worker_report('engine', null)")
        return False


async def _main() -> None:
    engine = Engine(EngineSettings())  # type: ignore[call-arg]  # from the environment
    loop = asyncio.get_running_loop()
    for sign in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sign, engine.stopping.set)
    await engine.run()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(_main())
