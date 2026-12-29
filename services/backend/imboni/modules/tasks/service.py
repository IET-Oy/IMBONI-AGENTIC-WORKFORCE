from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import departments

TaskStatus = Literal["open", "in_progress", "blocked", "done", "cancelled"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
TaskView = Literal["all", "mine", "active", "overdue"]


class SaveTask(BaseModel):
    title: Title
    description: LongText = ""
    priority: TaskPriority = "normal"
    due_on: date | None = None
    department_id: UUID | None = None
    assignee_member_id: UUID | None = None


class SetTaskStatus(BaseModel):
    status: TaskStatus


class Task(SaveTask):
    id: UUID
    status: TaskStatus
    department_name: str | None
    assignee_name: str | None
    created_by_name: str
    is_overdue: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_set_status: bool


# Overdue is judged by the date where the company is, not where the server is.
_SELECT = """
    select t.*, d.name as department_name,
      coalesce(nullif(au.full_name, ''), au.email) as assignee_name,
      coalesce(nullif(cu.full_name, ''), cu.email, 'Former member') as created_by_name,
      coalesce(t.due_on < (now() at time zone s.timezone)::date
        and t.status in ('open', 'in_progress', 'blocked'), false) as is_overdue
    from app.tasks t
      join app.company_settings s on s.tenant_id = t.tenant_id
      left join app.departments d on d.id = t.department_id
      left join app.memberships am on am.id = t.assignee_member_id
      left join app.users au on au.id = am.user_id
      left join app.users cu on cu.id = t.created_by
    where t.tenant_id = %(tenant)s
"""
# Who may change a task: its creator, its assignee (status only), or a manager in reach.
_RIGHTS = """
    select x.*,
      (%(manage)s and (not %(scoped)s or x.department_id is not distinct from %(my_department)s
         and x.department_id is not null))
        or (%(create)s and x.created_by = %(user)s) as can_edit,
      (%(manage)s and (not %(scoped)s or x.department_id is not distinct from %(my_department)s
         and x.department_id is not null))
        or (%(create)s and (x.created_by = %(user)s
          or x.assignee_member_id is not distinct from %(member)s))
        as can_set_status
    from ({inner}) x
"""


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "member": ctx.member_id,
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "create": ctx.can(Permission.TASKS_CREATE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    view: TaskView,
    status: TaskStatus | None,
    department_id: UUID | None,
) -> Page[Task]:
    inner = (
        _SELECT
        + """
          and (%(query)s::text is null
               or strpos(lower(t.title || ' ' || t.description), lower(%(query)s)) > 0)
          and (%(status)s::text is null or t.status = %(status)s)
          and (%(department)s::uuid is null or t.department_id = %(department)s)
        """
    )
    filtered = (
        _RIGHTS.format(inner=inner)
        + """
        where %(view)s = 'all'
          or (%(view)s = 'overdue' and x.is_overdue)
          or (x.status in ('open', 'in_progress', 'blocked') and (%(view)s = 'active'
              or (%(view)s = 'mine' and x.assignee_member_id = %(member)s)))
        """
    )
    return await paginate(
        ctx.conn,
        Task,
        filtered,
        {
            **_params(ctx),
            "query": query,
            "status": status,
            "department": department_id,
            "view": view,
        },
        order="due_on nulls last, created_at desc, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, task_id: UUID) -> Task:
    row = await fetch_one(
        ctx.conn,
        _RIGHTS.format(inner=_SELECT + " and t.id = %(id)s"),
        {**_params(ctx), "id": task_id},
    )
    if row is None:
        raise AppError(404, "task_not_found", "Task not found.")
    return Task.model_validate(row)


async def _lock(ctx: WorkspaceContext, task_id: UUID) -> Task:
    await ctx.conn.execute(
        "select 1 from app.tasks where id = %s and tenant_id = %s for update",
        (task_id, ctx.tenant_id),
    )
    return await get(ctx, task_id)


async def _check_assignee(ctx: WorkspaceContext, member_id: UUID | None) -> None:
    if member_id is None:
        return
    found = await fetch_one(
        ctx.conn,
        "select 1 from app.memberships where id = %s and tenant_id = %s and status = 'active'",
        (member_id, ctx.tenant_id),
    )
    if found is None:
        raise AppError(422, "invalid_reference", "Choose an active member of this company.")


async def create(ctx: WorkspaceContext, body: SaveTask) -> Task:
    await departments.require_open(ctx, body.department_id)
    await _check_assignee(ctx, body.assignee_member_id)
    row = await fetch_one(
        ctx.conn,
        "insert into app.tasks (tenant_id, title, description, priority, due_on, department_id,"
        " assignee_member_id, created_by) values (%(tenant)s, %(title)s, %(description)s,"
        " %(priority)s, %(due_on)s, %(department_id)s, %(assignee_member_id)s, %(user)s)"
        " returning id",
        {**body.model_dump(), "tenant": ctx.tenant_id, "user": ctx.user_id},
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx, "task.created", target_type="task", target_id=row["id"], target_label=body.title
    )
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, task_id: UUID, body: SaveTask) -> Task:
    before = await _lock(ctx, task_id)
    if not before.can_edit:
        raise not_allowed()
    if body.department_id != before.department_id:
        await departments.require_open(ctx, body.department_id)
    if body.assignee_member_id != before.assignee_member_id:
        await _check_assignee(ctx, body.assignee_member_id)
    await ctx.conn.execute(
        "update app.tasks set title = %(title)s, description = %(description)s,"
        " priority = %(priority)s, due_on = %(due_on)s, department_id = %(department_id)s,"
        " assignee_member_id = %(assignee_member_id)s where id = %(id)s and tenant_id = %(tenant)s",
        {**body.model_dump(), "id": task_id, "tenant": ctx.tenant_id},
    )
    after = await get(ctx, task_id)
    changes = audit.changes(
        before,
        after,
        ("title", "description", "priority", "due_on", "department_name", "assignee_name"),
    )
    if changes:
        await audit.record(
            ctx,
            "task.updated",
            target_type="task",
            target_id=task_id,
            target_label=after.title,
            details=changes,
        )
    return after


async def set_status(ctx: WorkspaceContext, task_id: UUID, status: TaskStatus) -> Task:
    before = await _lock(ctx, task_id)
    if not before.can_set_status:
        raise not_allowed()
    if status == before.status:
        return before
    await ctx.conn.execute(
        "update app.tasks set status = %(status)s,"
        " completed_at = case when %(status)s = 'done' then now() end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {"status": status, "id": task_id, "tenant": ctx.tenant_id},
    )
    await audit.record(
        ctx,
        "task.status_changed",
        target_type="task",
        target_id=task_id,
        target_label=before.title,
        details={"from": before.status, "to": status},
    )
    return await get(ctx, task_id)
