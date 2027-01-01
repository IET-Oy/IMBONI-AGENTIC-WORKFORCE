"""Approvals: people asking people, and AI employees asking before they act.

Between people, a decision is only recorded. For an AI employee it is bound to one exact
action, works once and expires. The person it works for may decide; the AI employee never can.
Who has to say yes comes from the company's rules, and is checked again when the answer is used.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints, model_validator

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title, text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.governance import policies
from imboni.modules.governance.policies import Decider, authority
from imboni.modules.notifications.service import notify
from imboni.modules.workforce import departments
from imboni.modules.workforce.catalogue import ACTION_TYPES, RISKS, ActionType, Risk, sensitive

ApprovalStatus = Literal[
    "pending", "approved", "rejected", "changes_requested", "withdrawn", "expired"
]
# waiting: for anyone's answer. history: no longer waiting.
ApprovalView = Literal["waiting", "history"]
Currency = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{3}$")]
Amount = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


class RequestApproval(BaseModel):
    title: Title
    details: LongText = ""
    department_id: UUID | None = None
    action_type: ActionType = "other"
    # Financial or operational impact.
    impact: Annotated[str, text(2000)] = ""
    amount: Amount | None = None
    currency: Currency | None = None
    # The request it improves on, after someone asked for changes.
    revises_id: UUID | None = None

    @model_validator(mode="after")
    def _both_or_none(self) -> Self:
        if (self.amount is None) != (self.currency is None):
            raise ValueError("Give both an amount and a currency")
        return self


class DecideApproval(BaseModel):
    decision: Literal["approved", "rejected", "changes_requested"]
    note: Annotated[str, text(1000)] = ""

    @model_validator(mode="after")
    def _say_what(self) -> Self:
        if self.decision == "changes_requested" and not self.note:
            raise ValueError("Say what has to change")
        return self


class CarriedOut(BaseModel):
    note: Annotated[str, text(1000, 2)]


class ApprovalEvidence(BaseModel):
    """A record that Imboni saw the work read or make."""

    type: str
    id: str
    label: str
    did: str


class ApprovalVote(BaseModel):
    name: str
    decision: Literal["approved", "rejected", "changes_requested"]
    note: str
    created_at: datetime


class ApprovalStep(BaseModel):
    actor_label: str
    action: str
    created_at: datetime


class Approval(RequestApproval):
    id: UUID
    status: ApprovalStatus
    risk: Risk
    # From an AI employee: its own words, not checked.
    reason: str
    evidence_count: int
    department_name: str | None
    requested_by_name: str
    decided_by_name: str | None
    decision_note: str
    decided_at: datetime | None
    created_at: datetime
    can_decide: bool
    # Workflows only go on with yes or no.
    can_request_changes: bool
    approvals_given: int
    approvals_needed: int
    # For an AI employee's action only: exactly what will be carried out.
    agent_id: UUID | None
    agent_name: str | None
    execution_id: UUID | None
    tool: str | None
    arguments: dict[str, Any] | None
    # Set when it is about a finished task or a step of a workflow.
    task_id: UUID | None
    workflow_run_id: UUID | None
    expires_at: datetime | None
    used_at: datetime | None
    can_withdraw: bool
    # A person carries it out, because Imboni can't. Then they record it here.
    needs_person: bool
    carried_out_at: datetime | None
    carried_out_by_name: str | None
    carried_out_note: str


class ApprovalDetail(Approval):
    evidence: list[ApprovalEvidence]
    votes: list[ApprovalVote]
    history: list[ApprovalStep]
    decider: Decider
    # Checked just now, for what a person still has to carry out. None: it still counts.
    problem: str | None
    can_carry_out: bool
    revised_by_id: UUID | None
    # Their own request, after someone asked for changes.
    can_revise: bool


_POLICY = """left join app.approval_policies p on p.tenant_id = a.tenant_id
        and p.action_type = a.action_type"""
_VALID_YES = f"""(select count(*) from app.approval_decisions v
        where v.approval_id = a.id and v.decision = 'approved'
          and {authority("v.user_id", "a.department_id", "p")})"""  # noqa: S608 - constants
# Row level security leaves out the lists that the reader may not see. Nobody can approve a
# change that they can't read.
_SEEN = """(a.tool is distinct from 'records.save' or exists (select from app.registers l
        where l.id::text = a.arguments ->> 'register_id'))"""
VISIBLE = f"""
    select a.id, a.title, a.details, a.department_id, a.status, a.decision_note, a.decided_at,
      a.created_at, d.name as department_name, a.agent_id, g.display_name as agent_name,
      a.execution_id, a.tool, case when {_SEEN} then a.arguments end as arguments,
      a.expires_at, a.used_at,
      a.task_id, a.workflow_run_id, a.action_type, a.risk, a.reason, a.impact, a.amount, a.currency,
      a.revises_id, a.needs_person, a.carried_out_at, a.carried_out_note, a.requested_by,
      jsonb_array_length(a.evidence) as evidence_count,
      coalesce(p.approvals_needed, 1) as approvals_needed, coalesce(p.decider, 'anyone') as decider,
      {_VALID_YES} as approvals_given,
      coalesce(nullif(r.full_name, ''), r.email, 'Former member') as requested_by_name,
      case when a.decided_by is not null
        then coalesce(nullif(b.full_name, ''), b.email, 'Former member') end as decided_by_name,
      case when a.carried_out_by is not null
        then coalesce(nullif(c.full_name, ''), c.email, 'Former member') end as carried_out_by_name,
      a.status = 'pending' and (a.requested_by <> %(user)s or a.agent_id is not null
          or a.requester_may_decide)
        and coalesce(a.expires_at > now(), true) and %(decide)s and {_SEEN}
        and (not %(scoped)s
          or (a.department_id is not null and a.department_id = %(my_department)s)) is true
        and case coalesce(p.decider, 'anyone') when 'owner' then %(owner)s
          when 'company' then not %(scoped)s else true end
        and not exists (select from app.approval_decisions v
          where v.approval_id = a.id and v.user_id = %(user)s) as can_decide,
      a.workflow_run_id is null as can_request_changes,
      a.status = 'pending' and a.requested_by = %(user)s as can_withdraw
    from app.approvals a {_POLICY}
      left join app.departments d on d.id = a.department_id
      left join app.users r on r.id = a.requested_by
      left join app.agents g on g.id = a.agent_id
      left join app.users b on b.id = a.decided_by
      left join app.users c on c.id = a.carried_out_by
    where a.tenant_id = %(tenant)s
