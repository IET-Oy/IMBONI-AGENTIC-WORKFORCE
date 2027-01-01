"""Tasks of people and AI employees: what they are, who may change them, and when they may move on.

A task can't start or finish while it waits for another one, can't finish while one of its
subtasks is open, and goes to someone for approval first if it needs that."""

from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.governance import service as governance
from imboni.modules.notifications.service import notify
from imboni.modules.workforce import agents, departments

TaskStatus = Literal["open", "in_progress", "blocked", "in_review", "done", "cancelled"]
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
    project_id: UUID | None = None
    parent_task_id: UUID | None = None
    # The tasks that have to end before this one can start.
    depends_on: Annotated[list[UUID], Field(max_length=20)] = []
    # Someone has to agree before it counts as done.
    requires_approval: bool = False

    @model_validator(mode="after")
    def _one_assignee(self) -> Self:
        if self.assignee_member_id and self.assignee_agent_id:
            raise ValueError("Assign the task to a person or an AI employee, not both")
        return self


class SetTaskStatus(BaseModel):
    status: TaskStatus


class SetProgress(BaseModel):
    progress: Annotated[int, Field(ge=0, le=100)]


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
    # Set when it is a step of a workflow.
    workflow_run_id: UUID | None
    project_name: str | None
    parent_title: str | None
    # Set by hand, or counted from the subtasks if there are any.
    progress: int
    subtasks: int
    open_subtasks: int
    # How many tasks it still waits for.
    waiting_for: int
    is_overdue: bool
    escalated_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_set_status: bool


