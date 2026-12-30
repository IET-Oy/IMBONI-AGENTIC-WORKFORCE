"""Projects: a name, a department and a date for tasks that belong together."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import departments

ProjectStatus = Literal["active", "completed", "archived"]


class SaveProject(BaseModel):
    name: Annotated[str, text(120, 2)]
    description: Annotated[str, text(2000)] = ""
    department_id: UUID | None = None
    due_on: date | None = None
    status: ProjectStatus = "active"


class Project(SaveProject):
    """The numbers are counted from its tasks."""

    id: UUID
    department_name: str | None
    tasks: int
    tasks_done: int
    tasks_overdue: int
    created_at: datetime
    can_edit: bool


_SELECT = """
    select p.*, d.name as department_name, c.tasks, c.tasks_done, c.tasks_overdue,
      %(manage)s and (not %(scoped)s or p.department_id is not distinct from %(my_department)s
        and p.department_id is not null) as can_edit
    from app.projects p left join app.departments d on d.id = p.department_id
      cross join lateral (
        select count(*) filter (where t.status <> 'cancelled') as tasks,
          count(*) filter (where t.status = 'done') as tasks_done,
          count(*) filter (where t.status in ('open', 'in_progress', 'blocked')
            and t.due_on < (now() at time zone s.timezone)::date) as tasks_overdue
        from app.tasks t join app.company_settings s on s.tenant_id = t.tenant_id
        where t.tenant_id = p.tenant_id and t.project_id = p.id) c
    where p.tenant_id = %(tenant)s
"""


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, query: str | None, status: ProjectStatus | None
) -> Page[Project]:
    return await paginate(
        ctx.conn,
        Project,
        _SELECT + " and (%(query)s::text is null or strpos(lower(p.name), lower(%(query)s)) > 0)"
        " and (%(status)s::text is null or p.status = %(status)s)",
        {**_params(ctx), "query": query, "status": status},
        order="due_on nulls last, name, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, project_id: UUID) -> Project:
    row = await fetch_one(
        ctx.conn, _SELECT + " and p.id = %(id)s", {**_params(ctx), "id": project_id}
    )
    if row is None:
        raise AppError(404, "project_not_found", "Project not found.")
    return Project.model_validate(row)


async def _check(ctx: WorkspaceContext, body: SaveProject, project_id: UUID | None) -> None:
    ctx.require_in(Permission.TASKS_MANAGE, body.department_id)
    same = await fetch_one(
        ctx.conn,
        "select 1 from app.projects where tenant_id = %s and lower(name) = lower(%s)"
        " and id is distinct from %s",
        (ctx.tenant_id, body.name, project_id),
    )
    if same:
        raise AppError(409, "name_taken", "There is already a project with this name.")


async def create(ctx: WorkspaceContext, body: SaveProject) -> Project:
    await departments.require_open(ctx, body.department_id)
    await _check(ctx, body, None)
    row = await fetch_one(
        ctx.conn,
        "insert into app.projects (tenant_id, name, description, department_id, due_on, status,"
        " created_by) values (%(tenant)s, %(name)s, %(description)s, %(department_id)s,"
        " %(due_on)s, %(status)s, %(user)s) returning id",
        {**body.model_dump(), "tenant": ctx.tenant_id, "user": ctx.user_id},
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx, "project.created", target_type="project", target_id=row["id"], target_label=body.name
    )
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, project_id: UUID, body: SaveProject) -> Project:
    await ctx.conn.execute(
        "select 1 from app.projects where id = %s and tenant_id = %s for update",
        (project_id, ctx.tenant_id),
    )
    before = await get(ctx, project_id)
    if not before.can_edit:
        raise not_allowed()
    if body.department_id != before.department_id:
        await departments.require_open(ctx, body.department_id)
    await _check(ctx, body, project_id)
    await ctx.conn.execute(
        "update app.projects set name = %(name)s, description = %(description)s,"
        " department_id = %(department_id)s, due_on = %(due_on)s, status = %(status)s"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {**body.model_dump(), "id": project_id, "tenant": ctx.tenant_id},
    )
    after = await get(ctx, project_id)
    changes = audit.changes(
        before, after, ("name", "description", "department_name", "due_on", "status")
    )
    if changes:
        await audit.record(
            ctx,
            "project.updated",
            target_type="project",
            target_id=project_id,
            target_label=after.name,
            details=changes,
        )
    return after