"""  # noqa: S608 - constants


def params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "decide": ctx.can(Permission.APPROVALS_DECIDE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
        "owner": ctx.is_owner,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    status: ApprovalStatus | None = None,
    view: ApprovalView | None = None,
    for_me: bool = False,
    action_type: ActionType | None = None,
    risk: Risk | None = None,
    agent_id: UUID | None = None,
    query: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page[Approval]:
    return await paginate(
        ctx.conn,
        Approval,
        f"""select * from ({VISIBLE}) x where (%(status)s::text is null or status = %(status)s)
          and (%(view)s::text is null or (status = 'pending') = (%(view)s = 'waiting'))
          and (not %(for_me)s or can_decide)
          and (%(type)s::text is null or action_type = %(type)s)
          and (%(risk)s::text is null or risk = %(risk)s)
          and (%(agent)s::uuid is null or agent_id = %(agent)s)
          and (%(query)s::text is null or strpos(lower(concat_ws(' ', title, details, agent_name,
            requested_by_name, decided_by_name)), lower(%(query)s)) > 0)
          and (%(since)s::timestamptz is null or created_at >= %(since)s)
          and (%(until)s::timestamptz is null or created_at < %(until)s)""",  # noqa: S608
        {
            **params(ctx),
            "status": status,
            "view": view,
            "for_me": for_me,
            "type": action_type,
            "risk": risk,
            "agent": agent_id,
            "query": query,
            "since": since,
            "until": until,
        },
        order="created_at desc, id",
        paging=paging,
    )


async def _row(ctx: WorkspaceContext, approval_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, VISIBLE + " and a.id = %(id)s", {**params(ctx), "id": approval_id}
    )
    if row is None:
        raise AppError(404, "approval_not_found", "Approval request not found.")
    return dict(row)


async def _evidence(ctx: WorkspaceContext, approval_id: UUID) -> list[ApprovalEvidence]:
    """What the reader may not open keeps its place in the list, without its name."""
    rows = await fetch_all(
        ctx.conn,
        "select e.*, d.id is not null as visible from app.approvals a,"
        " jsonb_to_recordset(a.evidence) as e(type text, id text, label text, did text)"
        " left join app.documents d on e.type = 'document' and d.id::text = e.id"
        " where a.id = %s and a.tenant_id = %s",
        (approval_id, ctx.tenant_id),
    )
    needs = {
        "document": Permission.DOCUMENTS_READ,
        "task": Permission.TASKS_READ,
        "message": Permission.MESSAGES_READ,
        "run": Permission.EXECUTIONS_READ,
        "draft": Permission.EXECUTIONS_READ,
        "note": Permission.EXECUTIONS_READ,
        "workflow": Permission.WORKFLOWS_READ,
        "record": Permission.RECORDS_READ,
    }
    found = []
    for row in rows:
        need = needs.get(row["type"])
        hidden = (need and not ctx.can(need)) or (row["type"] == "document" and not row["visible"])
        found.append(
            ApprovalEvidence(
                type=row["type"],
                id="" if hidden else row["id"],
                label=f"A {row['type']} you can't see" if hidden else row["label"],
                did=row["did"],
            )
        )
    return found


async def get(ctx: WorkspaceContext, approval_id: UUID) -> ApprovalDetail:
    row = await _row(ctx, approval_id)
    votes = await fetch_all(
        ctx.conn,
        "select coalesce(nullif(u.full_name, ''), u.email, 'Former member') as name, v.decision,"
        " v.note, v.created_at from app.approval_decisions v left join app.users u"
        " on u.id = v.user_id where v.approval_id = %s and v.tenant_id = %s order by v.created_at",
        (approval_id, ctx.tenant_id),
    )
    history = await fetch_all(
        ctx.conn,
        "select actor_label, action, created_at from app.audit_log where tenant_id = %s"
        " and target_type = 'approval' and target_id = %s order by id limit 100",
        (ctx.tenant_id, str(approval_id)),
    )
    later = await fetch_one(
        ctx.conn,
        "select id from app.approvals where tenant_id = %s and revises_id = %s"
        " order by created_at desc limit 1",
        (ctx.tenant_id, approval_id),
    )
    open_work = row["needs_person"] and row["status"] == "approved" and not row["carried_out_at"]
    problem = _too_few(row) if open_work else None
    return ApprovalDetail.model_validate(
        {
            **row,
            "evidence": await _evidence(ctx, approval_id),
            "votes": votes,
            "history": history,
            "revised_by_id": later and later["id"],
            "can_revise": row["status"] == "changes_requested"
            and row["requested_by"] == ctx.user_id
            and row["agent_id"] is None
            and row["task_id"] is None
            and later is None
            and ctx.can(Permission.APPROVALS_REQUEST),
            "problem": problem,
            "can_carry_out": open_work and problem is None and _may_carry_out(ctx, row),
        }
    )


def _may_carry_out(ctx: WorkspaceContext, row: dict[str, Any]) -> bool:
    return row["requested_by"] == ctx.user_id or ctx.can_in(
        Permission.APPROVALS_DECIDE, row["department_id"]
    )


def _too_few(row: dict[str, Any]) -> str | None:
    """Whether the people who said yes still have the right to, under today's rules."""
    if row["approvals_given"] >= row["approvals_needed"]:
        return None
    if row["approvals_needed"] > 1:
        return "Your company's rules ask for two people who may approve this. Ask again."
    return "The person who approved this may no longer approve it."


