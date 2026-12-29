"""What people do with the Chief of Staff: ask, answer, start a plan, decide, review and stop.

Nothing here runs AI. It saves the decision and wakes the engine, whose coordinator goes on."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.coordination import issues, messages, plans, reports, settings, state
from imboni.modules.coordination.issues import Issue
from imboni.modules.coordination.messages import CollaborationMessage, MessageStatus, Priority
from imboni.modules.coordination.playbooks import PLAYBOOKS
from imboni.modules.coordination.reports import ExecutiveReport
from imboni.modules.coordination.settings import Budget, Chief, ChiefSettings
from imboni.modules.coordination.state import InitiativeStatus, ItemStatus, Record
from imboni.modules.intelligence import metering
from imboni.modules.intelligence.connections import AI
from imboni.modules.tasks import service as tasks
from imboni.modules.workforce import agents
from imboni.modules.workforce.catalogue import Autonomy

InitiativeView = Literal["all", "active", "waiting", "finished"]
_VIEWS: dict[InitiativeView, list[InitiativeStatus] | None] = {
    "all": None,
    "active": ["planning", "active", "reporting"],
    # For a person to do something about.
    "waiting": ["plan_review", "needs_answer", "report_review", "answered"],
    "finished": ["done", "stopped"],
}


class StartInitiative(BaseModel):
    instruction: Annotated[str, text(5000, 2)]
    due_on: date | None = None
    document_ids: Annotated[list[UUID], Field(max_length=20)] = []
    playbook: str | None = None
    # None: the company's usual limit.
    budget_micros: Budget | None = None


class WriteToChief(BaseModel):
    body: Annotated[str, text(5000, 1)]


class ConfirmPlan(BaseModel):
    # The version the person looked at. A newer one needs a new look.
    version: int


class SetLimits(BaseModel):
    budget_micros: Budget
    due_on: date | None


class ReviewReport(BaseModel):
    decision: Literal["accepted", "changes_requested"]
    note: Annotated[str, text(5000)] = ""


class ResolveIssue(BaseModel):
    # continue: the owner goes on with the note. skip: go on without this work.
    # note: only record the decision.
    action: Literal["continue", "skip", "note"]
    note: Annotated[str, text(5000)] = ""


class InitiativeSummary(BaseModel):
    id: UUID
    title: str
    status: InitiativeStatus
    playbook: str | None
    chief_name: str
    requested_by_name: str
    due_on: date | None
    is_overdue: bool
    items_total: int
    items_finished: int
    items_blocked: int
    items_late: int
    open_issues: int
    budget_micros: int
    # An estimate from list prices.
    cost_micros: int
    simulated: bool
    is_mine: bool
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class ProposedItem(BaseModel):
    key: str
    title: str
    agent_id: UUID
    agent_name: str
    department_name: str | None
    # What it may do with this. A plan can't change it.
    autonomy: Autonomy
    instruction: str
    context: str
    deliverable: str
    due_on: date | None
    priority: Priority
    depends_on: list[str]
    documents: list[str]


class ProposedPlan(BaseModel):
    """Written by a model. Nothing in it has happened."""

    version: int
    summary: str
    items: list[ProposedItem]


class WorkItem(BaseModel):
    id: UUID
    key: str
    title: str
    task_id: UUID
    agent_id: UUID | None
    owner_name: str | None
    department_name: str | None
    status: ItemStatus
    # What its newest run is doing.
    run_id: UUID | None
    run_status: str | None
    due_on: date | None
    is_late: bool
    priority: Priority
    depends_on: list[str]
    documents: list[str]
    summary: str | None
    answer: str | None
    cost_micros: int
    started_at: datetime | None
    finished_at: datetime | None


class ChiefWork(BaseModel):
    """What the Chief is doing right now."""

    run_id: UUID
    status: str
    reason: Literal["message", "report"]


class Initiative(InitiativeSummary):
    chief_agent_id: UUID
    lead_task_id: UUID
    stop_reason: str | None
    documents: list[str]
    chief_work: ChiefWork | None
    plan: ProposedPlan | None
    items: list[WorkItem]
    # With the person: what they wrote and what the Chief answered.
    conversation: list[CollaborationMessage]
    # Between AI employees.
    messages: list[CollaborationMessage]
    issues: list[Issue]
    reports: list[ExecutiveReport]
    can_act: bool
    can_stop: bool


class ChiefOverview(BaseModel):
    chief: Chief | None
    # Why asking isn't possible now, or None.
    problem: str | None
    settings: ChiefSettings
    active: int
    waiting_for_you: int
    open_issues: int
    late_items: int
    reports_to_review: int
    as_of: datetime


_SELECT = """
    select i.*, a.display_name as chief_name, t.title as lead_title,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as requested_by_name,
      i.requested_by = %(user)s as is_mine,
      coalesce(i.finished_at is null and i.due_on < (now() at time zone s.timezone)::date, false)
        as is_overdue,
      w.items_total, w.items_finished, w.items_blocked, w.items_late,
      (select count(*) from app.initiative_issues x where x.tenant_id = i.tenant_id
        and x.initiative_id = i.id and x.status = 'open') as open_issues,
      c.cost_micros, c.simulated,
      i.requested_by = %(user)s and %(start)s and i.finished_at is null as can_act,
      i.finished_at is null and (i.requested_by = %(user)s
        or (%(manage)s and %(read)s and not %(scoped)s)) as can_stop
    from app.initiatives i
      join app.company_settings s on s.tenant_id = i.tenant_id
      join app.agents a on a.id = i.chief_agent_id
      left join app.tasks t on t.id = i.lead_task_id
      left join app.users u on u.id = i.requested_by
      cross join lateral (
        select count(*) as items_total,
          count(*) filter (where x.finished_at is not null) as items_finished,
          count(*) filter (where x.status = 'blocked') as items_blocked,
          count(*) filter (where x.finished_at is null
            and k.due_on < (now() at time zone s.timezone)::date) as items_late
        from app.work_items x join app.tasks k on k.id = x.task_id
        where x.tenant_id = i.tenant_id and x.initiative_id = i.id) w
      cross join lateral (
        select coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint as cost_micros,
          coalesce(bool_or(r.simulated), false) as simulated
        from app.ai_requests r join app.tasks k on k.id = r.task_id
        where r.tenant_id = i.tenant_id and k.initiative_id = i.id) c
    where i.tenant_id = %(tenant)s and (%(read)s or i.requested_by = %(user)s)
