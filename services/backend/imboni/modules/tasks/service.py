from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import agents, departments

TaskStatus = Literal["open", "in_progress", "blocked", "done", "cancelled"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
TaskView = Literal["all", "mine", "active", "overdue"]


class SaveTask(BaseModel):
    title: Title
    description: LongText = ""
    priority: TaskPriority = "normal"
    due_on: date | None = None
    department_id: UUID | None = None
    # A person or an AI employee, not both.
    assignee_member_id: UUID | None = None
    assignee_agent_id: UUID | None = None

    @model_validator(mode="after")
    def _one_assignee(self) -> Self:
        if self.assignee_member_id and self.assignee_agent_id:
            raise ValueError("Assign the task to a person or an AI employee, not both")
        return self


class SetTaskStatus(BaseModel):
    status: TaskStatus


class AgentWork(BaseModel):
    """Counted from real tasks. Nothing here is estimated."""

    as_of: datetime
    open: int
    overdue: int
    completed: int
    completed_last_30_days: int
    completed_with_due_date: int
    completed_on_time: int


class Task(SaveTask):
    id: UUID
    status: TaskStatus
    department_name: str | None
    assignee_name: str | None
    created_by_name: str
    # Set when an AI employee added the task while working for that person.
    created_by_agent_name: str | None
    # Set when it is part of an initiative of the Chief of Staff.
    initiative_id: UUID | None
    is_overdue: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_set_status: bool


# Overdue is judged by the date where the company is, not where the server is.
_SELECT = """
    select t.*, d.name as department_name,
      coalesce(aa.display_name, nullif(au.full_name, ''), au.email) as assignee_name,
      coalesce(nullif(cu.full_name, ''), cu.email, 'Former member') as created_by_name,
      ca.display_name as created_by_agent_name,
      coalesce(t.due_on < (now() at time zone s.timezone)::date
        and t.status in ('open', 'in_progress', 'blocked'), false) as is_overdue
    from app.tasks t
      join app.company_settings s on s.tenant_id = t.tenant_id
      left join app.departments d on d.id = t.department_id
      left join app.memberships am on am.id = t.assignee_member_id
      left join app.users au on au.id = am.user_id
      left join app.agents aa on aa.id = t.assignee_agent_id
      left join app.users cu on cu.id = t.created_by
      left join app.agents ca on ca.id = t.created_by_agent_id
    where t.tenant_id = %(tenant)s
      -- An initiative is private to the person who asked and to roles that see all AI work.
      and (t.initiative_id is null or %(all_work)s or t.created_by = %(user)s
        or t.assignee_member_id = %(member)s)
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
        "all_work": ctx.can(Permission.EXECUTIONS_READ),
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
    agent_id: UUID | None,
) -> Page[Task]:
    inner = (
        _SELECT
        + """
          and (%(query)s::text is null
               or strpos(lower(t.title || ' ' || t.description), lower(%(query)s)) > 0)
          and (%(status)s::text is null or t.status = %(status)s)
          and (%(department)s::uuid is null or t.department_id = %(department)s)
          and (%(agent)s::uuid is null or t.assignee_agent_id = %(agent)s)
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
            "agent": agent_id,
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


async def _check_assignee(
    ctx: WorkspaceContext, member_id: UUID | None, agent_id: UUID | None
) -> None:
    if agent_id:
        await agents.get_active(ctx, agent_id)
    if member_id is None:
        return
    found = await fetch_one(
        ctx.conn,
        "select 1 from app.memberships where id = %s and tenant_id = %s and status = 'active'",
        (member_id, ctx.tenant_id),
    )
    if found is None:
        raise AppError(422, "invalid_reference", "Choose an active member of this company.")


async def create(
    ctx: WorkspaceContext, body: SaveTask, *, initiative_id: UUID | None = None
) -> Task:
    await departments.require_open(ctx, body.department_id)
    await _check_assignee(ctx, body.assignee_member_id, body.assignee_agent_id)
    row = await fetch_one(
        ctx.conn,
        "insert into app.tasks (tenant_id, title, description, priority, due_on, department_id,"
        " assignee_member_id, assignee_agent_id, created_by, created_by_agent_id,"
        " initiative_id)"
        " values (%(tenant)s, %(title)s,"
        " %(description)s, %(priority)s, %(due_on)s, %(department_id)s, %(assignee_member_id)s,"
        " %(assignee_agent_id)s, %(user)s, %(agent)s, %(initiative)s)"
        " returning id",
        {
            **body.model_dump(),
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "agent": ctx.agent and ctx.agent.id,
            "initiative": initiative_id,
        },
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
    if (body.assignee_member_id, body.assignee_agent_id) != (
        before.assignee_member_id,
        before.assignee_agent_id,
    ):
        await _check_assignee(ctx, body.assignee_member_id, body.assignee_agent_id)
    await ctx.conn.execute(
        "update app.tasks set title = %(title)s, description = %(description)s,"
        " priority = %(priority)s, due_on = %(due_on)s, department_id = %(department_id)s,"
        " assignee_member_id = %(assignee_member_id)s, assignee_agent_id = %(assignee_agent_id)s"
        " where id = %(id)s and tenant_id = %(tenant)s",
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
    return await _write_status(ctx, before, status)


async def record_status(ctx: WorkspaceContext, task_id: UUID, status: TaskStatus) -> None:
    """For the coordinator: what happened to work of an initiative, from its own records."""
    await _write_status(ctx, await _lock(ctx, task_id), status)


async def _write_status(ctx: WorkspaceContext, before: Task, status: TaskStatus) -> Task:
    if status == before.status:
        return before
    task_id = before.id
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


async def agent_work(ctx: WorkspaceContext, agent_id: UUID) -> AgentWork:
    await agents.get(ctx, agent_id)
    row = await fetch_one(
        ctx.conn,
        """
        select now() as as_of,
          count(*) filter (where t.status in ('open', 'in_progress', 'blocked')) as open,
          count(*) filter (where t.status in ('open', 'in_progress', 'blocked')
            and t.due_on < (now() at time zone s.timezone)::date) as overdue,
          count(*) filter (where t.status = 'done') as completed,
          count(*) filter (where t.status = 'done'
            and t.completed_at > now() - interval '30 days') as completed_last_30_days,
          count(*) filter (where t.status = 'done' and t.due_on is not null)
            as completed_with_due_date,
          count(*) filter (where t.status = 'done'
            and (t.completed_at at time zone s.timezone)::date <= t.due_on) as completed_on_time
        from app.company_settings s
          left join app.tasks t on t.tenant_id = s.tenant_id and t.assignee_agent_id = %(agent)s
        where s.tenant_id = %(tenant)s
        """,
        {"tenant": ctx.tenant_id, "agent": agent_id},
    )
    return AgentWork.model_validate(row)
