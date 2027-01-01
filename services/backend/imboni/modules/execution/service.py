"""Starting, watching, stopping and retrying AI work, for people."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.execution import lifecycle
from imboni.modules.information import requests
from imboni.modules.information.requests import InformationRequest
from imboni.modules.intelligence import metering
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.routing import Category, Complexity, judge_complexity
from imboni.modules.tasks import details
from imboni.modules.tasks import service as tasks
from imboni.modules.workforce import agents

RunStatus = Literal[
    "queued",
    "running",
    "waiting_approval",
    "waiting_colleague",
    "succeeded",
    "failed",
    "cancelled",
]
RunView = Literal["all", "live", "waiting", "finished", "failed"]
_VIEWS: dict[RunView, list[RunStatus] | None] = {
    "all": None,
    "live": ["queued", "running", "waiting_colleague"],
    "waiting": ["waiting_approval"],
    "finished": ["succeeded", "cancelled"],
    "failed": ["failed"],
}


class StartRun(BaseModel):
    instruction: Annotated[str, text(5000)] = ""
    category: Category = "general"
    complexity: Literal["auto"] | Complexity = "auto"


class Run(BaseModel):
    id: UUID
    task_id: UUID
    task_title: str
    agent_id: UUID
    agent_name: str
    parent_id: UUID | None
    initiative_id: UUID | None
    requested_by_name: str
    instruction: str
    category: Category
    complexity: Complexity
    status: RunStatus
    summary: str | None
    outcome: Literal["completed", "needs_person"] | None
    error_code: str | None
    error_message: str | None
    # Which try this is. More than one means it recovered from a failure.
    attempt: int
    # An estimate from list prices, with the work passed to colleagues.
    cost_micros: int
    # Answered by the stand-in for testing, not by a real AI model.
    simulated: bool
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    can_cancel: bool
    can_retry: bool


class PlanStep(BaseModel):
    what: str
    tool: str | None
    rule: Literal["allowed", "needs_approval", "not_allowed"] | None


class Plan(BaseModel):
    """Written by a model. A suggestion: nothing in it has happened or is allowed by it."""

    steps: list[PlanStep]
    missing: list[str]


class Source(BaseModel):
    ref: str
    document_id: UUID
    document: str
    # The version that was read. None: from before versions were kept.
    version: int | None = None
    place: str = ""


class RecordedAction(BaseModel):
    type: Literal[
        "document",
        "task",
        "message",
        "draft",
        "note",
        "approval",
        "run",
        "issue",
        "workflow",
        "integration",
        "record",
        "system",
        "report",
    ]
    id: str
    label: str
    did: Literal["read", "created", "answered"]


class RunResult(BaseModel):
    outcome: Literal["completed", "needs_person"]
    # Written by a model.
    summary: str
    answer: str
    open_questions: list[str]
    # Checked: this run was shown these passages.
    sources: list[Source]
    # From the platform's own records.
    evidence: list[RecordedAction]
    # What its profile says must be with everything it writes. Added by Imboni, not by a model.
    notice: str = ""


class RunEvent(BaseModel):
    id: int
    kind: str
    origin: Literal["system", "model", "person"]
    message: str
    details: dict[str, Any]
    created_at: datetime


class ToolCall(BaseModel):
    id: UUID
    tool: str
    risk: Literal["low", "medium", "high"]
    status: Literal["waiting_approval", "waiting_colleague", "succeeded", "failed", "refused"]
    arguments: dict[str, Any]
    output: dict[str, Any] | None
    # The reader may not see documents, so what was found is left out.
    output_hidden: bool
    approval_id: UUID | None
    child_execution_id: UUID | None
    document_request_id: UUID | None
    created_at: datetime
    finished_at: datetime | None


class ModelCall(BaseModel):
    id: UUID
    purpose: str
    provider: str
    model: str
    served_model: str | None
    status: Literal["started", "succeeded", "failed"]
    simulated: bool
    input_tokens: int | None
    output_tokens: int | None
    # None: the provider never told us. The reserved amount counts until then.
    cost_micros: int | None
    latency_ms: int | None
    error_code: str | None
    created_at: datetime


class Draft(BaseModel):
    id: UUID
    kind: Literal["report", "email"]
    title: str
    recipient: str
    body: str
    created_at: datetime


class RunDetail(Run):
    plan: Plan | None
    result: RunResult | None
    events: list[RunEvent]
    tool_calls: list[ToolCall]
    model_calls: list[ModelCall]
    drafts: list[Draft]
    document_requests: list[InformationRequest]
    colleagues: list[Run]


_SELECT = """
    select e.id, e.task_id, t.title as task_title, e.agent_id, a.display_name as agent_name,
      e.parent_id, t.initiative_id, coalesce(nullif(u.full_name, ''), u.email, 'Former member')
        as requested_by_name, e.requested_by,
      e.instruction, e.category, e.complexity, e.status, e.plan, e.result,
      e.result ->> 'summary' as summary, e.result ->> 'outcome' as outcome,
      e.error_code, e.error_message, e.attempt + 1 as attempt,
      e.cancel_requested_at is not null as cancel_requested,
      e.created_at, e.started_at, e.finished_at,
      c.cost_micros, c.simulated,
      e.finished_at is null and e.cancel_requested_at is null and (e.requested_by = %(user)s
        or (%(manage)s and (not %(scoped)s or t.department_id = %(my_department)s)))
        is true as can_cancel,
      e.status = 'failed' and e.parent_id is null and t.initiative_id is null
        and e.requested_by = %(user)s and %(start)s
        and not exists (select from app.workflow_steps s where s.tenant_id = e.tenant_id
          and s.task_id = e.task_id and s.kind in ('ai_agent', 'delegate'))
        and not e.error_code = any(%(final)s) and not exists (select from app.executions later
          where later.task_id = e.task_id and later.parent_id is null
            and later.created_at > e.created_at) as can_retry
    from app.executions e
      join app.tasks t on t.id = e.task_id
      join app.agents a on a.id = e.agent_id
      left join app.users u on u.id = e.requested_by
      cross join lateral (
        select coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint as cost_micros,
          coalesce(bool_or(r.simulated), false) as simulated
        from app.ai_requests r where r.tenant_id = e.tenant_id and r.execution_id in (
          with recursive down as (select e.id union all
            select x.id from app.executions x join down on x.parent_id = down.id)
          select id from down)) c
    where e.tenant_id = %(tenant)s and (%(read)s or e.requested_by = %(user)s)
