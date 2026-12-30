"""Database access for one run. The engine works as the person who asked: every transaction
checks again that they are still a member, may still start AI work, and that this engine
still holds the run."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from imboni.core.context import ActingAgent, WorkspaceContext, load_context
from imboni.core.db import Connection, Pool, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission


@dataclass(frozen=True)
class Claim:
    """What app.engine_claim() hands out."""

    execution_id: UUID
    tenant_id: UUID
    user_id: UUID
    lease_token: UUID
    recovered: bool


@dataclass(frozen=True)
class SystemScope:
    conn: Connection
    tenant_id: UUID


class SystemSession:
    """For the engine's own work on one company's files, for no person in particular."""

    def __init__(self, pool: Pool, tenant_id: UUID) -> None:
        self._pool, self._tenant_id = pool, tenant_id

    @asynccontextmanager
    async def open(self) -> AsyncIterator[SystemScope]:
        async with user_transaction(self._pool, UUID(int=0)) as conn:
            # The company comes from the database's own claim function, never from outside.
            await set_tenant(conn, self._tenant_id)
            yield SystemScope(conn, self._tenant_id)

    settle = open


class LeaseLost(Exception):
    """Another engine has this run now. Stop without writing anything."""


class RunStopped(Exception):
    """The run can't go on. The message is shown to people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class RunCancelled(Exception):
    pass


Lock = Literal["none", "share", "update"]
_LOCKS: dict[Lock, str] = {"none": "", "share": " for share of e", "update": " for update of e"}


class RunSession:
    def __init__(self, pool: Pool, claim: Claim) -> None:
        self._pool, self.claim = pool, claim

    @asynccontextmanager
    async def settle(self) -> AsyncIterator[SystemScope]:
        """Records without anyone's rights: costs, and the end of a run whose requester left."""
        async with user_transaction(self._pool, self.claim.user_id) as conn:
            # The company comes from the database's own claim function, never from outside.
            await set_tenant(conn, self.claim.tenant_id)
            yield SystemScope(conn, self.claim.tenant_id)

    @asynccontextmanager
    async def open(self, lock: Lock = "none") -> AsyncIterator[WorkspaceContext]:
        """'share' is for adding to the run, 'update' for changing it. Both lock the company
        first and then the run, the same order as everywhere else, so nothing can deadlock."""
        claim = self.claim
        async with self.settle() as scope:
            conn = scope.conn
            active = await fetch_one(
                conn,
                "select 1 from app.memberships m join app.tenants t on t.id = m.tenant_id"
                " join app.users u on u.id = m.user_id where m.tenant_id = %s and m.user_id = %s"
                " and m.status = 'active' and t.status = 'active' and u.status = 'active'",
                (claim.tenant_id, claim.user_id),
            )
            if active is None:
                raise RunStopped(
                    "access_lost", "The person who asked for this no longer has access."
                )
            if lock != "none":
                await conn.execute(
                    "select 1 from app.tenants where id = %s"  # noqa: S608 - constants
                    + (" for no key update" if lock == "update" else " for key share"),
                    (claim.tenant_id,),
                )
            row = await fetch_one(
                conn,
                "select e.cancel_requested_at, e.agent_id, a.display_name from app.executions e"  # noqa: S608 - constants
                " join app.agents a on a.id = e.agent_id where e.id = %s and e.lease_token = %s"
                + _LOCKS[lock],
                (claim.execution_id, claim.lease_token),
            )
            if row is None:
                raise LeaseLost
            if row["cancel_requested_at"]:
                raise RunCancelled
            try:
                ctx = await load_context(conn, claim.tenant_id, claim.user_id)
                ctx.require(Permission.EXECUTIONS_START)
            except AppError as exc:
                raise RunStopped(
                    "access_lost", "The person who asked for this may no longer start AI work."
                ) from exc
            yield replace(ctx, agent=ActingAgent(row["agent_id"], row["display_name"]))