async def _check_revision(ctx: WorkspaceContext, body: RequestApproval) -> None:
    if body.revises_id is None:
        return
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.approvals where id = %s and tenant_id = %s and requested_by = %s"
        " and status = 'changes_requested' and agent_id is null and task_id is null",
        (body.revises_id, ctx.tenant_id, ctx.user_id),
    )
    if row is None:
        raise AppError(
            422, "invalid_reference", "Only your own request that needs changes can be revised."
        )


async def request(ctx: WorkspaceContext, body: RequestApproval) -> ApprovalDetail:
    await departments.require_open(ctx, body.department_id)
    await _check_revision(ctx, body)
    approval_id = await _ask(
        ctx,
        title=body.title,
        details=body.details,
        department_id=body.department_id,
        requester_may_decide=False,
        about=About(
            action_type=body.action_type,
            impact=body.impact,
            amount=body.amount,
            currency=body.currency,
            needs_person=sensitive(body.action_type),
        ),
        revises_id=body.revises_id,
    )
    for user_id in await people_to_ask(ctx, approval_id, set()):
        await notify(ctx, user_id, "approval_needed", body.title, approval_id=approval_id)
    return await get(ctx, approval_id)


async def _pending(ctx: WorkspaceContext, approval_id: UUID) -> ApprovalDetail:
    approval = await get(ctx, approval_id)
    if approval.status != "pending":
        said = "answered: changes needed" if approval.status == "changes_requested" else None
        raise AppError(
            409, "already_decided", f"This request is already {said or approval.status}."
        )
    return approval


