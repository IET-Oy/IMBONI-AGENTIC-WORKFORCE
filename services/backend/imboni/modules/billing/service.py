"""A company's own subscription, invoices and limits.

The rules are database functions (see the billing migration), because the platform and the worker
follow the same ones. This module checks who is asking and shows the result."""

import logging
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr

from imboni.adapters.payments import Mode, PaymentError, PaymentReport, Payments
from imboni.core.billing import (
    INVOICE,
    Interval,
    Invoice,
    InvoiceSummary,
    PlanCode,
    Quote,
    SubscriptionEvent,
    SubscriptionStatus,
)
from imboni.core.context import WorkspaceContext, WorkspaceSession, lock_workspace, not_allowed
from imboni.core.db import Pool, fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.entitlements.service import Limit

log = logging.getLogger("imboni")


class CompanySubscription(BaseModel):
    plan_code: str
    plan_name: str
    status: SubscriptionStatus
    trial_ends_at: datetime | None
    # Empty while nothing is billed: a trial, or a subscription that Imboni manages by hand.
    billing_interval: Interval | None
    price_cents: int | None
    currency: str | None
    period_start: datetime | None
    period_end: datetime | None
    grace_ends_at: datetime | None
    cancel_at_period_end: bool
    next_plan_name: str | None
    next_interval: Interval | None


class PlanOption(BaseModel):
    code: str
    name: str
    description: str
    price_month_cents: int | None
    price_year_cents: int | None
    currency: str
    max_users: int
    max_agents: int
    max_storage_mb: int
    max_ai_runs_per_day: int
    monthly_ai_credit_usd: int
    max_model_tier: Literal["economy", "standard", "advanced"]
    max_workflows: int
    max_workflow_runs_per_day: int
    max_integrations: int
    max_files_per_month: int
    max_api_requests_per_day: int


class BillingProfile(BaseModel):
    name: Annotated[str, text(200, 2)]
    address: Annotated[str, text(500, 5)]
    vat_id: Annotated[str, text(60)] = ""
    email: EmailStr | Literal[""] = ""


class Billing(BaseModel):
    as_of: datetime
    # Suspended because of an unpaid or ended subscription. Paying ends it.
    suspended_for_billing: bool
    subscription: CompanySubscription
    limits: list[Limit]
    profile: BillingProfile | None
    options: list[PlanOption]
    # False until Imboni has entered what an invoice needs. Nothing can be ordered before.
    can_order: bool
    # None: paying online isn't set up, so an invoice is paid by bank transfer.
    online_payment: Mode | None
    open_invoices: list[InvoiceSummary]


class Order(BaseModel):
    plan_code: PlanCode
    interval: Interval


class PlaceOrder(Order):
    # What the person saw and agreed to. If it changed since, nothing is ordered.
    price_cents: int
    starts: Literal["now", "period_end"]


class Ordered(BaseModel):
    # None: the change waits for the next period.
    invoice: Invoice | None


class SetCancellation(BaseModel):
    cancel: bool


class PayUrl(BaseModel):
    url: str


class SupportAccess(BaseModel):
    id: UUID
    staff_label: str
    reason: str
    status: Literal["requested", "approved", "declined", "ended"]
    is_open: bool
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None


class DecideSupport(BaseModel):
    decision: Literal["approve", "decline", "end"]
    hours: Literal[1, 8, 24, 72] = 24


async def overview(ctx: WorkspaceContext, payments: Payments | None) -> Billing:
    found = await fetch_one(
        ctx.conn,
        """
        select now() as as_of, t.suspended_for is not null as suspended_for_billing,
          app.billing_ready() as can_order, s.*, p.name as plan_name, n.name as next_plan_name
        from app.subscriptions s join app.tenants t on t.id = s.tenant_id
          join app.plans p on p.code = s.plan_code
          left join app.plans n on n.code = s.next_plan_code
        where s.tenant_id = %s
        """,
        (ctx.tenant_id,),
    )
    assert found is not None  # noqa: S101 - every company has a subscription
    options = await fetch_all(
        ctx.conn,
        "select * from app.plans where is_public and is_active"
        " order by coalesce(price_month_cents, price_year_cents / 12), code",
    )
    invoices = await fetch_all(
        ctx.conn,
        f"{INVOICE} and i.tenant_id = %s and i.status = 'open' order by i.due_at",
        (ctx.tenant_id,),
    )
    return Billing(
        as_of=found["as_of"],
        suspended_for_billing=found["suspended_for_billing"],
        subscription=CompanySubscription.model_validate(found),
        limits=await entitlements.limits(ctx),
        profile=await get_profile(ctx),
        options=[PlanOption.model_validate(o) for o in options],
        can_order=found["can_order"],
        online_payment=payments.mode if payments else None,
        open_invoices=[InvoiceSummary.model_validate(i) for i in invoices],
    )


