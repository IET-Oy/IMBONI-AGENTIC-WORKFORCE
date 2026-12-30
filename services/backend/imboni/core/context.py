"""Request dependencies. A route gets data access only through these.

scope="function" commits before the response is sent, so a failed commit can
never follow a success message.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Annotated, Protocol
from uuid import UUID

from fastapi import Depends, Request

from imboni.core.db import Connection, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.core.security import CurrentIdentity, Identity, two_step_required


@asynccontextmanager
async def _active_user(request: Request, identity: Identity) -> AsyncIterator[Connection]:
    async with user_transaction(request.app.state.pool, identity.user_id) as conn:
        user = await fetch_one(
            conn,
            "select status, app.session_is_open(%s) as signed_in, app.has_second_step() as two_step"
            " from app.users where id = %s",
            (identity.session_id, identity.user_id),
        )
        if user is None or not user["signed_in"]:
            raise AppError(401, "not_authenticated", "Sign in to continue.")
        if user["status"] != "active":
            raise AppError(403, "account_inactive", f"Your account is {user['status']}.")
        if user["two_step"] and not identity.two_step:
            # Whoever turned it on must not be reachable with the password alone.
            raise two_step_required("Your account is protected with a second step.")
        yield conn


async def _user_connection(
    request: Request, identity: CurrentIdentity
) -> AsyncIterator[Connection]:
    async with _active_user(request, identity) as conn:
        yield conn


UserConnection = Annotated[Connection, Depends(_user_connection, scope="function")]


class Scope(Protocol):
    """One company's data in one transaction, without anyone's rights."""

    @property
    def conn(self) -> Connection: ...
    @property
    def tenant_id(self) -> UUID: ...


@dataclass(frozen=True)
class ActingAgent:
    """An AI employee that works for the person in the context, with no more than their rights."""

    id: UUID
    name: str


@dataclass(frozen=True)
class WorkspaceContext:
    conn: Connection
    tenant_id: UUID
    user_id: UUID
    member_id: UUID
    department_id: UUID | None
    role_id: UUID
    is_owner: bool
    department_scoped: bool
    permissions: frozenset[Permission]
    agent: ActingAgent | None = None
    # The workflow that does this for the person, for the audit log.
    workflow: str | None = None

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions

    def can_in(self, permission: Permission, department_id: UUID | None) -> bool:
        """For managing records: a department-limited role only reaches its own department."""
        if not self.can(permission):
            return False
        return not self.department_scoped or (
            department_id is not None and department_id == self.department_id
        )

    def require(self, permission: Permission) -> None:
        if not self.can(permission):
            raise not_allowed()

    def require_in(self, permission: Permission, department_id: UUID | None) -> None:
        if not self.can_in(permission, department_id):
            raise not_allowed()


def not_allowed(message: str = "Your role does not allow this.") -> AppError:
    return AppError(403, "not_allowed", message)


async def load_context(conn: Connection, tenant_id: UUID, user_id: UUID) -> WorkspaceContext:
    """Call after membership is verified and the tenant is set."""
    row = await fetch_one(
        conn,
        "select m.id, m.department_id, m.role_id, r.key, r.department_scoped,"
        " array(select permission_code from app.role_permissions p where p.role_id = r.id) as codes"
        " from app.memberships m join app.roles r on r.id = m.role_id"
        " where m.tenant_id = %s and m.user_id = %s and m.status = 'active'",
        (tenant_id, user_id),
    )
    if row is None:
        raise AppError(404, "workspace_not_found", "Workspace not found.")
    is_owner = row["key"] == "owner"
    return WorkspaceContext(
        conn=conn,
        tenant_id=tenant_id,
        user_id=user_id,
        member_id=row["id"],
        department_id=row["department_id"],
        role_id=row["role_id"],
        is_owner=is_owner,
        department_scoped=row["department_scoped"],
        # An owner also holds permissions added after the company was created.
        permissions=frozenset(Permission if is_owner else map(Permission, row["codes"])),
    )


async def get_workspace_context(
    workspace_id: UUID, request: Request, identity: CurrentIdentity, conn: UserConnection
) -> WorkspaceContext:
    row = await fetch_one(
        conn,
        "select t.status, t.suspended_for, t.require_two_step"
        " from app.memberships m join app.tenants t on t.id = m.tenant_id"
        " where m.tenant_id = %s and m.user_id = %s and m.status = 'active'",
        (workspace_id, identity.user_id),
    )
    if row is None:
        # The same answer whether the workspace is missing or belongs to someone else.
        raise AppError(404, "workspace_not_found", "Workspace not found.")
    if row["require_two_step"] and not identity.two_step:
        raise two_step_required("This company asks everyone to sign in with a second step.")
    path = f"/v1/workspaces/{workspace_id}"
    # Always possible: a company that can't work must still be able to see why, and to pay.
    is_billing = request.url.path.lower().startswith(f"{path}/billing")
    may_pay = is_billing and row["suspended_for"] == "billing"
    if row["status"] != "active" and request.method != "GET" and not may_pay:
        state = "deactivated" if row["status"] == "cancelled" else row["status"]
        raise AppError(403, "workspace_inactive", f"This workspace is {state}.")
    # Once for each request, however often it opens the workspace.
    if not getattr(request.state, "counted", False):
        request.state.counted = True
        allowed = request.app.state.meter.allow(workspace_id)
        if not allowed and not is_billing and request.url.path.lower() != path:
            raise AppError(
                429,
                "request_limit_reached",
                "Your company has used today's requests on your plan. This resets at midnight UTC.",
            )
    await set_tenant(conn, workspace_id)
    return await load_context(conn, workspace_id, identity.user_id)


Workspace = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def require(permission: Permission) -> Callable[[WorkspaceContext], Awaitable[WorkspaceContext]]:
    async def check(ctx: Workspace) -> WorkspaceContext:
        ctx.require(permission)
        return ctx

    return check


class WorkspaceSession:
    """For work that waits on an outside service: open short transactions around the wait,
    so a slow answer never holds a database connection. Each one checks access again."""

    def __init__(
        self, request: Request, identity: Identity, workspace_id: UUID, permission: Permission
    ) -> None:
        self._request, self._identity = request, identity
        self._workspace_id, self._permission = workspace_id, permission

    @asynccontextmanager
    async def open(self) -> AsyncIterator[WorkspaceContext]:
        async with _active_user(self._request, self._identity) as conn:
            ctx = await get_workspace_context(
                self._workspace_id, self._request, self._identity, conn
            )
            ctx.require(self._permission)
            yield ctx

    settle = open


def session(permission: Permission) -> Callable[..., Awaitable[WorkspaceSession]]:
    async def check(
        workspace_id: UUID, request: Request, identity: CurrentIdentity
    ) -> WorkspaceSession:
        opened = WorkspaceSession(request, identity, workspace_id, permission)
        async with opened.open():
            return opened

    return check


# `no key` keeps two of these apart, but lets rows that only refer to the company in. A plain
# `for update` would block those too, and end in a deadlock with whoever is adding them.
LOCK_COMPANY = "select 1 from app.tenants where id = %s for no key update"


async def lock_workspace(
    ctx: WorkspaceContext, permission: Permission | None = None
) -> WorkspaceContext:
    """Serialise changes that depend on limits or authority, and recheck on current data."""
    await ctx.conn.execute(LOCK_COMPANY, (ctx.tenant_id,))
    current = await load_context(ctx.conn, ctx.tenant_id, ctx.user_id)
    current = replace(current, agent=ctx.agent, workflow=ctx.workflow)
    if permission:
        current.require(permission)
    return current