"""


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.EXECUTIONS_READ),
        "start": ctx.can(Permission.EXECUTIONS_START),
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
        "final": list(lifecycle.FINAL_ERRORS),
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    view: RunView,
    task_id: UUID | None,
    agent_id: UUID | None,
) -> Page[Run]:
    """One's own runs, and everyone's for a role that may see them."""
    return await paginate(
        ctx.conn,
        Run,
        _SELECT
        + """
          and (%(statuses)s::text[] is null or e.status = any(%(statuses)s))
          and (%(task)s::uuid is null or e.task_id = %(task)s)
          and (%(agent)s::uuid is null or e.agent_id = %(agent)s)
          and (e.parent_id is null or %(agent)s::uuid is not null)
        """,
        {**_params(ctx), "statuses": _VIEWS[view], "task": task_id, "agent": agent_id},
        order="created_at desc, id",
        paging=paging,
    )


async def _row(ctx: WorkspaceContext, execution_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, _SELECT + " and e.id = %(id)s", {**_params(ctx), "id": execution_id}
    )
    if row is None:
        raise AppError(404, "run_not_found", "This work was not found.")
    return dict(row)


async def _is_hidden(ctx: WorkspaceContext, run: dict[str, Any], call: dict[str, Any]) -> bool:
    """What was found is only for people who could have found it themselves."""
    if call["tool"] == "integrations.read":
        return bool(run["requested_by"] != ctx.user_id)
    if call["tool"] in ("records.read", "records.save"):
        return not await _sees_records(ctx, call)
    if call["tool"] != "documents.search" or not call["output"]:
        return False
    if not ctx.can(Permission.DOCUMENTS_READ):
        return True
    used = {p["document_id"] for p in call["output"].get("passages", [])}
    # Row level security leaves out files that this person may not see.
    seen = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.documents where tenant_id = %s and id = any(%s::uuid[])",
        (ctx.tenant_id, list(used)),
    )
    return seen is None or seen["n"] != len(used)


async def _sees_records(ctx: WorkspaceContext, call: dict[str, Any]) -> bool:
    if not ctx.can(Permission.RECORDS_READ):
        return False
    asked = call["arguments"].get("register_id")
    used = {asked} if asked else {r["id"] for r in (call["output"] or {}).get("registers", [])}
    seen = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.registers where tenant_id = %s and id::text = any(%s)",
        (ctx.tenant_id, list(used)),
    )
    return seen is not None and seen["n"] == len(used)


async def get(ctx: WorkspaceContext, execution_id: UUID) -> RunDetail:
    row = await _row(ctx, execution_id)

    async def of(table: str, order: str) -> list[dict[str, Any]]:
        rows = await fetch_all(
            ctx.conn,
            f"select * from app.{table} where tenant_id = %s and execution_id = %s"  # noqa: S608
            f" order by {order}",
            (ctx.tenant_id, execution_id),
        )
        return [dict(r) for r in rows]

    calls = await of("tool_calls", "created_at, id")
    for call in calls:
        call["output"] = call["output"] and {
            k: v for k, v in call["output"].items() if k != "evidence"
        }
        call["output_hidden"] = await _is_hidden(ctx, row, call)
        if call["output_hidden"]:
            call["output"] = None
            if call["tool"] == "records.save":
                call["arguments"] = {}
    children = await fetch_all(
        ctx.conn,
        _SELECT + " and e.parent_id = %(id)s order by e.created_at",
        {**_params(ctx), "id": execution_id},
    )
    return RunDetail.model_validate(
        {
            **row,
            "events": await of("execution_events", "id"),
            "tool_calls": calls,
            "model_calls": await of("ai_requests", "created_at, id"),
            "drafts": await of("drafts", "created_at, id"),
            "document_requests": [
                r
                for r in (
                    await requests.search(
                        ctx, PageParams(page=1, page_size=50), execution_id=execution_id
                    )
                ).items
            ],
            "colleagues": children,
        }
    )


class Ask(BaseModel):
    message: Annotated[str, text(5000, 1)]


async def ask(ctx: WorkspaceContext, ai: AI, task_id: UUID, body: Ask) -> RunDetail:
    """A message in a task's conversation that its AI employee answers there."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    task = await tasks.get(ctx, task_id)
    if task.initiative_id:
        raise AppError(409, "ask_the_chief", "Write to the Chief of Staff about this instead.")
    if await _report_status(ctx, task_id) not in (None, "submitted"):
        raise AppError(409, "no_report_yet", "This report isn't there yet. Ask when it is.")
    if task.status in ("done", "cancelled") and task.can_set_status:
        await tasks.set_status(ctx, task_id, "open")
    comment_id = await details.comment(ctx, task_id, details.AddComment(body=body.message))
    return await start(ctx, ai, task_id, StartRun(instruction=body.message), comment_id)


