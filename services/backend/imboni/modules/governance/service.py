"""Approvals: people asking people, and AI employees asking before they act.

Between people, a decision is only recorded. For an AI employee it is bound to one exact
action, works once and expires. The person it works for may decide; the AI employee never can.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title, text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import departments

ApprovalStatus = Literal["pending", "approved", "rejected", "withdrawn", "expired"]
EXPIRES_AFTER = "72 hours"


class RequestApproval(BaseModel):
    title: Title
    details: LongText = ""
    department_id: UUID | None = None


class DecideApproval(BaseModel):
    decision: Literal["approved", "rejected"]
    note: Annotated[str, text(1000)] = ""


class Approval(RequestApproval):
    id: UUID
    status: ApprovalStatus
    department_name: str | None
    requested_by_name: str
    decided_by_name: str | None
    decision_note: str
    decided_at: datetime | None
    created_at: datetime
    can_decide: bool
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


_SELECT = """
    select a.id, a.title, a.details, a.department_id, a.status, a.decision_note, a.decided_at,
      a.created_at, d.name as department_name, a.agent_id, g.display_name as agent_name,
      a.execution_id, a.tool, a.arguments, a.expires_at, a.used_at,
      a.task_id, a.workflow_run_id,
      coalesce(nullif(r.full_name, ''), r.email, 'Former member') as requested_by_name,
      case when a.decided_by is not null
        then coalesce(nullif(b.full_name, ''), b.email, 'Former member') end as decided_by_name,
      a.status = 'pending' and (a.requested_by <> %(user)s or a.agent_id is not null
          or a.requester_may_decide)
        and coalesce(a.expires_at > now(), true) and %(decide)s
        and (not %(scoped)s
          or (a.department_id is not null and a.department_id = %(my_department)s)) is true
        as can_decide,
      a.status = 'pending' and a.requested_by = %(user)s as can_withdraw
    from app.approvals a
      left join app.departments d on d.id = a.department_id
      left join app.users r on r.id = a.requested_by
      left join app.agents g on g.id = a.agent_id
      left join app.users b on b.id = a.decided_by
    where a.tenant_id = %(tenant)s