_SAID = {"approved": "Approved", "rejected": "Rejected", "changes_requested": "Changes needed"}


async def decide(ctx: WorkspaceContext, approval_id: UUID, body: DecideApproval) -> ApprovalDetail:
    # Locking reloads the decider's authority, so a role removed a moment ago counts.
    ctx = await lock_workspace(ctx, Permission.APPROVALS_DECIDE)
    approval = await _pending(ctx, approval_id)
    ctx.require_in(Permission.APPROVALS_DECIDE, approval.department_id)
    if not approval.can_decide and approval.can_withdraw and approval.agent_id is None:
        raise not_allowed("Someone else has to decide on your own request.")
    if any(v for v in await _voters(ctx, approval_id) if v == ctx.user_id):
        raise AppError(409, "already_answered", "You answered already. Someone else has to too.")
    if approval.expires_at and approval.expires_at <= datetime.now(UTC):
        raise AppError(409, "approval_expired", "This request has expired.")
    if not approval.can_decide:
        raise not_allowed("Your company's approval rules ask for someone else to decide.")
    if body.decision == "changes_requested" and not approval.can_request_changes:
        raise AppError(409, "yes_or_no", "A workflow waits for yes or no.")
    await ctx.conn.execute(
        "insert into app.approval_decisions (tenant_id, approval_id, user_id, decision, note)"
        " values (%s, %s, %s, %s, %s)",
        (ctx.tenant_id, approval_id, ctx.user_id, body.decision, body.note),
    )
    given = (await _row(ctx, approval_id))["approvals_given"]
    waits = body.decision == "approved" and given < approval.approvals_needed
    if not waits:
        await ctx.conn.execute(
            "update app.approvals set status = %s, decided_by = %s, decision_note = %s,"
            " decided_at = now() where id = %s and tenant_id = %s",
            (body.decision, ctx.user_id, body.note, approval_id, ctx.tenant_id),
        )
    await audit.record(
        ctx,
        "approval.first_yes" if waits else f"approval.{body.decision}",
        target_type="approval",
        target_id=approval_id,
        target_label=approval.title,
        details={"note": body.note} if body.note else None,
    )
    if not waits:
        await _record_task(ctx, approval)
        row = await _row(ctx, approval_id)
        # A run or a workflow goes on by itself, and tells what came of it.
        if row["agent_id"] is None and row["requested_by"] != ctx.user_id:
            await notify(
                ctx,
                row["requested_by"],
                "approval_decided",
                f"{_SAID[body.decision]}: {approval.title}",
                approval_id=approval_id,
            )
    return await get(ctx, approval_id)