async def get_profile(ctx: WorkspaceContext) -> BillingProfile | None:
    row = await fetch_one(
        ctx.conn,
        "select name, address, vat_id, email from app.billing_profiles where tenant_id = %s",
        (ctx.tenant_id,),
    )
    return BillingProfile.model_validate(row) if row else None


async def save_profile(ctx: WorkspaceContext, body: BillingProfile) -> BillingProfile:
    ctx = await lock_workspace(ctx, Permission.BILLING_MANAGE)
    before = await get_profile(ctx)
    if before == body:
        return body
    await ctx.conn.execute(
        "insert into app.billing_profiles (tenant_id, name, address, vat_id, email)"
        " values (%(tenant)s, %(name)s, %(address)s, %(vat_id)s, %(email)s)"
        " on conflict (tenant_id) do update set name = excluded.name,"
        " address = excluded.address, vat_id = excluded.vat_id, email = excluded.email",
        {**body.model_dump(), "tenant": ctx.tenant_id},
    )
    fields = tuple(BillingProfile.model_fields)
    old = before or BillingProfile.model_construct(name="", address="")
    await audit.record(
        ctx,
        "billing_details.changed",
        target_type="workspace",
        target_id=ctx.tenant_id,
        target_label=body.name,
        details=audit.changes(old, body, fields),
    )
    return body


async def quote(ctx: WorkspaceContext, body: Order) -> Quote:
    row = await fetch_one(
        ctx.conn,
        "select * from app.my_billing_quote(%s, %s)",
        (body.plan_code, body.interval),
    )
    return Quote.model_validate(row)


async def order(ctx: WorkspaceContext, body: PlaceOrder) -> Ordered:
    ctx = await lock_workspace(ctx, Permission.BILLING_MANAGE)
    now = await quote(ctx, body)
    if (now.price_cents, now.starts) != (body.price_cents, body.starts):
        raise AppError(409, "offer_changed", "This offer has changed. Look at it again first.")
    row = await fetch_one(
        ctx.conn,
        "select app.my_billing_order(%s, %s) as id",
        (body.plan_code, body.interval),
    )
    invoice_id = row and row["id"]
    return Ordered(invoice=await get_invoice(ctx, invoice_id) if invoice_id else None)


async def set_cancellation(ctx: WorkspaceContext, cancel: bool) -> None:
    ctx = await lock_workspace(ctx, Permission.BILLING_MANAGE)
    await ctx.conn.execute("select app.my_billing_cancel(%s)", (cancel,))


async def list_invoices(ctx: WorkspaceContext, paging: PageParams) -> Page[InvoiceSummary]:
    return await paginate(
        ctx.conn,
        InvoiceSummary,
        INVOICE + " and i.tenant_id = %(tenant)s",
        {"tenant": ctx.tenant_id},
        order="issued_at desc, number desc",
        paging=paging,
    )


async def get_invoice(ctx: WorkspaceContext, invoice_id: UUID) -> Invoice:
    row = await fetch_one(
        ctx.conn, INVOICE + " and i.tenant_id = %s and i.id = %s", (ctx.tenant_id, invoice_id)
    )
    if row is None:
        raise AppError(404, "invoice_not_found", "Invoice not found.")
    return Invoice.model_validate(row)


async def withdraw(ctx: WorkspaceContext, invoice_id: UUID) -> Invoice:
    ctx = await lock_workspace(ctx, Permission.BILLING_MANAGE)
    await get_invoice(ctx, invoice_id)
    await ctx.conn.execute("select app.my_billing_withdraw(%s)", (invoice_id,))
    return await get_invoice(ctx, invoice_id)


async def pay(
    session: WorkspaceSession,
    payments: Payments | None,
    invoice_id: UUID,
    origin: str,
    pool: Pool,
) -> PayUrl:
    async with session.open() as ctx:
        invoice = await get_invoice(ctx, invoice_id)
        if payments is None:
            raise AppError(
                503,
                "online_payment_unavailable",
                "Paying online isn't set up yet. Pay by transfer.",
            )
        if invoice.status != "open":
            raise AppError(409, "invoice_not_open", "This invoice doesn't have to be paid.")
        page = await fetch_one(
            ctx.conn,
            "select url, reference, expires_at > now() + interval '1 minute' as usable"
            " from app.payment_pages where tenant_id = %s and invoice_id = %s",
            (ctx.tenant_id, invoice_id),
        )
        payer = await fetch_one(
            ctx.conn, "select email from app.users where id = %s", (ctx.user_id,)
        )
        tenant_id = ctx.tenant_id
    try:
        # Someone may have paid already, while the message about it got lost.
        report = await payments.check(page["reference"]) if page else None
        if report:
            await receive(pool, payments.name, report)
            async with session.open() as ctx:
                invoice = await get_invoice(ctx, invoice_id)
            if invoice.status != "open":
                raise AppError(409, "invoice_not_open", "This invoice has just been paid.")
        if page and page["usable"] and not report:
            return PayUrl(url=page["url"])
        made = await payments.page(
            invoice_id=invoice_id,
            number=invoice.number,
            amount_cents=invoice.total_cents,
            currency=invoice.currency,
            email=invoice.buyer.email or (payer["email"] if payer else ""),
            customer=invoice.buyer.name,
            back=f"{origin.rstrip('/')}/w/{tenant_id}/billing/{invoice_id}",
        )
    except PaymentError as exc:
        log.warning("%s could not open a payment page: %s", payments.name, exc)
        raise AppError(
            502, "payment_unavailable", "The payment service didn't answer. Nothing was charged."
        ) from exc
    async with session.settle() as ctx:
        await ctx.conn.execute(
            "insert into app.payment_pages (invoice_id, tenant_id, url, reference, expires_at)"
            " values (%s, %s, %s, %s, %s) on conflict (invoice_id) do update"
            " set url = excluded.url, reference = excluded.reference,"
            " expires_at = excluded.expires_at",
            (invoice_id, ctx.tenant_id, made.url, made.reference, made.expires_at),
        )
    return PayUrl(url=made.url)