async def talk(ctx: WorkspaceContext, ai: AI, agent_id: UUID, body: Ask) -> RunDetail:
    """A new conversation. It is a task like any other, so files, records and approvals work."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    await agents.get(ctx, agent_id)
    agent = await agents.get_active(ctx, agent_id)
    first = body.message.splitlines()[0]
    task = await tasks.create(
        ctx,
        tasks.SaveTask(
            title=f"Conversation: {first[:77]}{'…' if len(first) > 77 else ''}",
            assignee_agent_id=agent.id,
            department_id=agent.department_id,
        ),
    )
    return await ask(ctx, ai, task.id, body)


async def start(
    ctx: WorkspaceContext, ai: AI, task_id: UUID, body: StartRun, comment_id: UUID | None = None
) -> RunDetail:
    """Saves the request. The engine picks it up, checks everything again and does the work."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    task = await tasks.get(ctx, task_id)
    if not task.can_set_status:
        raise not_allowed("Only people who may change this task can start work on it.")
    if task.initiative_id and await _is_lead(ctx, task_id):
        raise AppError(409, "ask_the_chief", "Write to the Chief of Staff about this instead.")
    if task.workflow_run_id and await _is_step(ctx, task_id):
        raise AppError(409, "workflow_step", "Its workflow starts this. Try again on the run.")
    if comment_id is None and await _report_status(ctx, task_id):
        raise AppError(409, "daily_report", "Ask for this again on the page of the daily reports.")
    if task.assignee_agent_id is None:
        raise AppError(409, "no_ai_employee", "Assign the task to an AI employee first.")
    if task.status in ("done", "cancelled"):
        raise AppError(409, "task_closed", "This task is closed. Open it again first.")
    agent = await agents.get_active(ctx, task.assignee_agent_id)
    await _require_free(ctx, task_id)
    await metering.require_not_paused(ctx)
    await metering.require_provider(ctx, ai)
    await entitlements.require_ai_run(ctx)
    complexity = body.complexity
    if complexity == "auto":
        complexity = judge_complexity(body.category, f"{task.description}\n{body.instruction}")
    execution_id = await lifecycle.insert(
        ctx,
        task_id=task_id,
        agent_id=agent.id,
        department_id=agent.department_id,
        instruction=body.instruction,
        category=body.category,
        complexity=complexity,
        comment_id=comment_id,
    )
    await lifecycle.event(ctx, execution_id, "requested", "Asked to start", origin="person")
    await tasks.set_status(ctx, task_id, "in_progress")
    await _record(ctx, "run.started", execution_id, agent.display_name, task.title)
    return await get(ctx, execution_id)