async def _voters(ctx: WorkspaceContext, approval_id: UUID) -> list[UUID]:
    rows = await fetch_all(
        ctx.conn,
        "select user_id from app.approval_decisions where approval_id = %s and tenant_id = %s",
        (approval_id, ctx.tenant_id),
    )
    return [row["user_id"] for row in rows]


async def carry_out(ctx: WorkspaceContext, approval_id: UUID, body: CarriedOut) -> ApprovalDetail:
    """A person did what was approved, outside Imboni. The approval is checked again first."""
    ctx = await lock_workspace(ctx)
    row = await _row(ctx, approval_id)
    if not row["needs_person"] or row["status"] != "approved":
        raise AppError(409, "not_approved", "Only an approved action can be carried out.")
    if row["carried_out_at"]:
        raise AppError(409, "already_carried_out", "This was carried out already.")
    if not _may_carry_out(ctx, row):
        raise not_allowed()
    if problem := _too_few(row):
        raise AppError(409, "approval_not_valid", problem)
    await ctx.conn.execute(
        "update app.approvals set carried_out_at = now(), carried_out_by = %s,"
        " carried_out_note = %s where id = %s and tenant_id = %s",
        (ctx.user_id, body.note, approval_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        "approval.carried_out",
        target_type="approval",
        target_id=approval_id,
        target_label=row["title"],
        details={"note": body.note},
    )
    return await get(ctx, approval_id)


async def _record_task(ctx: WorkspaceContext, approval: Approval) -> None:
    """The database moved the task on together with the decision. This is the record of it."""
    if approval.task_id is None:
        return
    task = await fetch_one(
        ctx.conn,
        "select title, status from app.tasks where id = %s and tenant_id = %s",
        (approval.task_id, ctx.tenant_id),
    )
    assert task is not None  # noqa: S101 - a foreign key keeps it
    await audit.record(
        ctx,
        "task.status_changed",
        target_type="task",
        target_id=approval.task_id,
        target_label=task["title"],
        details={"from": "in_review", "to": task["status"]},
    )


async def withdraw(ctx: WorkspaceContext, approval_id: UUID) -> ApprovalDetail:
    ctx = await lock_workspace(ctx)
    approval = await _pending(ctx, approval_id)
    if not approval.can_withdraw:
        raise not_allowed("Only the person who asked can withdraw a request.")
    if approval.workflow_run_id:
        raise AppError(409, "stop_the_run", "Stop the workflow run instead.")
    await ctx.conn.execute(
        "update app.approvals set status = 'withdrawn', decided_at = now()"
        " where id = %s and tenant_id = %s",
        (approval_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        "approval.withdrawn",
        target_type="approval",
        target_id=approval_id,
        target_label=approval.title,
    )
    await _record_task(ctx, approval)
    return await get(ctx, approval_id)


@dataclass(frozen=True)
class About:
    """What the person who decides needs to know."""

    action_type: ActionType = "other"
    risk: Risk = "low"
    reason: str = ""
    evidence: tuple[dict[str, Any], ...] = ()
    impact: str = ""
    amount: Decimal | None = None
    currency: str | None = None
    needs_person: bool = False

    @property
    def at_least(self) -> Risk:
        """Whoever asks can call it riskier than its kind, never safer."""
        return max(self.risk, ACTION_TYPES[self.action_type].risk, key=RISKS.index)


async def _ask(
    ctx: WorkspaceContext,
    *,
    title: str,
    details: str,
    department_id: UUID | None,
    requester_may_decide: bool,
    about: About,
    task_id: UUID | None = None,
    workflow_run_id: UUID | None = None,
    action: "Action | None" = None,
    arguments: dict[str, Any] | None = None,
    action_hash: bytes | None = None,
    hours: int | None = None,
    revises_id: UUID | None = None,
) -> UUID:
    values = {
        "tenant_id": ctx.tenant_id,
        "department_id": department_id,
        "title": title[:200],
        "details": details[:5000],
        "requested_by": ctx.user_id,
        "requester_may_decide": requester_may_decide,
        "task_id": task_id,
        "workflow_run_id": workflow_run_id,
        "agent_id": action and action.agent_id,
        "execution_id": action and action.execution_id,
        "tool": action and action.tool,
        "arguments": Jsonb(arguments) if arguments is not None else None,
        "action_hash": action_hash,
        "action_type": about.action_type,
        "risk": about.at_least,
        "reason": about.reason[:2000],
        "evidence": Jsonb(list(about.evidence)),
        "impact": about.impact[:2000],
        "amount": about.amount,
        "currency": about.currency,
        "needs_person": about.needs_person,
        "revises_id": revises_id,
    }
    names = ", ".join(values)
    places = ", ".join(f"%({name})s" for name in values)
    row = await fetch_one(
        ctx.conn,
        f"insert into app.approvals ({names}, expires_at) values"  # noqa: S608 - names from above
        f" ({places}, now() + make_interval(hours => %(hours)s))"
        " returning id",
        {**values, "hours": hours},
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "approval.requested",
        target_type="approval",
        target_id=row["id"],
        target_label=title[:200],
        details={"action_type": about.action_type, "risk": about.at_least},
    )
    approval_id: UUID = row["id"]
    return approval_id


async def ask_for_task(
    ctx: WorkspaceContext,
    task_id: UUID,
    *,
    title: str,
    details: str,
    department_id: UUID | None,
    requester_may_decide: bool,
) -> UUID:
    """The database closes the task, or sends it back, together with the decision."""
    return await _ask(
        ctx,
        title=title,
        details=details,
        department_id=department_id,
        requester_may_decide=requester_may_decide,
        about=About("internal_work"),
        task_id=task_id,
    )


async def withdraw_for_task(ctx: WorkspaceContext, task_id: UUID) -> None:
    await ctx.conn.execute(
        "update app.approvals set status = 'withdrawn', decided_at = now()"
        " where tenant_id = %s and task_id = %s and status = 'pending'",
        (ctx.tenant_id, task_id),
    )


async def ask_for_run(
    ctx: WorkspaceContext,
    run_id: UUID,
    *,
    title: str,
    details: str,
    department_id: UUID | None,
    requester_may_decide: bool,
    hours: int | None,
    action_type: ActionType = "other",
    arguments: dict[str, Any] | None = None,
    fingerprint: bytes | None = None,
) -> UUID:
    """A question of a workflow. With a fingerprint it allows exactly one action, once."""
    return await _ask(
        ctx,
        title=title,
        details=details,
        department_id=department_id,
        requester_may_decide=requester_may_decide,
        about=About(action_type),
        workflow_run_id=run_id,
        arguments=arguments,
        action_hash=fingerprint,
        hours=hours,
    )


async def withdraw_for_run(scope: Scope, run_id: UUID) -> None:
    await scope.conn.execute(
        "update app.approvals set status = 'withdrawn', decided_at = now()"
        " where tenant_id = %s and workflow_run_id = %s and status = 'pending'",
        (scope.tenant_id, run_id),
    )


@dataclass(frozen=True)
class Action:
    """One exact action of an AI employee. Any change to it needs a new approval."""

    tenant_id: UUID
    execution_id: UUID
    agent_id: UUID
    # The profile's version: an approval given to an older profile no longer counts.
    agent_version: int
    tool: str
    tool_version: int
    arguments: dict[str, Any]

    @property
    def fingerprint(self) -> bytes:
        return hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True, default=str).encode()
        ).digest()