async def check_payment(
    session: WorkspaceSession, payments: Payments | None, invoice_id: UUID, pool: Pool
) -> Invoice:
    async with session.open() as ctx:
        invoice = await get_invoice(ctx, invoice_id)
        page = await fetch_one(
            ctx.conn,
            "select reference from app.payment_pages where tenant_id = %s and invoice_id = %s",
            (ctx.tenant_id, invoice_id),
        )
    if payments is None or page is None or invoice.status != "open":
        return invoice
    try:
        report = await payments.check(page["reference"])
    except PaymentError as exc:
        log.warning("%s could not be asked about a payment: %s", payments.name, exc)
        raise AppError(
            502, "payment_unavailable", "The payment service didn't answer. Try again later."
        ) from exc
    if report:
        await receive(pool, payments.name, report)
    async with session.open() as ctx:
        return await get_invoice(ctx, invoice_id)


async def receive(pool: Pool, provider: str, report: PaymentReport) -> None:
    async with pool.connection() as conn:
        row = await fetch_one(
            conn,
            "select app.receive_payment(%s, %s, %s, %s, %s, %s, %s) as outcome",
            (
                provider,
                report.event_id,
                report.invoice_id,
                report.amount_cents,
                report.currency,
                report.reference,
                report.succeeded,
            ),
        )
    if row and row["outcome"] == "unmatched":
        log.warning("a payment matches no open invoice; see the platform's invoices")


async def history(ctx: WorkspaceContext) -> list[SubscriptionEvent]:
    rows = await fetch_all(
        ctx.conn,
        "select id, actor_label, changes, created_at from app.subscription_events"
        " where tenant_id = %s order by id desc limit 100",
        (ctx.tenant_id,),
    )
    return [SubscriptionEvent.model_validate(row) for row in rows]


# Support access -------------------------------------------------------------------------------

_SUPPORT = """
    select id, staff_label, reason, status, created_at, decided_at, expires_at,
      status = 'approved' and expires_at > now() as is_open
    from app.support_access where tenant_id = %(tenant)s
"""


async def list_support(ctx: WorkspaceContext) -> list[SupportAccess]:
    rows = await fetch_all(
        ctx.conn, _SUPPORT + " order by created_at desc limit 20", {"tenant": ctx.tenant_id}
    )
    return [SupportAccess.model_validate(row) for row in rows]


async def decide_support(
    ctx: WorkspaceContext, access_id: UUID, body: DecideSupport
) -> SupportAccess:
    ctx = await lock_workspace(ctx, Permission.BILLING_MANAGE)
    if not ctx.is_owner:
        raise not_allowed("Only a company owner decides about support access.")
    status = {"approve": "approved", "decline": "declined", "end": "ended"}[body.decision]
    params = {"tenant": ctx.tenant_id, "id": access_id, "user": ctx.user_id, "status": status}
    before = await fetch_one(ctx.conn, _SUPPORT + " and id = %(id)s for update", params)
    if before is None:
        raise AppError(404, "request_not_found", "Request not found.")
    if before["status"] != ("approved" if body.decision == "end" else "requested"):
        raise AppError(409, "already_decided", "This has been decided already.")
    await ctx.conn.execute(
        "update app.support_access set status = %(status)s, decided_by = %(user)s,"
        " decided_at = now(), expires_at = case %(status)s"
        " when 'approved' then now() + make_interval(hours => %(hours)s)"
        " when 'ended' then now() end"
        " where tenant_id = %(tenant)s and id = %(id)s",
        {**params, "hours": body.hours},
    )
    await audit.record(
        ctx,
        f"support.{status}",
        target_type="workspace",
        target_id=ctx.tenant_id,
        target_label=before["staff_label"],
        details={"reason": before["reason"]}
        | ({"hours": body.hours} if body.decision == "approve" else {}),
    )
    row = await fetch_one(ctx.conn, _SUPPORT + " and id = %(id)s", params)
    return SupportAccess.model_validate(row)
