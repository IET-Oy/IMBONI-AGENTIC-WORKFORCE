from typing import Annotated
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit


class SaveDepartment(BaseModel):
    name: Annotated[str, text(80, 2)]
    description: Annotated[str, text(500)] = ""
    manager_member_id: UUID | None = None
    is_archived: bool = False


class Department(SaveDepartment):
    id: UUID
    manager_name: str | None
    member_count: int
    agent_count: int
    open_task_count: int


_SELECT = """
    select d.id, d.name, d.description, d.manager_member_id, d.is_archived,
      coalesce(nullif(u.full_name, ''), u.email) as manager_name,
      (select count(*) from app.memberships x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.status = 'active') as member_count,
      (select count(*) from app.agents x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.status <> 'archived') as agent_count,
      (select count(*) from app.tasks x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.status in ('open', 'in_progress', 'blocked'))
        as open_task_count
    from app.departments d
      left join app.memberships m on m.id = d.manager_member_id
      left join app.users u on u.id = m.user_id
    where d.tenant_id = %(tenant)s
"""
_NAME_TAKEN = AppError(409, "name_taken", "Another department already has this name.")


async def list_departments(ctx: WorkspaceContext) -> list[Department]:
    rows = await fetch_all(
        ctx.conn, _SELECT + " order by d.is_archived, lower(d.name)", {"tenant": ctx.tenant_id}
    )
    return [Department.model_validate(row) for row in rows]


async def get(ctx: WorkspaceContext, department_id: UUID) -> Department:
    row = await fetch_one(
        ctx.conn,
        _SELECT + " and d.id = %(id)s",
        {"tenant": ctx.tenant_id, "id": department_id},
    )
    if row is None:
        raise AppError(404, "department_not_found", "Department not found.")
    return Department.model_validate(row)


async def require_open(ctx: WorkspaceContext, department_id: UUID | None) -> None:
    """Check a department before linking something to it. None means the whole company."""
    if department_id is None:
        return
    row = await fetch_one(
        ctx.conn,
        "select is_archived from app.departments where id = %s and tenant_id = %s",
        (department_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(422, "invalid_reference", "That department isn't in this company.")
    if row["is_archived"]:
        raise AppError(422, "department_archived", "That department is archived.")


async def create(ctx: WorkspaceContext, body: SaveDepartment) -> Department:
    ctx = await lock_workspace(ctx, Permission.DEPARTMENTS_MANAGE)
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.departments"
            " (tenant_id, name, description, manager_member_id, is_archived)"
            " values (%s, %s, %s, %s, %s) returning id",
            (
                ctx.tenant_id,
                body.name,
                body.description,
                body.manager_member_id,
                body.is_archived,
            ),
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "department.created",
        target_type="department",
        target_id=row["id"],
        target_label=body.name,
    )
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, department_id: UUID, body: SaveDepartment) -> Department:
    ctx = await lock_workspace(ctx, Permission.DEPARTMENTS_MANAGE)
    before = await get(ctx, department_id)
    try:
        await ctx.conn.execute(
            "update app.departments set name = %s, description = %s, manager_member_id = %s,"
            " is_archived = %s where id = %s and tenant_id = %s",
            (
                body.name,
                body.description,
                body.manager_member_id,
                body.is_archived,
                department_id,
                ctx.tenant_id,
            ),
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    after = await get(ctx, department_id)
    changes = audit.changes(before, after, ("name", "description", "manager_name", "is_archived"))
    if changes:
        await audit.record(
            ctx,
            "department.updated",
            target_type="department",
            target_id=department_id,
            target_label=after.name,
            details=changes,
        )
    return after