async def ask_for_action(
    ctx: WorkspaceContext,
    action: Action,
    about: About,
    *,
    title: str,
    details: str,
    department_id: UUID | None,
) -> UUID:
    # The latest answer to the same work, if it was to change something.
    before = await fetch_one(
        ctx.conn,
        "select id, status from app.approvals where tenant_id = %s and execution_id = %s"
        " and tool = %s order by created_at desc limit 1",
        (ctx.tenant_id, action.execution_id, action.tool),
    )
    return await _ask(
        ctx,
        title=title,
        details=details,
        department_id=department_id,
        requester_may_decide=False,
        about=about,
        action=action,
        arguments=action.arguments,
        action_hash=action.fingerprint,
        hours=await policies.hours_for(ctx, about.action_type),
        revises_id=before["id"] if before and before["status"] == "changes_requested" else None,
    )


async def people_to_ask(ctx: WorkspaceContext, approval_id: UUID, first: set[UUID]) -> set[UUID]:
    """Who has to hear about a request: `first`, if enough of them can answer it. If not,
    everyone who can."""
    rows = await fetch_all(
        ctx.conn,
        f"""select m.user_id, coalesce(p.approvals_needed, 1) as needed
        from app.approvals a {_POLICY} join app.memberships m on m.tenant_id = a.tenant_id
        where a.id = %s and a.tenant_id = %s and {authority("m.user_id", "a.department_id", "p")}
          and (m.user_id <> a.requested_by or a.agent_id is not null or a.requester_may_decide)
        order by m.created_at limit 50""",  # noqa: S608 - constants
        (approval_id, ctx.tenant_id),
    )
    people = {row["user_id"] for row in rows}
    return people & first if rows and len(people & first) >= rows[0]["needed"] else people


