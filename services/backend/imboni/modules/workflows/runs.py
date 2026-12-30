"""Runs of workflows: starting them, following them, and pausing, stopping or repairing them.

These functions only change records. The engine moves runs on: see execution/flows.py."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.entitlements import service as entitlements
from imboni.modules.intelligence.policy import SPENT
from imboni.modules.workflows import service
from imboni.modules.workflows.graph import Graph, StartNode

RunStatus = Literal["running", "paused", "succeeded", "failed", "cancelled"]
StepStatus = Literal["pending", "waiting", "sending", "succeeded", "failed", "skipped", "cancelled"]
RunView = Literal["all", "live", "waiting", "paused", "succeeded", "failed", "cancelled"]
Origin = Literal["person", "schedule", "event", "agent"]
MAX_DEPTH = 3


class StartWorkflow(BaseModel):
    input: Annotated[dict[str, Annotated[str, text(5000)]], Field(max_length=10)] = {}


class WorkflowRun(BaseModel):
    id: UUID
    workflow_id: UUID
    workflow_name: str
    version: int
    status: RunStatus
    started_by: Origin
    requested_by_name: str
    started_by_agent_name: str | None
    message: str
    steps_done: int
    steps_total: int
    steps_failed: int
    # What it waits for right now, such as a person's decision.
    waiting_on: list[str]
    needs_person: bool
    cost_micros: int
    budget_micros: int
    duration_seconds: int
    deadline: datetime
    created_at: datetime
    finished_at: datetime | None
    can_control: bool
    can_retry: bool


class WorkflowStep(BaseModel):
    id: UUID
    node_id: str
    kind: str
    name: str
    status: StepStatus
    port: str | None
    attempt: int
    wake_at: datetime | None
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    error: str | None
    task_id: UUID | None
    execution_id: UUID | None
    approval_id: UUID | None
    cost_micros: int
    # An answer of a stand-in for tests, not of a real service.
    simulated: bool
    started_at: datetime | None
    finished_at: datetime | None


class LogLine(BaseModel):
    id: int
    step_id: UUID | None
    origin: Literal["system", "person"]
    level: Literal["info", "warning", "error"]
    message: str
    created_at: datetime


class WorkflowRunDetail(WorkflowRun):
    graph: Graph
    input: dict[str, Any]
    steps: list[WorkflowStep]
    log: list[LogLine]


class DayCount(BaseModel):
    day: date
    succeeded: int
    failed: int


class FailingStep(BaseModel):
    workflow_id: UUID
    workflow_name: str
    step_name: str
    failures: int
    last_error: str


class Overview(BaseModel):
    """Counted from real runs in the last days shown, except what is going on right now."""

    as_of: datetime
    days: int
    running: int
    waiting_for_person: int
    paused: int
    started: int
    succeeded: int
    failed: int
    cancelled: int
    average_seconds: int | None
    cost_micros: int
    active_workflows: int
    max_workflows: int
    runs_today: int
    max_runs_per_day: int
    by_day: list[DayCount]
    failing_steps: list[FailingStep]


_COST = f"""(select {SPENT} from app.ai_requests q join app.tasks t on t.id = q.task_id
    where q.tenant_id = r.tenant_id and t.workflow_run_id = r.id)"""  # noqa: S608 - constants
_SELECT = f"""
    select r.id, r.workflow_id, r.status, r.started_by, r.message, r.budget_micros, r.deadline,
      r.created_at, r.finished_at, r.input, w.name as workflow_name, v.number as version, v.graph,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as requested_by_name,
      a.display_name as started_by_agent_name, s.steps_done, s.steps_total, s.steps_failed,
      s.waiting_on, s.needs_person, {_COST} as cost_micros,
      extract(epoch from coalesce(r.finished_at, now()) - r.created_at)::int as duration_seconds,
      c.mine as can_control,
      c.mine and r.status in ('running', 'failed') and s.steps_failed > 0 as can_retry
    from app.workflow_runs r join app.workflows w on w.id = r.workflow_id
      join app.workflow_versions v on v.id = r.version_id
      left join app.users u on u.id = r.requested_by
      left join app.agents a on a.id = r.started_by_agent_id
      cross join lateral (select
          count(*) filter (where x.status in ('succeeded', 'skipped')) as steps_done,
          count(*) as steps_total, count(*) filter (where x.status = 'failed') as steps_failed,
          coalesce(array_agg(x.name order by x.started_at)
            filter (where x.status in ('waiting', 'sending')), '{{}}') as waiting_on,
          count(*) filter (where x.status = 'waiting' and x.approval_id is not null) > 0
            as needs_person
        from app.workflow_steps x where x.tenant_id = r.tenant_id and x.run_id = r.id) s
      cross join lateral (select r.requested_by = %(user)s or %(manage)s and (not %(scoped)s
        or w.department_id is not distinct from %(my_department)s and w.department_id is not null)
        as mine) c
    where r.tenant_id = %(tenant)s and (%(read)s or r.requested_by = %(user)s)