"""


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.EXECUTIONS_READ),
        "start": ctx.can(Permission.EXECUTIONS_START),
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "scoped": ctx.department_scoped,
    }


# Looking ---------------------------------------------------------------------------------


async def overview(ctx: WorkspaceContext, ai: AI) -> ChiefOverview:
    chief = await settings.chief(ctx)
    row = await fetch_one(
        ctx.conn,
        "select count(*) filter (where status = any(%(active)s)) as active,"  # noqa: S608
        " count(*) filter (where status = any(%(waiting)s) and is_mine) as waiting_for_you,"
        " count(*) filter (where status = 'report_review' and is_mine) as reports_to_review,"
        " coalesce(sum(open_issues), 0)::integer as open_issues,"
        " coalesce(sum(items_late), 0)::integer as late_items, now() as as_of"
        f" from ({_SELECT}) x where finished_at is null",
        {**_params(ctx), "active": _VIEWS["active"], "waiting": _VIEWS["waiting"]},
    )
    assert row is not None  # noqa: S101 - a count returns a row
    problem = None
    try:
        await _require_chief(ctx)
        await metering.require_not_paused(ctx)
        await metering.require_provider(ctx, ai)
    except AppError as exc:
        problem = exc.message
    return ChiefOverview(chief=chief, problem=problem, settings=await settings.get(ctx), **row)


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, view: InitiativeView
) -> Page[InitiativeSummary]:
    return await paginate(
        ctx.conn,
        InitiativeSummary,
        _SELECT + " and (%(statuses)s::text[] is null or i.status = any(%(statuses)s))",
        {**_params(ctx), "statuses": _VIEWS[view]},
        order="created_at desc, id",
        paging=paging,
    )


async def _row(ctx: WorkspaceContext, initiative_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, _SELECT + " and i.id = %(id)s", {**_params(ctx), "id": initiative_id}
    )
    if row is None:
        raise AppError(404, "initiative_not_found", "This wasn't found.")
    return dict(row)


async def _proposed(ctx: WorkspaceContext, row: dict[str, Any]) -> ProposedPlan | None:
    if not row["proposed_plan"]:
        return None
    documents = await state.shared_documents(ctx, row["lead_task_id"], lead=True)
    items = []
    for item in plans.items_of(row):
        owner = await agents.get(ctx, item.agent_id)
        items.append(
            ProposedItem(
                **item.model_dump(exclude={"document_ids"}),
                agent_name=owner.display_name,
                department_name=owner.department_name,
                autonomy=owner.limits.autonomy,
                documents=[documents.get(d, "Deleted document") for d in item.document_ids],
            )
        )
    return ProposedPlan(
        version=row["plan_version"], summary=row["proposed_plan"]["summary"], items=items
    )


async def _items(ctx: WorkspaceContext, initiative_id: UUID) -> list[WorkItem]:
    more = {
        row["id"]: row
        for row in await fetch_all(
            ctx.conn,
            """
            select w.id, t.priority, d.name as department_name, e.status as run_status,
              array(select f.name from app.work_item_documents l
                join app.documents f on f.id = l.document_id
                where l.work_item_id = w.id order by f.name) as documents,
              (select coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint
                from app.ai_requests r where r.tenant_id = w.tenant_id and r.task_id = w.task_id)
                as cost_micros
            from app.work_items w join app.tasks t on t.id = w.task_id
              left join app.departments d on d.id = t.department_id
              left join app.executions e on e.id = w.execution_id
            where w.tenant_id = %s and w.initiative_id = %s
            """,
            (ctx.tenant_id, initiative_id),
        )
    }
    return [
        WorkItem.model_validate(
            {**item.__dict__, "run_id": item.execution_id, **more[item.id], "id": item.id}
        )
        for item in await state.items(ctx, initiative_id)
    ]


async def get(ctx: WorkspaceContext, initiative_id: UUID) -> Initiative:
    row = await _row(ctx, initiative_id)
    said = await messages.of_initiative(ctx, initiative_id)
    documents = await state.shared_documents(ctx, row["lead_task_id"], lead=True)
    run = await fetch_one(
        ctx.conn,
        "select id as run_id, status from app.executions where id = %s and tenant_id = %s"
        " and finished_at is null",
        (row["lead_execution_id"], ctx.tenant_id),
    )
    return Initiative.model_validate(
        {
            **row,
            "documents": list(documents.values()),
            "chief_work": run and {**run, "reason": row["lead_reason"]},
            "plan": await _proposed(ctx, row),
            "items": await _items(ctx, initiative_id),
            "conversation": [m for m in said if m.kind in ("instruction", "reply")],
            "messages": [m for m in said if m.kind not in ("instruction", "reply")],
            "issues": await issues.of_initiative(ctx, initiative_id),
            "reports": await reports.of_initiative(ctx, initiative_id),
        }
    )


# Acting ----------------------------------------------------------------------------------


async def _require_chief(ctx: WorkspaceContext) -> Chief:
    chief = await settings.chief(ctx)
    if chief is None:
        raise AppError(409, "no_chief", "Your company has no AI Chief of Staff yet.")
    if chief.status != "active":
        raise AppError(409, "no_chief", f"{chief.name} is not active yet.")
    return chief


async def _mine(ctx: WorkspaceContext, initiative_id: UUID) -> Record:
    """The Chief works with the rights of the person who asked, so only they can direct it."""
    row = await _row(ctx, initiative_id)
    if row["finished_at"]:
        raise AppError(409, "initiative_closed", "This has ended. Ask the Chief again.")
    if not row["can_act"]:
        raise not_allowed("Only the person who asked for this can direct it.")
    return Record.model_validate(row)


async def _record(
    ctx: WorkspaceContext,
    action: str,
    initiative_id: UUID,
    title: str,
    details: dict[str, Any] | None = None,
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="initiative",
        target_id=initiative_id,
        target_label=title,
        details=details,
    )


async def start(ctx: WorkspaceContext, ai: AI, body: StartInitiative) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    ctx.require(Permission.TASKS_CREATE)
    chief = await _require_chief(ctx)
    await metering.require_not_paused(ctx)
    await metering.require_provider(ctx, ai)
    limits = await settings.get(ctx)
    budget = body.budget_micros or limits.budget_micros
    if budget > limits.budget_micros:
        ctx.require(Permission.AI_MANAGE)
    if body.playbook is not None and body.playbook not in PLAYBOOKS:
        raise AppError(422, "invalid_reference", "That way of working doesn't exist.")
    documents = list(dict.fromkeys(body.document_ids))
    if documents:
        ctx.require(Permission.DOCUMENTS_READ)
        found = await fetch_one(
            ctx.conn,
            "select count(*) as n from app.documents where tenant_id = %s and id = any(%s)",
            (ctx.tenant_id, documents),
        )
        if found is None or found["n"] != len(documents):
            raise AppError(422, "invalid_reference", "A document isn't in this company.")
    first_line = body.instruction.splitlines()[0]
    title = first_line if len(first_line) <= 120 else first_line[:117].rstrip() + "…"
    row = await fetch_one(
        ctx.conn,
        "insert into app.initiatives (tenant_id, title, requested_by, chief_agent_id, playbook,"
        " due_on, budget_micros, lead_due) values (%s, %s, %s, %s, %s, %s, %s, 'message')"
        " returning id",
        (
            ctx.tenant_id,
            title,
            ctx.user_id,
            chief.id,
            body.playbook,
            body.due_on,
            budget,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    initiative_id: UUID = row["id"]
    task = await tasks.create(
        ctx,
        tasks.SaveTask(title=title, due_on=body.due_on, assignee_agent_id=chief.id),
        initiative_id=initiative_id,
    )
    await state.change(ctx, initiative_id, lead_task_id=task.id)
    for document_id in documents:
        await ctx.conn.execute(
            "insert into app.initiative_documents (tenant_id, initiative_id, document_id)"
            " values (%s, %s, %s)",
            (ctx.tenant_id, initiative_id, document_id),
        )
    await _say(ctx, initiative_id, task.id, chief.id, body.instruction)
    await _record(ctx, "initiative.started", initiative_id, title)
    await state.settle(ctx, initiative_id)
    return await get(ctx, initiative_id)


async def _say(
    ctx: WorkspaceContext, initiative_id: UUID, task_id: UUID, chief_id: UUID, body: str
) -> None:
    await messages.send(
        ctx,
        "instruction",
        body,
        initiative_id=initiative_id,
        task_id=task_id,
        sender=None,
        recipient=chief_id,
    )


async def _lead_again(ctx: WorkspaceContext, record: Record, body: str) -> None:
    """A person wrote something, so the Chief looks at it next."""
    await _say(ctx, record.id, record.lead_task_id, record.chief_agent_id, body)
    await state.change(ctx, record.id, lead_due="message", question_open=False)
    await issues.close(ctx, record.id, body, kinds=("question", "blocked"), by_person=True)


async def write(ctx: WorkspaceContext, initiative_id: UUID, body: WriteToChief) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    record = await _mine(ctx, initiative_id)
    if record.proposed_plan:
        # It was not accepted as it is. The Chief can propose a new one.
        await state.change(ctx, record.id, proposed_plan=None)
    await _lead_again(ctx, record, body.body)
    await state.settle(ctx, initiative_id)
    return await get(ctx, initiative_id)


async def confirm_plan(ctx: WorkspaceContext, initiative_id: UUID, body: ConfirmPlan) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    ctx.require(Permission.TASKS_CREATE)
    record = await _mine(ctx, initiative_id)
    if not record.proposed_plan or record.plan_version != body.version:
        raise AppError(409, "plan_changed", "The plan changed. Look at it again first.")
    count = await plans.start(ctx, record, by_person=True)
    await _record(
        ctx,
        "initiative.plan_started",
        initiative_id,
        record.title,
        {"version": body.version, "work_items": count},
    )
    await state.settle(ctx, initiative_id)
    return await get(ctx, initiative_id)


async def set_limits(ctx: WorkspaceContext, initiative_id: UUID, body: SetLimits) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    record = await _mine(ctx, initiative_id)
    if body.budget_micros > max(record.budget_micros, (await settings.get(ctx)).budget_micros):
        ctx.require(Permission.AI_MANAGE)
    await state.change(ctx, initiative_id, budget_micros=body.budget_micros, due_on=body.due_on)
    changes = {
        name: {"from": str(old), "to": str(new)}
        for name, old, new in (
            ("budget_micros", record.budget_micros, body.budget_micros),
            ("due_on", record.due_on, body.due_on),
        )
        if old != new
    }
    if changes:
        await _record(ctx, "initiative.limits_changed", initiative_id, record.title, changes)
    return await get(ctx, initiative_id)


async def stop(ctx: WorkspaceContext, initiative_id: UUID) -> Initiative:
    """Closes it now. The engine then stops the runs that are still going."""
    ctx = await lock_workspace(ctx)
    row = await _row(ctx, initiative_id)
    if row["finished_at"]:
        return await get(ctx, initiative_id)
    if not row["can_stop"]:
        raise not_allowed()
    await end(ctx, initiative_id, "stopped", "A person stopped it.")
    await _record(ctx, "initiative.stopped", initiative_id, row["title"])
    return await get(ctx, initiative_id)


async def end(
    ctx: WorkspaceContext, initiative_id: UUID, status: Literal["done", "stopped"], reason: str
) -> None:
    await state.change(
        ctx,
        initiative_id,
        status=status,
        stop_reason=reason if status == "stopped" else None,
        finished_at=datetime.now().astimezone(),
        proposed_plan=None,
        lead_due=None,
        question_open=False,
    )
    await issues.close(ctx, initiative_id, reason)
    waiting: tuple[MessageStatus, ...] = ("sent", "received")
    await ctx.conn.execute(
        "update app.collaboration_messages set status = 'withdrawn', status_at = now()"
        " where tenant_id = %s and initiative_id = %s and status = any(%s)"
        " and kind not in ('reply', 'result')",
        (ctx.tenant_id, initiative_id, list(waiting)),
    )
    await state.settle(ctx, initiative_id)


async def review(
    ctx: WorkspaceContext, initiative_id: UUID, report_id: UUID, body: ReviewReport
) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    record = await _mine(ctx, initiative_id)
    if body.decision == "changes_requested" and not body.note:
        raise AppError(422, "note_required", "Say what should change.")
    updated = await ctx.conn.execute(
        "update app.executive_reports set review = %s, review_note = %s, reviewed_by = %s,"
        " reviewed_at = now() where id = %s and initiative_id = %s and tenant_id = %s"
        " and review = 'waiting'",
        (body.decision, body.note, ctx.user_id, report_id, initiative_id, ctx.tenant_id),
    )
    if not updated.rowcount:
        raise AppError(409, "report_changed", "There is a newer report, or it was reviewed.")
    if body.decision == "changes_requested":
        await _lead_again(ctx, record, body.note)
        await state.settle(ctx, initiative_id)
    else:
        work = await state.items(ctx, initiative_id)
        if record.proposed_plan or any(not i.finished for i in work):
            raise AppError(409, "work_open", "More work was planned since this report.")
        await end(ctx, initiative_id, "done", "The report was accepted.")
    await _record(
        ctx,
        "initiative.report_accepted"
        if body.decision == "accepted"
        else "initiative.changes_requested",
        initiative_id,
        record.title,
        {"note": body.note} if body.note else None,
    )
    return await get(ctx, initiative_id)


async def close_answered(ctx: WorkspaceContext, initiative_id: UUID) -> Initiative:
    """For a question the Chief answered without passing on work."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    record = await _mine(ctx, initiative_id)
    if record.status != "answered":
        raise AppError(409, "not_answered", "There is still something open here.")
    await end(ctx, initiative_id, "done", "Closed.")
    await _record(ctx, "initiative.closed", initiative_id, record.title)
    return await get(ctx, initiative_id)


