"""Request dependencies. A route gets data access only through these.

scope="function" commits before the response is sent, so a failed commit can
never follow a success message.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from imboni.core.db import Connection, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.core.security import CurrentIdentity


async def _user_connection(
    request: Request, identity: CurrentIdentity
) -> AsyncIterator[Connection]:
    async with user_transaction(request.app.state.pool, identity.user_id) as conn:
        user = await fetch_one(
            conn, "select status from app.users where id = %s", (identity.user_id,)
        )
        if user is None:
            raise AppError(401, "not_authenticated", "Sign in to continue.")
        if user["status"] != "active":
            raise AppError(403, "account_inactive", f"Your account is {user['status']}.")
        yield conn


UserConnection = Annotated[Connection, Depends(_user_connection, scope="function")]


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


async def _load_context(conn: Connection, tenant_id: UUID, user_id: UUID) -> WorkspaceContext:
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
        "select t.status from app.memberships m join app.tenants t on t.id = m.tenant_id"
        " where m.tenant_id = %s and m.user_id = %s and m.status = 'active'",
        (workspace_id, identity.user_id),
    )
    if row is None:
        # The same answer whether the workspace is missing or belongs to someone else.
        raise AppError(404, "workspace_not_found", "Workspace not found.")
    if row["status"] != "active" and request.method != "GET":
        state = "deactivated" if row["status"] == "cancelled" else row["status"]
        raise AppError(403, "workspace_inactive", f"This workspace is {state}.")
    await set_tenant(conn, workspace_id)
    return await _load_context(conn, workspace_id, identity.user_id)


Workspace = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def require(permission: Permission) -> Callable[[WorkspaceContext], Awaitable[WorkspaceContext]]:
    async def check(ctx: Workspace) -> WorkspaceContext:
        ctx.require(permission)
        return ctx

    return check


async def lock_workspace(
    ctx: WorkspaceContext, permission: Permission | None = None
) -> WorkspaceContext:
    """Serialise changes that depend on limits or authority, and recheck on current data."""
    await ctx.conn.execute("select 1 from app.tenants where id = %s for update", (ctx.tenant_id,))
    current = await _load_context(ctx.conn, ctx.tenant_id, ctx.user_id)
    if permission:
        current.require(permission)
    return current
