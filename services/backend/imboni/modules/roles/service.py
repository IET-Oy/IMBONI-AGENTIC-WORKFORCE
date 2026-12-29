"""Company-defined roles.

The rule that prevents escalation: nobody can create, change, assign or remove
authority that they do not hold themselves.
"""

from typing import Annotated
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit


class PermissionInfo(BaseModel):
    code: Permission
    area: str
    description: str
    company_wide: bool


class RoleSummary(BaseModel):
    id: UUID
    name: str
    is_owner: bool


class Role(RoleSummary):
    description: str
    is_default: bool
    department_scoped: bool
    permissions: list[Permission]
    member_count: int
    can_assign: bool


class SaveRole(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    department_scoped: bool = False
    permissions: set[Permission]


_SELECT = """
    select r.id, r.name, r.description, r.department_scoped,
      coalesce(r.key = 'owner', false) as is_owner,
      r.key is not null as is_default,
      array(select permission_code from app.role_permissions p where p.role_id = r.id order by 1)
        as permissions,
      (select count(*) from app.memberships m where m.tenant_id = r.tenant_id and m.role_id = r.id)
        as member_count
    from app.roles r where r.tenant_id = %(tenant)s
"""
_ORDER = (
    " order by array_position(array['owner','administrator','department_manager','supervisor',"
    "'employee','read_only'], r.key) nulls last, lower(r.name)"
)


def may_grant(
    ctx: WorkspaceContext, *, is_owner: bool, department_scoped: bool, permissions: set[Permission]
) -> bool:
    if ctx.is_owner:
        return True
    if is_owner or (ctx.department_scoped and not department_scoped):
        return False
    return permissions <= ctx.permissions


async def list_permissions(ctx: WorkspaceContext) -> list[PermissionInfo]:
    rows = await fetch_all(ctx.conn, "select * from app.permissions order by position")
    return [PermissionInfo.model_validate(row) for row in rows]


def _to_role(ctx: WorkspaceContext, row: dict[str, object]) -> Role:
    role = Role.model_validate({**row, "can_assign": False})
    if role.is_owner:
        role.permissions = sorted(Permission)
    role.can_assign = may_grant(
        ctx,
        is_owner=role.is_owner,
        department_scoped=role.department_scoped,
        permissions=set(role.permissions),
    )
    return role


async def list_roles(ctx: WorkspaceContext) -> list[Role]:
    rows = await fetch_all(ctx.conn, _SELECT + _ORDER, {"tenant": ctx.tenant_id})
    return [_to_role(ctx, row) for row in rows]


async def get(ctx: WorkspaceContext, role_id: UUID) -> Role:
    row = await fetch_one(
        ctx.conn, _SELECT + " and r.id = %(id)s", {"tenant": ctx.tenant_id, "id": role_id}
    )
    if row is None:
        raise AppError(404, "role_not_found", "Role not found.")
    return _to_role(ctx, row)


async def require_assignable(ctx: WorkspaceContext, role_id: UUID) -> Role:
    role = await get(ctx, role_id)
    if not role.can_assign:
        raise not_allowed("That role has more authority than yours, so you can't manage it.")
    return role


async def _check(ctx: WorkspaceContext, body: SaveRole) -> None:
    if not may_grant(
        ctx,
        is_owner=False,
        department_scoped=body.department_scoped,
        permissions=body.permissions,
    ):
        raise not_allowed("You can only give permissions that you have yourself.")
    if body.department_scoped:
        wide = {p.code for p in await list_permissions(ctx) if p.company_wide}
        if wide & body.permissions:
            raise AppError(
                422,
                "invalid_request",
                "A role limited to one department can't have company-wide permissions.",
            )


async def _save_permissions(
    ctx: WorkspaceContext, role_id: UUID, permissions: set[Permission]
) -> None:
    codes = sorted(permissions)
    await ctx.conn.execute(
        "delete from app.role_permissions"
        " where role_id = %s and permission_code <> all(%s::text[])",
        (role_id, codes),
    )
    await ctx.conn.execute(
        "insert into app.role_permissions (tenant_id, role_id, permission_code)"
        " select %s, %s, unnest(%s::text[]) on conflict do nothing",
        (ctx.tenant_id, role_id, codes),
    )


_NAME_TAKEN = AppError(409, "name_taken", "Another role already has this name.")


async def create(ctx: WorkspaceContext, body: SaveRole) -> Role:
    ctx = await lock_workspace(ctx, Permission.ROLES_MANAGE)
    await _check(ctx, body)
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.roles (tenant_id, name, description, department_scoped)"
            " values (%s, %s, %s, %s) returning id",
            (ctx.tenant_id, body.name, body.description, body.department_scoped),
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await _save_permissions(ctx, row["id"], body.permissions)
    await audit.record(
        ctx,
        "role.created",
        target_type="role",
        target_id=row["id"],
        target_label=body.name,
        details={"added": sorted(body.permissions)},
    )
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, role_id: UUID, body: SaveRole) -> Role:
    ctx = await lock_workspace(ctx, Permission.ROLES_MANAGE)
    before = await require_assignable(ctx, role_id)
    if before.is_owner:
        raise not_allowed("The owner role can't be changed.")
    await _check(ctx, body)
    try:
        await ctx.conn.execute(
            "update app.roles set name = %s, description = %s, department_scoped = %s"
            " where id = %s and tenant_id = %s",
            (body.name, body.description, body.department_scoped, role_id, ctx.tenant_id),
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    await _save_permissions(ctx, role_id, body.permissions)
    held = set(before.permissions)
    await audit.record(
        ctx,
        "role.updated",
        target_type="role",
        target_id=role_id,
        target_label=body.name,
        details={
            "added": sorted(body.permissions - held),
            "removed": sorted(held - body.permissions),
            **({"renamed_from": before.name} if before.name != body.name else {}),
        },
    )
    return await get(ctx, role_id)


async def delete(ctx: WorkspaceContext, role_id: UUID) -> None:
    ctx = await lock_workspace(ctx, Permission.ROLES_MANAGE)
    role = await require_assignable(ctx, role_id)
    if role.is_default:
        raise AppError(409, "default_role", "Default roles can be changed but not deleted.")
    used = await fetch_one(
        ctx.conn,
        "select exists (select 1 from app.memberships where role_id = %(id)s)"
        " or exists (select 1 from app.invitations where role_id = %(id)s) as used",
        {"id": role_id},
    )
    if used and used["used"]:
        raise AppError(
            409,
            "role_in_use",
            "People or invitations use this role. It has to stay for the record.",
        )
    await audit.record(
        ctx, "role.deleted", target_type="role", target_id=role_id, target_label=role.name
    )
    await ctx.conn.execute(
        "delete from app.roles where id = %s and tenant_id = %s", (role_id, ctx.tenant_id)
    )