"""  # noqa: S608 - constants


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.WORKFLOWS_READ) or ctx.can(Permission.WORKFLOWS_MANAGE),
        "manage": ctx.can(Permission.WORKFLOWS_MANAGE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, view: RunView, workflow_id: UUID | None
) -> Page[WorkflowRun]:
    return await paginate(
        ctx.conn,
        WorkflowRun,
        f"select * from ({_SELECT}) x where (%(workflow)s::uuid is null"  # noqa: S608 - constants
        " or workflow_id = %(workflow)s) and case %(view)s when 'all' then true"
        " when 'live' then status in ('running', 'paused')"
        " when 'waiting' then needs_person and status = 'running' else status = %(view)s end",
        {**_params(ctx), "view": view, "workflow": workflow_id},
        order="created_at desc, id",
        paging=paging,
    )


async def _row(ctx: WorkspaceContext, run_id: UUID) -> dict[str, Any]:
    row = await fetch_one(ctx.conn, _SELECT + " and r.id = %(id)s", {**_params(ctx), "id": run_id})
    if row is None:
        raise AppError(404, "run_not_found", "Workflow run not found.")
    return dict(row)


async def get(ctx: WorkspaceContext, run_id: UUID) -> WorkflowRunDetail:
    row = await _row(ctx, run_id)
    steps = await fetch_all(
        ctx.conn,
        "select s.*, coalesce((s.output ->> 'simulated')::boolean, false) or exists (select"  # noqa: S608
        "   from app.ai_requests q where q.tenant_id = s.tenant_id and q.task_id = s.task_id"
        "   and q.simulated) as simulated, (select"
        f"   {SPENT} from app.ai_requests q where q.tenant_id = s.tenant_id"
        "   and q.task_id = s.task_id) as cost_micros"
        " from app.workflow_steps s where s.tenant_id = %s and s.run_id = %s"
        " order by s.started_at nulls last, s.node_id",
        (ctx.tenant_id, run_id),
    )
    log = await fetch_all(
        ctx.conn,
        "select * from (select id, step_id, origin, level, message, created_at"
        " from app.workflow_logs where tenant_id = %s and run_id = %s order by id desc limit 500)"
        " x order by id",
        (ctx.tenant_id, run_id),
    )
    return WorkflowRunDetail.model_validate({**row, "steps": steps, "log": log})


async def overview(ctx: WorkspaceContext, days: int) -> Overview:
    params = {**_params(ctx), "days": days}
    recent = "created_at > now() - make_interval(days => %(days)s)"
    row = await fetch_one(
        ctx.conn,
        f"""
        select now() as as_of, %(days)s::int as days,
          count(*) filter (where status = 'running') as running,
          count(*) filter (where status = 'running' and needs_person) as waiting_for_person,
          count(*) filter (where status = 'paused') as paused,
          count(*) filter (where {recent}) as started,
          count(*) filter (where {recent} and status = 'succeeded') as succeeded,
          count(*) filter (where {recent} and status = 'failed') as failed,
          count(*) filter (where {recent} and status = 'cancelled') as cancelled,
          avg(duration_seconds) filter (where {recent} and status = 'succeeded')::int
            as average_seconds,
          coalesce(sum(cost_micros) filter (where {recent}), 0)::bigint as cost_micros
        from ({_SELECT} and (r.finished_at is null or r.{recent})) x
        """,  # noqa: S608 - constants
        params,
    )
    by_day = await fetch_all(
        ctx.conn,
        f"""
        select d.day::date as day, count(x.id) filter (where x.status = 'succeeded') as succeeded,
          count(x.id) filter (where x.status = 'failed') as failed
        from app.company_settings s cross join lateral generate_series(
            (now() at time zone s.timezone)::date - %(days)s::int + 1,
            (now() at time zone s.timezone)::date, interval '1 day') d(day)
          left join ({_SELECT} and r.finished_at > now() - make_interval(days => %(days)s + 1)) x
            on (x.finished_at at time zone s.timezone)::date = d.day::date
        where s.tenant_id = %(tenant)s group by d.day order by d.day
        """,  # noqa: S608 - constants
        params,
    )
    failing = await fetch_all(
        ctx.conn,
        f"""
        select x.workflow_id, x.workflow_name, s.name as step_name, count(*) as failures,
          coalesce((array_agg(s.error order by s.finished_at desc))[1], '') as last_error
        from ({_SELECT} and r.{recent}) x
          join app.workflow_steps s on s.run_id = x.id and s.status = 'failed'
        group by x.workflow_id, x.workflow_name, s.name order by failures desc, step_name limit 5
        """,  # noqa: S608 - constants
        params,
    )
    plan = await entitlements.workflow_plan(ctx)
    return Overview.model_validate(
        {
            **(row or {}),
            "active_workflows": plan.active_workflows,
            "max_workflows": plan.max_workflows,
            "runs_today": plan.workflow_runs_today,
            "max_runs_per_day": plan.max_workflow_runs_per_day,
            "by_day": by_day,
            "failing_steps": failing,
        }
    )


# Starting -----------------------------------------------------------------------------------


async def start(
    ctx: WorkspaceContext,
    workflow_id: UUID,
    body: StartWorkflow,
    *,
    source_run_id: UUID | None = None,
) -> UUID:
    """For a person, or for an AI employee that works for them (ctx.agent)."""
    ctx = await lock_workspace(ctx, Permission.WORKFLOWS_RUN)
    workflow = await service.row_of(ctx, workflow_id)
    if workflow["status"] != "active":
        raise AppError(409, "not_active", "Activate this workflow first.")
    if workflow["trigger"] != "start":
        raise AppError(
            409, "starts_by_itself", "This workflow is started by its schedule or its event."
        )
    version = await fetch_one(
        ctx.conn,
        "select graph from app.workflow_versions where id = %s and tenant_id = %s",
        (workflow["active_version_id"], ctx.tenant_id),
    )
    assert version is not None  # noqa: S101 - a foreign key keeps it
    trigger = Graph.model_validate(version["graph"]).trigger()
    fields = trigger.fields if isinstance(trigger, StartNode) else []
    if missing := [f.label for f in fields if f.required and not body.input.get(f.key)]:
        raise AppError(422, "input_missing", f"Fill in: {', '.join(missing)}.")
    run_id = await insert(
        ctx,
        workflow,
        {f.key: body.input.get(f.key, "") for f in fields},
        origin="agent" if ctx.agent else "person",
        source_run_id=source_run_id,
    )
    await service.record(ctx, "workflow.started", workflow_id, workflow["name"])
    return run_id


async def _next_depth(ctx: WorkspaceContext, workflow_id: UUID, source: UUID | None) -> int:
    """Workflows can lead to each other through their tasks. This keeps that from going on."""
    rows = await fetch_all(
        ctx.conn,
        "with recursive up as (select id, workflow_id, source_run_id from app.workflow_runs"
        "   where id = %(run)s and tenant_id = %(tenant)s"
        " union select r.id, r.workflow_id, r.source_run_id from app.workflow_runs r"
        "   join up on r.id = up.source_run_id where r.tenant_id = %(tenant)s)"
        " select workflow_id from up",
        {"run": source, "tenant": ctx.tenant_id},
    )
    if workflow_id in [row["workflow_id"] for row in rows]:
        raise AppError(409, "workflow_loop", "A workflow can't start itself.")
    if len(rows) > MAX_DEPTH:
        raise AppError(409, "workflow_loop", "Too many workflows started each other.")
    return len(rows)


async def insert(
    ctx: WorkspaceContext,
    workflow: dict[str, Any],
    given: dict[str, Any],
    *,
    origin: Origin,
    source_run_id: UUID | None = None,
) -> UUID:
    """Call with the company locked. Every step gets its record now, so each is done once."""
    depth = await _next_depth(ctx, workflow["id"], source_run_id)
    await entitlements.require_workflow_run(ctx)
    row = await fetch_one(
        ctx.conn,
        "insert into app.workflow_runs (tenant_id, workflow_id, version_id, started_by,"
        " requested_by, started_by_agent_id, source_run_id, depth, input, budget_micros, deadline)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s))"
        " returning id",
        (
            ctx.tenant_id,
            workflow["id"],
            workflow["active_version_id"],
            origin,
            ctx.user_id,
            ctx.agent.id if ctx.agent and origin == "agent" else None,
            source_run_id,
            depth,
            Jsonb(given),
            workflow["budget_micros"],
            workflow["run_hours"],
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    run_id: UUID = row["id"]
    await ctx.conn.execute(
        "insert into app.workflow_steps (tenant_id, run_id, node_id, kind, name)"
        " select v.tenant_id, %s, n ->> 'id', n ->> 'type', n ->> 'name'"
        " from app.workflow_versions v, jsonb_array_elements(v.graph -> 'nodes') n"
        " where v.id = %s and v.tenant_id = %s",
        (run_id, workflow["active_version_id"], ctx.tenant_id),
    )
    words = {
        "person": "Started by a person",
        "schedule": "Started by its schedule",
        "event": "Started by an event",
        "agent": f"Started by {ctx.agent.name if ctx.agent else 'an AI employee'} (AI)",
    }
    await log(ctx, run_id, words[origin], origin="person" if origin == "person" else "system")
    return run_id


async def log(
    scope: Scope,
    run_id: UUID,
    message: str,
    *,
    step_id: UUID | None = None,
    level: Literal["info", "warning", "error"] = "info",
    origin: Literal["system", "person"] = "system",
) -> None:
    await scope.conn.execute(
        "insert into app.workflow_logs (tenant_id, run_id, step_id, origin, level, message)"
        " values (%s, %s, %s, %s, %s, %s)",
        (scope.tenant_id, run_id, step_id, origin, level, message[:2000]),
    )


# Controlling ----------------------------------------------------------------------------------


async def _control(ctx: WorkspaceContext, run_id: UUID) -> tuple[WorkspaceContext, dict[str, Any]]:
    ctx = await lock_workspace(ctx)
    row = await _row(ctx, run_id)
    if not row["can_control"]:
        raise not_allowed()
    return ctx, row


async def _change(
    ctx: WorkspaceContext, row: dict[str, Any], action: str, message: str, assignments: str
) -> WorkflowRunDetail:
    await ctx.conn.execute(
        f"update app.workflow_runs set {assignments}, check_at = now()"  # noqa: S608 - constants
        " where id = %s and tenant_id = %s",
        (row["id"], ctx.tenant_id),
    )
    await log(ctx, row["id"], message, origin="person")
    await service.record(ctx, action, row["workflow_id"], row["workflow_name"])
    return await get(ctx, row["id"])


async def pause(ctx: WorkspaceContext, run_id: UUID) -> WorkflowRunDetail:
    ctx, row = await _control(ctx, run_id)
    if row["status"] != "running":
        raise AppError(409, "not_running", "Only a running workflow can be paused.")
    return await _change(
        ctx,
        row,
        "workflow.paused",
        "Paused. Work under way is finished, but nothing new starts",
        "status = 'paused'",
    )


async def resume(ctx: WorkspaceContext, run_id: UUID) -> WorkflowRunDetail:
    ctx, row = await _control(ctx, run_id)
    if row["status"] != "paused":
        raise AppError(409, "not_paused", "This run isn't paused.")
    return await _change(ctx, row, "workflow.resumed", "Goes on", "status = 'running'")


async def cancel(ctx: WorkspaceContext, run_id: UUID) -> WorkflowRunDetail:
    ctx, row = await _control(ctx, run_id)
    if row["finished_at"]:
        return await get(ctx, run_id)
    return await _change(
        ctx,
        row,
        "workflow.stopped",
        "Stopped by a person",
        "status = 'cancelled', finished_at = now(), message = 'Stopped by a person.'",
    )


async def retry(ctx: WorkspaceContext, run_id: UUID) -> WorkflowRunDetail:
    """Only what failed goes again. Everything that is done stays done."""
    ctx, row = await _control(ctx, run_id)
    if not row["can_retry"]:
        raise AppError(409, "cannot_retry", "There is no failed step to try again.")
    await ctx.conn.execute(
        "update app.workflow_steps set status = 'pending', error = null, finished_at = null,"
        " wake_at = null, attempt = 0 where run_id = %s and tenant_id = %s and status = 'failed'",
        (run_id, ctx.tenant_id),
    )
    return await _change(
        ctx,
        row,
        "workflow.retried",
        "Failed steps are tried again",
        "status = 'running', finished_at = null, message = '',"
        " deadline = greatest(deadline, now() + (select make_interval(hours => w.run_hours)"
        " from app.workflows w where w.id = workflow_runs.workflow_id))",
    )
