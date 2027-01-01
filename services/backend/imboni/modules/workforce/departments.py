from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce.catalogue import Autonomy
from imboni.modules.workforce.defaults import DEPARTMENTS, kpi
from imboni.modules.workforce.links import Link, replace_documents, visible
from imboni.modules.workforce.profile import Ids, Kpis, Lines, Tools

DepartmentStatus = Literal["active", "inactive", "archived"]


class Procedure(BaseModel):
    title: Annotated[str, text(120, 2)]
    body: Annotated[str, text(5000, 1)]


class DepartmentConfig(BaseModel):
    """Stored in the config column."""

    objectives: Lines = []
    kpis: Kpis = []
    procedures: Annotated[list[Procedure], Field(max_length=20)] = []
    knowledge_notes: Annotated[str, text(8000)] = ""
    # The ceiling for every AI employee in the department.
    blocked_tools: Tools = []
    max_autonomy: Autonomy = "controlled_autonomous"


class SaveDepartment(DepartmentConfig):
    name: Annotated[str, text(80, 2)]
    description: Annotated[str, text(500)] = ""
    status: DepartmentStatus = "active"
    parent_id: UUID | None = None
    manager_member_id: UUID | None = None
    document_ids: Ids = []


class UpdateDepartment(SaveDepartment):
    # The version this edit started from, so nobody overwrites a change they haven't seen.
    updated_at: datetime


class Department(BaseModel):
    id: UUID
    name: str
    description: str
    status: DepartmentStatus
    parent_id: UUID | None
    parent_name: str | None
    manager_member_id: UUID | None
    manager_name: str | None
    member_count: int
    agent_count: int
    open_task_count: int


class DepartmentDetail(SaveDepartment):
    id: UUID
    parent_name: str | None
    manager_name: str | None
    documents: list[Link]
    member_count: int
    agent_count: int
    open_task_count: int
    updated_at: datetime


class Added(BaseModel):
    added: int


_SELECT = """
    select d.id, d.name, d.description, d.status, d.manager_member_id, d.parent_id, d.config,
      d.updated_at, p.name as parent_name,
      coalesce(nullif(u.full_name, ''), u.email) as manager_name,
      (select count(*) from app.memberships x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.status = 'active') as member_count,
      (select count(*) from app.agents x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.status <> 'archived') as agent_count,
      (select count(*) from app.tasks x where x.tenant_id = d.tenant_id
        and x.department_id = d.id and x.daily_report_id is null
        and x.status in ('open', 'in_progress', 'blocked'))
        as open_task_count,
      coalesce((select jsonb_agg(jsonb_build_object('id', f.id, 'name', f.name) order by f.name)
        from app.department_documents l join app.documents f on f.id = l.document_id
        where l.department_id = d.id), '[]') as documents
    from app.departments d
      left join app.departments p on p.id = d.parent_id
      left join app.memberships m on m.id = d.manager_member_id
      left join app.users u on u.id = m.user_id
    where d.tenant_id = %(tenant)s
"""
_NAME_TAKEN = AppError(409, "name_taken", "Another department already has this name.")


async def list_departments(ctx: WorkspaceContext) -> list[Department]:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " order by d.status = 'archived', lower(d.name)",
        {"tenant": ctx.tenant_id},
    )
    return [Department.model_validate(row) for row in rows]


async def get(ctx: WorkspaceContext, department_id: UUID) -> DepartmentDetail:
    row = await fetch_one(
        ctx.conn,
        _SELECT + " and d.id = %(id)s",
        {"tenant": ctx.tenant_id, "id": department_id},
    )
    if row is None:
        raise AppError(404, "department_not_found", "Department not found.")
    documents = visible(ctx, row["documents"])
    return DepartmentDetail.model_validate(
        {
            **row,
            **row["config"],
            "documents": documents,
            "document_ids": [d.id for d in documents],
        }
    )


