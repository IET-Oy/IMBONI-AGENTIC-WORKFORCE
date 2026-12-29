"""Request dependencies. A route gets data access only through these.

scope="function" commits before the response is sent, so a failed commit can
never follow a success message.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from imboni.core.db import Connection, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import ROLE_PERMISSIONS, Permission, Role
from imboni.core.security import CurrentIdentity


async def _user_connection(
    request: Request, identity: CurrentIdentity
) -> AsyncIterator[Connection]:
    async with user_transaction(request.app.state.pool, identity.user_id) as conn:
        yield conn


UserConnection = Annotated[Connection, Depends(_user_connection, scope="function")]


@dataclass(frozen=True)
class WorkspaceContext:
    conn: Connection
    tenant_id: UUID
    user_id: UUID
    role: Role

    def can(self, permission: Permission) -> bool:
        return permission in ROLE_PERMISSIONS[self.role]


async def get_workspace_context(
    workspace_id: UUID, request: Request, identity: CurrentIdentity, conn: UserConnection
) -> WorkspaceContext:
    row = await fetch_one(
        conn,
        "select m.role, t.status from app.memberships m join app.tenants t on t.id = m.tenant_id"
        " where m.tenant_id = %s and m.user_id = %s and m.status = 'active'",
        (workspace_id, identity.user_id),
    )
    if row is None:
        # The same answer whether the workspace is missing or belongs to someone else.
        raise AppError(404, "workspace_not_found", "Workspace not found.")
    if row["status"] != "active" and request.method != "GET":
        raise AppError(403, "workspace_inactive", f"This workspace is {row['status']}.")
    await set_tenant(conn, workspace_id)
    return WorkspaceContext(conn, workspace_id, identity.user_id, Role(row["role"]))


Workspace = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def require(permission: Permission) -> Callable[[WorkspaceContext], Awaitable[WorkspaceContext]]:
    async def check(ctx: Workspace) -> WorkspaceContext:
        if not ctx.can(permission):
            raise AppError(403, "not_allowed", "Your role does not allow this.")
        return ctx

    return check


async def lock_workspace(
    ctx: WorkspaceContext, permission: Permission | None = None
) -> WorkspaceContext:
    """Serialise changes to membership, and recheck the caller's authority on current data."""
    await ctx.conn.execute("select 1 from app.tenants where id = %s for update", (ctx.tenant_id,))
    row = await fetch_one(
        ctx.conn,
        "select role from app.memberships"
        " where tenant_id = %s and user_id = %s and status = 'active'",
        (ctx.tenant_id, ctx.user_id),
    )
    if row is None:
        raise AppError(404, "workspace_not_found", "Workspace not found.")
    current = replace(ctx, role=Role(row["role"]))
    if permission and not current.can(permission):
        raise AppError(403, "not_allowed", "Your role does not allow this.")
    return current