async def resolve_issue(ctx: WorkspaceContext, issue_id: UUID, body: ResolveIssue) -> Initiative:
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    issue = await issues.get(ctx, issue_id)
    if issue is None:
        raise AppError(404, "issue_not_found", "Issue not found.")
    if issue.status == "resolved":
        raise AppError(409, "already_resolved", "This was already resolved.")
    record = await _mine(ctx, issue.initiative_id)
    if issue.needs_step != (body.action != "note"):
        raise AppError(
            409,
            "wrong_step",
            "This work stands still: go on or skip it."
            if issue.needs_step
            else "This only needs your decision.",
        )
    if body.action == "note" and not body.note:
        raise AppError(422, "note_required", "Write down what you decided.")
    if body.action != "note":
        assert issue.work_item_id is not None  # noqa: S101 - needs_step says so
        item = next(i for i in await state.items(ctx, record.id) if i.id == issue.work_item_id)
        await (_go_on if body.action == "continue" else skip)(ctx, record, item, body.note)
        words = "Go on." if body.action == "continue" else "Go on without it."
        note = f"{words} {body.note}".strip()
        await issues.close(ctx, record.id, note, item_id=item.id, by_person=True)
    elif issue.work_item_id is None and issue.kind in ("question", "blocked"):
        # The Chief itself was stuck, so the answer goes to the Chief.
        await _lead_again(ctx, record, body.note)
    else:
        await issues.close(ctx, record.id, body.note, issue_id=issue_id, by_person=True)
    await _record(
        ctx,
        "initiative.issue_resolved",
        record.id,
        record.title,
        {"issue": issue.title, "action": body.action} | ({"note": body.note} if body.note else {}),
    )
    await state.settle(ctx, record.id)
    return await get(ctx, record.id)