"""


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "decide": ctx.can(Permission.APPROVALS_DECIDE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    status: ApprovalStatus | None,
    for_me: bool,
) -> Page[Approval]:
    return await paginate(
        ctx.conn,
        Approval,
        f"select * from ({_SELECT}) x where (%(status)s::text is null or status = %(status)s)"  # noqa: S608
        " and (not %(for_me)s or can_decide)",
        {**_params(ctx), "status": status, "for_me": for_me},
        order="created_at desc, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, approval_id: UUID) -> Approval:
    row = await fetch_one(
        ctx.conn, _SELECT + " and a.id = %(id)s", {**_params(ctx), "id": approval_id}
    )
    if row is None:
        raise AppError(404, "approval_not_found", "Approval request not found.")
    return Approval.model_validate(row)


async def request(ctx: WorkspaceContext, body: RequestApproval) -> Approval:
    await departments.require_open(ctx, body.department_id)
    row = await fetch_one(
        ctx.conn,
        "insert into app.approvals (tenant_id, department_id, title, details, requested_by)"
        " values (%s, %s, %s, %s, %s) returning id",
        (ctx.tenant_id, body.department_id, body.title, body.details, ctx.user_id),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "approval.requested",
        target_type="approval",
        target_id=row["id"],
        target_label=body.title,
    )
    return await get(ctx, row["id"])


async def _pending(ctx: WorkspaceContext, approval_id: UUID) -> Approval:
    approval = await get(ctx, approval_id)
    if approval.status != "pending":
        raise AppError(409, "already_decided", f"This request is already {approval.status}.")
    return approval


async def decide(ctx: WorkspaceContext, approval_id: UUID, body: DecideApproval) -> Approval:
    # Locking reloads the decider's authority, so a role removed a moment ago counts.
    ctx = await lock_workspace(ctx, Permission.APPROVALS_DECIDE)
    approval = await _pending(ctx, approval_id)
    ctx.require_in(Permission.APPROVALS_DECIDE, approval.department_id)
    if not approval.can_decide and approval.can_withdraw and approval.agent_id is None:
        raise not_allowed("Someone else has to decide on your own request.")
    if not approval.can_decide:
        raise AppError(409, "approval_expired", "This request has expired.")
    await ctx.conn.execute(
        "update app.approvals set status = %s, decided_by = %s, decision_note = %s,"
        " decided_at = now() where id = %s and tenant_id = %s",
        (body.decision, ctx.user_id, body.note, approval_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        f"approval.{body.decision}",
        target_type="approval",
        target_id=approval_id,
        target_label=approval.title,
        details={"note": body.note} if body.note else None,
    )
    await _record_task(ctx, approval)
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


async def withdraw(ctx: WorkspaceContext, approval_id: UUID) -> Approval:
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


async def _ask(
    ctx: WorkspaceContext,
    *,
    title: str,
    details: str,
    department_id: UUID | None,
    requester_may_decide: bool,
    task_id: UUID | None = None,
    workflow_run_id: UUID | None = None,
    arguments: dict[str, Any] | None = None,
    action_hash: bytes | None = None,
    hours: int | None = None,
) -> UUID:
    row = await fetch_one(
        ctx.conn,
        "insert into app.approvals (tenant_id, department_id, title, details, requested_by,"
        " requester_may_decide, task_id, workflow_run_id, arguments, action_hash, expires_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s))"
        " returning id",
        (
            ctx.tenant_id,
            department_id,
            title[:200],
            details[:5000],
            ctx.user_id,
            requester_may_decide,
            task_id,
            workflow_run_id,
            Jsonb(arguments) if arguments is not None else None,
            action_hash,
            hours,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "approval.requested",
        target_type="approval",
        target_id=row["id"],
        target_label=title[:200],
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
    ctx: WorkspaceContext, action: Action, *, title: str, details: str, department_id: UUID | None
) -> UUID:
    row = await fetch_one(
        ctx.conn,
        "insert into app.approvals (tenant_id, department_id, title, details, requested_by,"
        " agent_id, execution_id, tool, arguments, action_hash, expires_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() + %s::interval) returning id",
        (
            ctx.tenant_id,
            department_id,
            title[:200],
            details[:5000],
            ctx.user_id,
            action.agent_id,
            action.execution_id,
            action.tool,
            Jsonb(action.arguments),
            action.fingerprint,
            EXPIRES_AFTER,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "approval.requested",
        target_type="approval",
        target_id=row["id"],
        target_label=title,
    )
    approval_id: UUID = row["id"]
    return approval_id


@dataclass(frozen=True)
class Verdict:
    outcome: Literal["waiting", "approved", "refused"]
    message: str = ""


async def use(ctx: WorkspaceContext, approval_id: UUID, fingerprint: bytes) -> Verdict:
    """Checked at the moment of the action. Uses the approval up, in the action's transaction."""
    row = await fetch_one(
        ctx.conn,
        """
        select a.status, a.action_hash, a.used_at, a.decision_note, a.expires_at <= now() as late,
          exists (select from app.memberships m join app.roles r on r.id = m.role_id
            where m.tenant_id = a.tenant_id and m.user_id = a.decided_by and m.status = 'active'
              and (r.key = 'owner' or exists (select from app.role_permissions p
                where p.role_id = r.id and p.permission_code = 'approvals.decide'))
              and (not r.department_scoped or m.department_id = a.department_id)) as authorised
        from app.approvals a where a.id = %s and a.tenant_id = %s for update of a
        """,
        (approval_id, ctx.tenant_id),
    )
    if row is None:
        return Verdict("refused", "The approval no longer exists.")
    note = f" They wrote: {row['decision_note']}" if row["decision_note"] else ""
    if row["status"] == "pending" and not row["late"]:
        return Verdict("waiting")
    if row["status"] == "rejected":
        return Verdict("refused", f"A person said no.{note}")
    if row["status"] != "approved" or row["late"]:
        return Verdict("refused", "Nobody approved this in time, or the request was withdrawn.")
    if row["used_at"] is not None:
        return Verdict("refused", "This approval was already used.")
    if not row["authorised"]:
        return Verdict("refused", "The person who approved this may no longer approve it.")
    if row["action_hash"] is None or bytes(row["action_hash"]) != fingerprint:
        return Verdict("refused", "What was approved has changed since. Ask again.")
    await ctx.conn.execute(
        "update app.approvals set used_at = now() where id = %s and tenant_id = %s",
        (approval_id, ctx.tenant_id),
    )
    return Verdict("approved", f"A person said yes.{note}")