async def cancel(ctx: WorkspaceContext, execution_id: UUID) -> RunDetail:
    ctx = await lock_workspace(ctx)
    row = await _row(ctx, execution_id)
    if row["finished_at"] or row["cancel_requested"]:
        return await get(ctx, execution_id)
    if not row["can_cancel"]:
        raise not_allowed()
    await lifecycle.request_cancel(ctx, execution_id)
    await _record(ctx, "run.stopped", execution_id, row["agent_name"], row["task_title"])
    return await get(ctx, execution_id)


async def retry(ctx: WorkspaceContext, ai: AI, execution_id: UUID) -> RunDetail:
    """Goes on from the last saved step, so nothing that was done is done twice."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    row = await _row(ctx, execution_id)
    if not row["can_retry"]:
        raise AppError(409, "cannot_retry", "This work can't be continued. Start it again.")
    await _require_free(ctx, row["task_id"])
    await metering.require_not_paused(ctx)
    await metering.require_provider(ctx, ai)
    await agents.get_active(ctx, row["agent_id"])
    await lifecycle.requeue(ctx, execution_id)
    task = await tasks.get(ctx, row["task_id"])
    if task.can_set_status:
        await tasks.set_status(ctx, task.id, "in_progress")
    await _record(ctx, "run.retried", execution_id, row["agent_name"], row["task_title"])
    return await get(ctx, execution_id)


async def _is_lead(ctx: WorkspaceContext, task_id: UUID) -> bool:
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.initiatives where tenant_id = %s and lead_task_id = %s",
        (ctx.tenant_id, task_id),
    )
    return row is not None


async def _is_step(ctx: WorkspaceContext, task_id: UUID) -> bool:
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.workflow_steps where tenant_id = %s and task_id = %s"
        " and kind in ('ai_agent', 'delegate')",
        (ctx.tenant_id, task_id),
    )
    return row is not None


async def _report_status(ctx: WorkspaceContext, task_id: UUID) -> str | None:
    """Of the daily report that this task is about. None: it is any other task."""
    row = await fetch_one(
        ctx.conn,
        "select status from app.daily_reports where tenant_id = %s and task_id = %s",
        (ctx.tenant_id, task_id),
    )
    return row["status"] if row else None


async def _require_free(ctx: WorkspaceContext, task_id: UUID) -> None:
    busy = await fetch_one(
        ctx.conn,
        "select 1 from app.executions where tenant_id = %s and task_id = %s"  # noqa: S608
        f" and parent_id is null and status in {lifecycle.LIVE}",
        (ctx.tenant_id, task_id),
    )
    if busy:
        raise AppError(409, "already_running", "Work on this task has already started.")


async def _record(
    ctx: WorkspaceContext, action: str, execution_id: UUID, agent: str, task: str
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="execution",
        target_id=execution_id,
        target_label=f"{agent}: {task}"[:200],
    )