# Overdue is judged by the date where the company is, not where the server is.
_SELECT = """
    select t.id, t.title, t.description, t.priority, t.due_on, t.department_id,
      t.assignee_member_id, t.assignee_agent_id, t.project_id, t.parent_task_id,
      t.requires_approval, t.status, t.created_by, t.initiative_id, t.workflow_run_id,
      t.escalated_at, t.completed_at, t.created_at, t.updated_at,
      p.name as project_name, up.title as parent_title, sub.subtasks, sub.open_subtasks,
      case when sub.subtasks > 0 then 100 * (sub.subtasks - sub.open_subtasks) / sub.subtasks
        else t.progress end as progress,
      array(select x.depends_on_id from app.task_dependencies x where x.tenant_id = t.tenant_id
        and x.task_id = t.id order by x.depends_on_id) as depends_on,
      (select count(*) from app.task_dependencies x join app.tasks b on b.id = x.depends_on_id
        where x.tenant_id = t.tenant_id and x.task_id = t.id
          and b.status not in ('done', 'cancelled')) as waiting_for,
      d.name as department_name,
      coalesce(aa.display_name, nullif(au.full_name, ''), au.email) as assignee_name,
      coalesce(nullif(cu.full_name, ''), cu.email, 'Former member') as created_by_name,
      ca.display_name as created_by_agent_name,
      coalesce(t.due_on < (now() at time zone s.timezone)::date
        and t.status in ('open', 'in_progress', 'blocked'), false) as is_overdue
    from app.tasks t
      join app.company_settings s on s.tenant_id = t.tenant_id
      left join app.departments d on d.id = t.department_id
      left join app.projects p on p.id = t.project_id
      left join app.tasks up on up.id = t.parent_task_id
      cross join lateral (select count(*) as subtasks,
          count(*) filter (where c.status not in ('done', 'cancelled')) as open_subtasks
        from app.tasks c where c.tenant_id = t.tenant_id and c.parent_task_id = t.id) sub
      left join app.memberships am on am.id = t.assignee_member_id
      left join app.users au on au.id = am.user_id
      left join app.agents aa on aa.id = t.assignee_agent_id
      left join app.users cu on cu.id = t.created_by
      left join app.agents ca on ca.id = t.created_by_agent_id
    where t.tenant_id = %(tenant)s
      -- An initiative is private to the person who asked and to roles that see all AI work.
      -- So is a daily report, and what was asked about it.
      and (coalesce(t.initiative_id, t.daily_report_id) is null or %(all_work)s
        or t.created_by = %(user)s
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
    project_id: UUID | None,
) -> Page[Task]:
    inner = (
        _SELECT
        + """
          and t.daily_report_id is null
          and (%(query)s::text is null
               or strpos(lower(t.title || ' ' || t.description), lower(%(query)s)) > 0)
          and (%(status)s::text is null or t.status = %(status)s)
          and (%(department)s::uuid is null or t.department_id = %(department)s)
          and (%(agent)s::uuid is null or t.assignee_agent_id = %(agent)s)
          and (%(project)s::uuid is null or t.project_id = %(project)s)
        """
    )
    filtered = (
        _RIGHTS.format(inner=inner)
        + """
        where %(view)s = 'all'
          or (%(view)s = 'overdue' and x.is_overdue)
          or (x.status in ('open', 'in_progress', 'blocked', 'in_review') and (%(view)s = 'active'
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
            "project": project_id,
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


async def _check_links(ctx: WorkspaceContext, body: SaveTask, before: Task | None) -> None:
    """Call with the company locked, so two changes at once can't make a loop."""
    if before is None or body.project_id != before.project_id:
        await _require_project(ctx, body.project_id)
    linked = [*body.depends_on, *([body.parent_task_id] if body.parent_task_id else [])]
    if not linked:
        return
    task_id = before and before.id
    if task_id in linked:
        raise AppError(422, "task_loop", "A task can't be linked to itself.")
    rows = await fetch_all(
        ctx.conn,
        "select id, status from app.tasks where tenant_id = %s and id = any(%s)"
        # The Chief of Staff plans the order of its own work.
        " and initiative_id is null and daily_report_id is null",
        (ctx.tenant_id, linked),
    )
    if len(rows) != len(set(linked)):
        raise AppError(422, "invalid_reference", "Choose tasks of this company that you can see.")
    parent = next((r for r in rows if r["id"] == body.parent_task_id), None)
    new_parent = before is None or before.parent_task_id != body.parent_task_id
    if parent and new_parent and parent["status"] in ("done", "cancelled", "in_review"):
        raise AppError(409, "parent_closed", "The main task is closed. Open it again first.")
    # A task waits for what it depends on and for its subtasks. Follow both from here: reaching
    # this task or its main task again would be a loop.
    loop = await fetch_one(
        ctx.conn,
        """
        with recursive needs as (
          select x.id from (select unnest(%(depends)s::uuid[]) as id
            union select id from app.tasks where tenant_id = %(tenant)s
              and parent_task_id = %(task)s::uuid) x
          union
          select x.next from needs n cross join lateral (
            select d.depends_on_id as next from app.task_dependencies d
              where d.tenant_id = %(tenant)s and d.task_id = n.id
            union all
            select c.id from app.tasks c where c.tenant_id = %(tenant)s
              and c.parent_task_id = n.id and c.id is distinct from %(task)s::uuid) x)
        select 1 from needs where id in (%(task)s::uuid, %(parent)s::uuid) limit 1
        """,
        {
            "tenant": ctx.tenant_id,
            "task": task_id,
            "parent": body.parent_task_id,
            "depends": body.depends_on,
        },
    )
    if loop:
        raise AppError(422, "task_loop", "These tasks would wait for each other for ever.")


async def _require_project(ctx: WorkspaceContext, project_id: UUID | None) -> None:
    if project_id is None:
        return
    found = await fetch_one(
        ctx.conn,
        "select 1 from app.projects where id = %s and tenant_id = %s and status = 'active'",
        (project_id, ctx.tenant_id),
    )
    if found is None:
        raise AppError(422, "invalid_reference", "Choose an active project of this company.")


async def _save_dependencies(ctx: WorkspaceContext, task_id: UUID, depends_on: list[UUID]) -> None:
    await ctx.conn.execute(
        "delete from app.task_dependencies where tenant_id = %s and task_id = %s",
        (ctx.tenant_id, task_id),
    )
    await ctx.conn.execute(
        "insert into app.task_dependencies (tenant_id, task_id, depends_on_id)"
        " select %s, %s, x from unnest(%s::uuid[]) x on conflict do nothing",
        (ctx.tenant_id, task_id, depends_on),
    )


async def _tell_assignee(ctx: WorkspaceContext, task_id: UUID, member_id: UUID, title: str) -> None:
    row = await fetch_one(
        ctx.conn,
        "select user_id from app.memberships where id = %s and tenant_id = %s",
        (member_id, ctx.tenant_id),
    )
    if row and (row["user_id"] != ctx.user_id or ctx.agent):
        await notify(ctx, row["user_id"], "task_assigned", f"For you: {title}", task_id=task_id)


async def create(
    ctx: WorkspaceContext,
    body: SaveTask,
    *,
    initiative_id: UUID | None = None,
    # The run it is a step of, and the run that led to it in any way.
    workflow_run_id: UUID | None = None,
    source_run_id: UUID | None = None,
    schedule_run_id: UUID | None = None,
) -> Task:
    if body.depends_on or body.parent_task_id:
        ctx = await lock_workspace(ctx, Permission.TASKS_CREATE)
    await departments.require_open(ctx, body.department_id)
    await _check_assignee(ctx, body.assignee_member_id, body.assignee_agent_id)
    await _check_links(ctx, body, None)
    row = await fetch_one(
        ctx.conn,
        "insert into app.tasks (tenant_id, title, description, priority, due_on, department_id,"
        " assignee_member_id, assignee_agent_id, created_by, created_by_agent_id,"
        " initiative_id, project_id, parent_task_id, requires_approval, workflow_run_id,"
        " source_run_id, schedule_run_id)"
        " values (%(tenant)s, %(title)s,"
        " %(description)s, %(priority)s, %(due_on)s, %(department_id)s, %(assignee_member_id)s,"
        " %(assignee_agent_id)s, %(user)s, %(agent)s, %(initiative)s, %(project_id)s,"
        " %(parent_task_id)s, %(requires_approval)s, %(run)s, %(source)s, %(schedule)s)"
        " returning id",
        {
            **body.model_dump(),
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "agent": ctx.agent and ctx.agent.id,
            "initiative": initiative_id,
            "run": workflow_run_id,
            "source": source_run_id or workflow_run_id,
            "schedule": schedule_run_id,
        },
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    if body.depends_on:
        await _save_dependencies(ctx, row["id"], body.depends_on)
    await audit.record(
        ctx, "task.created", target_type="task", target_id=row["id"], target_label=body.title
    )
    if body.assignee_member_id and initiative_id is None:
        await _tell_assignee(ctx, row["id"], body.assignee_member_id, body.title)
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, task_id: UUID, body: SaveTask) -> Task:
    # The company first and then the task: the same order as everywhere else.
    ctx = await lock_workspace(ctx, Permission.TASKS_READ)
    before = await _lock(ctx, task_id)
    if not before.can_edit:
        raise not_allowed()
    if before.initiative_id and (
        body.project_id or body.parent_task_id or body.depends_on or body.requires_approval
    ):
        raise AppError(
            409, "initiative_task", "The Chief of Staff plans this. Change the plan instead."
        )
    if body.department_id != before.department_id:
        await departments.require_open(ctx, body.department_id)
    if (body.assignee_member_id, body.assignee_agent_id) != (
        before.assignee_member_id,
        before.assignee_agent_id,
    ):
        await _check_assignee(ctx, body.assignee_member_id, body.assignee_agent_id)
    await _check_links(ctx, body, before)
    await ctx.conn.execute(
        "update app.tasks set title = %(title)s, description = %(description)s,"
        " priority = %(priority)s, department_id = %(department_id)s,"
        " assignee_member_id = %(assignee_member_id)s, assignee_agent_id = %(assignee_agent_id)s,"
        " project_id = %(project_id)s, parent_task_id = %(parent_task_id)s,"
        " requires_approval = %(requires_approval)s, due_on = %(due_on)s,"
        # A new date starts the reminders again.
        " overdue_at = case when due_on is not distinct from %(due_on)s then overdue_at end,"
        " escalated_at = case when due_on is not distinct from %(due_on)s then escalated_at end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {**body.model_dump(), "id": task_id, "tenant": ctx.tenant_id},
    )
    changed_order = set(body.depends_on) != set(before.depends_on)
    if changed_order:
        await _save_dependencies(ctx, task_id, body.depends_on)
    after = await get(ctx, task_id)
    changes = audit.changes(
        before,
        after,
        (
            "title",
            "description",
            "priority",
            "due_on",
            "department_name",
            "assignee_name",
            "project_name",
            "parent_title",
            "requires_approval",
        ),
    )
    if changed_order:
        changes["waits_for"] = [link.title for link in await waits_for(ctx, task_id)]
    if changes:
        await audit.record(
            ctx,
            "task.updated",
            target_type="task",
            target_id=task_id,
            target_label=after.title,
            details=changes,
        )
    if body.assignee_member_id and body.assignee_member_id != before.assignee_member_id:
        await _tell_assignee(ctx, task_id, body.assignee_member_id, after.title)
    return after


class TaskLink(BaseModel):
    id: UUID
    title: str
    status: TaskStatus
    assignee_name: str | None


async def linked(ctx: WorkspaceContext, condition: str, task_id: UUID) -> list[TaskLink]:
    rows = await fetch_all(
        ctx.conn,
        "select t.id, t.title, t.status,"  # noqa: S608 - the condition is one of our constants
        " coalesce(a.display_name, nullif(u.full_name, ''), u.email) as assignee_name"
        " from app.tasks t left join app.agents a on a.id = t.assignee_agent_id"
        " left join app.memberships m on m.id = t.assignee_member_id"
        " left join app.users u on u.id = m.user_id"
        f" where t.tenant_id = %(tenant)s and t.initiative_id is null and {condition}"
        " order by t.created_at, t.id limit 100",
        {"tenant": ctx.tenant_id, "task": task_id},
    )
    return [TaskLink.model_validate(row) for row in rows]


async def waits_for(ctx: WorkspaceContext, task_id: UUID) -> list[TaskLink]:
    return await linked(
        ctx,
        "t.id in (select depends_on_id from app.task_dependencies"
        " where tenant_id = %(tenant)s and task_id = %(task)s)",
        task_id,
    )


async def set_status(ctx: WorkspaceContext, task_id: UUID, status: TaskStatus) -> Task:
    ctx = await lock_workspace(ctx, Permission.TASKS_READ)
    before = await _lock(ctx, task_id)
    if not before.can_set_status:
        raise not_allowed()
    if status == before.status:
        return before
    if status == "in_review":
        raise AppError(422, "not_a_choice", "Mark the task as done to ask for approval.")
    if status in ("in_progress", "done") and before.waiting_for:
        raise AppError(409, "task_waiting", "This task waits for another task to end first.")
    if status == "done" and before.open_subtasks:
        raise AppError(409, "subtasks_open", "Finish or cancel the subtasks first.")
    if before.status == "in_review":
        if status == "done":
            raise AppError(409, "in_review", "Someone still has to approve this task.")
        await governance.withdraw_for_task(ctx, task_id)
        # The database moved it back to in progress together with that.
        before = await get(ctx, task_id)
    if status == "done" and before.requires_approval:
        approval_id = await governance.ask_for_task(
            ctx,
            task_id,
            title=f"Is this done? {before.title}",
            details=before.description,
            department_id=before.department_id,
            # The AI employee did the work, so the person it worked for can judge it.
            requester_may_decide=before.assignee_agent_id is not None,
        )
        status = "in_review"
        leading = await leaders(ctx, before.department_id)
        people = await governance.people_to_ask(ctx, approval_id, leading)
        for user_id in people:
            await notify(
                ctx, user_id, "task_review", f"Is this done? {before.title}", task_id=task_id
            )
    return await _write_status(ctx, before, status)


async def leaders(ctx: WorkspaceContext, department_id: UUID | None) -> set[UUID]:
    """The department's manager, or the owners if there is none."""
    rows = await fetch_all(
        ctx.conn, "select user_id from app.task_leaders(%s, %s)", (ctx.tenant_id, department_id)
    )
    return {row["user_id"] for row in rows}


async def set_progress(ctx: WorkspaceContext, task_id: UUID, progress: int) -> Task:
    before = await _lock(ctx, task_id)
    if not before.can_set_status:
        raise not_allowed()
    if before.subtasks:
        raise AppError(409, "progress_counted", "Progress is counted from the subtasks.")
    if before.status not in ("open", "in_progress", "blocked"):
        raise AppError(409, "task_closed", "Progress can only change while the task is open.")
    await ctx.conn.execute(
        "update app.tasks set progress = %s where id = %s and tenant_id = %s",
        (progress, task_id, ctx.tenant_id),
    )
    if progress != before.progress:
        await audit.record(
            ctx,
            "task.updated",
            target_type="task",
            target_id=task_id,
            target_label=before.title,
            details={"progress": {"from": before.progress, "to": progress}},
        )
    return await get(ctx, task_id)


async def record_status(ctx: WorkspaceContext, task_id: UUID, status: TaskStatus) -> None:
    """For the engine: what happened to work of an initiative or a workflow, from its records."""
    await _write_status(ctx, await _lock(ctx, task_id), status)


async def _write_status(ctx: WorkspaceContext, before: Task, status: TaskStatus) -> Task:
    if status == before.status:
        return before
    task_id = before.id
    await ctx.conn.execute(
        "update app.tasks set status = %(status)s,"
        " completed_at = case when %(status)s = 'done' then now() end,"
        " progress = case when %(status)s = 'done' then 100 else progress end"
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
            and t.daily_report_id is null
        where s.tenant_id = %(tenant)s
        """,
        {"tenant": ctx.tenant_id, "agent": agent_id},
    )
    return AgentWork.model_validate(row)