@dataclass(frozen=True)
class Verdict:
    outcome: Literal["waiting", "approved", "refused"]
    message: str = ""


async def use(ctx: WorkspaceContext, approval_id: UUID, fingerprint: bytes) -> Verdict:
    """Checked at the moment of the action. Uses the approval up, in the action's transaction."""
    row = await fetch_one(
        ctx.conn,
        f"""
        select a.status, a.action_hash, a.used_at, a.decision_note, a.expires_at <= now() as late,
          coalesce(p.approvals_needed, 1) as approvals_needed, {_VALID_YES} as approvals_given
        from app.approvals a {_POLICY} where a.id = %s and a.tenant_id = %s for update of a
        """,  # noqa: S608 - constants
        (approval_id, ctx.tenant_id),
    )
    if row is None:
        return Verdict("refused", "The approval no longer exists.")
    note = f" They wrote: {row['decision_note']}" if row["decision_note"] else ""
    if row["status"] == "pending" and not row["late"]:
        return Verdict("waiting")
    if row["status"] == "rejected":
        return Verdict("refused", f"A person said no.{note}")
    if row["status"] == "changes_requested":
        return Verdict("refused", f"A person wants changes first, then you may ask again.{note}")
    if row["status"] != "approved" or row["late"]:
        return Verdict("refused", "Nobody approved this in time, or the request was withdrawn.")
    if row["used_at"] is not None:
        return Verdict("refused", "This approval was already used.")
    if problem := _too_few(row):
        return Verdict("refused", problem)
    if row["action_hash"] is None or bytes(row["action_hash"]) != fingerprint:
        return Verdict("refused", "What was approved has changed since. Ask again.")
    await ctx.conn.execute(
        "update app.approvals set used_at = now() where id = %s and tenant_id = %s",
        (approval_id, ctx.tenant_id),
    )
    return Verdict("approved", f"A person said yes.{note}")