async def _go_on(ctx: WorkspaceContext, record: Record, item: state.Item, note: str) -> None:
    if item.agent_id is None:
        raise AppError(409, "no_ai_employee", "Assign the task to someone first, then go on.")
    await agents.get_active(ctx, item.agent_id)
    if note:
        await messages.send(
            ctx,
            "guidance",
            note,
            initiative_id=record.id,
            parent_task_id=record.lead_task_id,
            task_id=item.task_id,
            sender=None,
            recipient=item.agent_id,
        )
    await set_item(ctx, item.id, status="waiting", execution_id=None, started_at=None)
    await tasks.record_status(ctx, item.task_id, "open")


async def skip(ctx: WorkspaceContext, record: Record, item: state.Item, note: str) -> None:
    await set_item(ctx, item.id, status="skipped", finished_at=datetime.now().astimezone())
    await messages.mark(
        ctx,
        "withdrawn",
        task_id=item.task_id,
        kinds=("assignment", "guidance", "handover"),
        was=("sent", "received"),
    )
    if item.task_status != "cancelled":
        await tasks.record_status(ctx, item.task_id, "cancelled")


async def set_item(ctx: WorkspaceContext, item_id: UUID, **values: Any) -> None:
    """The names come from this codebase, never from a request."""
    columns = ", ".join(f"{name} = %({name})s" for name in values)
    await ctx.conn.execute(
        f"update app.work_items set {columns} where id = %(id)s and tenant_id = %(tenant)s",  # noqa: S608
        {**values, "id": item_id, "tenant": ctx.tenant_id},
    )