async def require_open(ctx: WorkspaceContext, department_id: UUID | None) -> None:
    """Check a department before linking something to it. None means the whole company."""
    if department_id is None:
        return
    row = await fetch_one(
        ctx.conn,
        "select status from app.departments where id = %s and tenant_id = %s",
        (department_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(422, "invalid_reference", "That department isn't in this company.")
    if row["status"] != "active":
        raise AppError(422, f"department_{row['status']}", f"That department is {row['status']}.")


async def _check_parent(
    ctx: WorkspaceContext, department_id: UUID | None, parent_id: UUID | None
) -> None:
    await require_open(ctx, parent_id)
    loop = await fetch_one(
        ctx.conn,
        "with recursive above as ("
        " select id, parent_id from app.departments where id = %(parent)s"
        " union select d.id, d.parent_id from app.departments d join above a on d.id = a.parent_id)"
        " select 1 from above where id = %(id)s",
        {"parent": parent_id, "id": department_id},
    )
    if loop:
        raise AppError(422, "reporting_loop", "A department can't be inside one of its own parts.")


def _params(ctx: WorkspaceContext, body: SaveDepartment) -> dict[str, object]:
    return {
        **body.model_dump(include={"name", "description", "status", "parent_id"}),
        "manager_member_id": body.manager_member_id,
        "config": Jsonb(body.model_dump(mode="json", include=set(DepartmentConfig.model_fields))),
        "tenant": ctx.tenant_id,
    }


async def create(ctx: WorkspaceContext, body: SaveDepartment) -> DepartmentDetail:
    ctx = await lock_workspace(ctx, Permission.DEPARTMENTS_MANAGE)
    await _check_parent(ctx, None, body.parent_id)
    department_id = await _insert(ctx, body)
    await replace_documents(ctx, "department", department_id, [], body.document_ids)
    await audit.record(
        ctx,
        "department.created",
        target_type="department",
        target_id=department_id,
        target_label=body.name,
    )
    return await get(ctx, department_id)


async def _insert(
    ctx: WorkspaceContext, body: SaveDepartment, template_code: str | None = None
) -> UUID:
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.departments (tenant_id, name, description, status, parent_id,"
            " manager_member_id, config, template_code) values (%(tenant)s, %(name)s,"
            " %(description)s, %(status)s, %(parent_id)s, %(manager_member_id)s, %(config)s,"
            " %(template)s) returning id",
            {**_params(ctx, body), "template": template_code},
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    return UUID(str(row["id"]))


async def add_defaults(ctx: WorkspaceContext) -> Added:
    """Add the default departments this company doesn't have. Never changes existing ones."""
    ctx = await lock_workspace(ctx, Permission.DEPARTMENTS_MANAGE)
    rows = await fetch_all(
        ctx.conn,
        "select lower(name) as name, template_code from app.departments where tenant_id = %s",
        (ctx.tenant_id,),
    )
    names, codes = {r["name"] for r in rows}, {r["template_code"] for r in rows}
    missing = [d for d in DEPARTMENTS if d.code not in codes and d.name.lower() not in names]
    for default in missing:
        title, body = default.procedure
        await _insert(
            ctx,
            SaveDepartment(
                name=default.name,
                description=default.description,
                objectives=list(default.objectives),
                kpis=[kpi(goal) for goal in default.kpis],
                procedures=[Procedure(title=title, body=body)],
            ),
            default.code,
        )
    if missing:
        await audit.record(
            ctx,
            "department.defaults_added",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label=f"{len(missing)} default departments",
        )
    return Added(added=len(missing))


async def update(
    ctx: WorkspaceContext, department_id: UUID, body: UpdateDepartment
) -> DepartmentDetail:
    ctx = await lock_workspace(ctx, Permission.DEPARTMENTS_MANAGE)
    before = await get(ctx, department_id)
    if body.updated_at != before.updated_at:
        raise AppError(
            409, "changed_meanwhile", "Someone else changed this department. Reload to see it."
        )
    if body.parent_id != before.parent_id:
        await _check_parent(ctx, department_id, body.parent_id)
    if body.status == "archived" and before.status != "archived":
        await _require_no_parts(ctx, department_id)
    if before.status == "archived" and body.status != "archived":
        await _check_parent(ctx, department_id, body.parent_id)
    try:
        await ctx.conn.execute(
            "update app.departments set name = %(name)s, description = %(description)s,"
            " status = %(status)s, parent_id = %(parent_id)s,"
            " manager_member_id = %(manager_member_id)s, config = %(config)s"
            " where id = %(id)s and tenant_id = %(tenant)s",
            {**_params(ctx, body), "id": department_id},
        )
    except UniqueViolation as exc:
        raise _NAME_TAKEN from exc
    await replace_documents(
        ctx, "department", department_id, before.document_ids, body.document_ids
    )
    after = await get(ctx, department_id)
    changes = audit.changes(
        before,
        after,
        ("name", "description", "manager_name", "status", "parent_name", "max_autonomy"),
    )
    longer = audit.changes(
        before,
        after,
        ("objectives", "kpis", "procedures", "knowledge_notes", "documents", "blocked_tools"),
    )
    if longer:
        changes["also_changed"] = list(longer)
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


async def _require_no_parts(ctx: WorkspaceContext, department_id: UUID) -> None:
    part = await fetch_one(
        ctx.conn,
        "select name from app.departments where tenant_id = %s and parent_id = %s"
        " and status <> 'archived' limit 1",
        (ctx.tenant_id, department_id),
    )
    if part:
        raise AppError(
            409, "department_has_parts", f"Move or archive “{part['name']}” first. It's inside."
        )
