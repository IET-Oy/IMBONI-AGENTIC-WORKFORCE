"""Approval requests between people.

A decision is recorded; it does not make anything happen yet. When agents can act,
their approvals will also be bound to one exact action.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import LongText, Title, text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import departments

ApprovalStatus = Literal["pending", "approved", "rejected", "withdrawn"]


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
    can_withdraw: bool


_SELECT = """
    select a.id, a.title, a.details, a.department_id, a.status, a.decision_note, a.decided_at,
      a.created_at, d.name as department_name,
      coalesce(nullif(r.full_name, ''), r.email, 'Former member') as requested_by_name,
      case when a.decided_by is not null
        then coalesce(nullif(b.full_name, ''), b.email, 'Former member') end as decided_by_name,
      a.status = 'pending' and a.requested_by <> %(user)s and %(decide)s
        and (not %(scoped)s
          or (a.department_id is not null and a.department_id = %(my_department)s)) is true
        as can_decide,
      a.status = 'pending' and a.requested_by = %(user)s as can_withdraw
    from app.approvals a
      left join app.departments d on d.id = a.department_id
      left join app.users r on r.id = a.requested_by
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
    if approval.can_withdraw:
        raise not_allowed("Someone else has to decide on your own request.")
    ctx.require_in(Permission.APPROVALS_DECIDE, approval.department_id)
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
    return await get(ctx, approval_id)


async def withdraw(ctx: WorkspaceContext, approval_id: UUID) -> Approval:
    ctx = await lock_workspace(ctx)
    approval = await _pending(ctx, approval_id)
    if not approval.can_withdraw:
        raise not_allowed("Only the person who asked can withdraw a request.")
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
    return await get(ctx, approval_id)
