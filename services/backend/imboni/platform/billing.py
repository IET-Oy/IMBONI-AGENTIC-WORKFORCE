"""Invoices, billing settings and support for platform administrators."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, EmailStr, Field

from imboni.core.billing import (
    INVOICE,
    Interval,
    Invoice,
    InvoiceStatus,
    InvoiceSummary,
    PlanCode,
    SubscriptionEvent,
)
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.platform import service
from imboni.platform.context import StaffContext
from imboni.platform.service import CompanyDetail, SupportStatus


class BillingSettings(BaseModel):
    seller_name: Annotated[str, text(200)] = ""
    seller_number: Annotated[str, text(60)] = ""
    seller_vat_id: Annotated[str, text(60)] = ""
    seller_address: Annotated[str, text(500)] = ""
    seller_email: EmailStr | Literal[""] = ""
    bank_details: Annotated[str, text(500)] = ""
    # None: not decided yet, so no invoice can be written.
    tax_percent: float | None = Field(default=None, ge=0, le=50)
    payment_days: Annotated[int, Field(ge=1, le=90)] = 14
    grace_days: Annotated[int, Field(ge=0, le=90)] = 7
    # Off: a company that doesn't pay is shown as late, and people decide.
    suspend_automatically: bool = False


class BillingSetup(BillingSettings):
    is_ready: bool


class CompanyInvoice(InvoiceSummary):
    company_id: UUID
    company_name: str


class PlatformInvoice(Invoice):
    company_id: UUID
    company_name: str


class RecordPayment(BaseModel):
    reference: Annotated[str, text(200, 2)]


class VoidInvoice(BaseModel):
    reason: Annotated[str, text(300, 3)]


class UnmatchedPayment(BaseModel):
    """Money that a provider reported, but that fits no open invoice. It has to be sorted out."""

    provider: str
    event_id: str
    invoice_number: str | None
    amount_cents: int
    currency: str
    reference: str
    created_at: datetime


class OrderForCompany(BaseModel):
    plan_code: PlanCode
    interval: Interval


class CompanyTax(BaseModel):
    # None: the usual rate.
    percent: float | None = Field(ge=0, le=50)
    note: Annotated[str, text(300)] = ""


class SetSupport(BaseModel):
    status: SupportStatus
    note: Annotated[str, text(2000)] = ""


class AskSupportAccess(BaseModel):
    reason: Annotated[str, text(500, 5)]


class Access(BaseModel):
    staff_label: str
    is_mine: bool
    reason: str
    status: Literal["requested", "approved", "declined", "ended"]
    is_open: bool
    created_at: datetime
    expires_at: datetime | None


class UsageDay(BaseModel):
    metric: str
    day: date
    quantity: int


class CompanyBilling(BaseModel):
    invoices: list[InvoiceSummary]
    history: list[SubscriptionEvent]
    tax: CompanyTax
    access: list[Access]
    usage: list[UsageDay]


class Failure(BaseModel):
    kind: Literal["ai_work", "workflow"]
    title: str
    problem: str
    failed_at: datetime | None


# Settings ------------------------------------------------------------


async def get_settings(staff: StaffContext) -> BillingSetup:
    row = await fetch_one(
        staff.conn, "select *, app.billing_ready() as is_ready from app.billing_settings"
    )
    return BillingSetup.model_validate(row)


async def save_settings(staff: StaffContext, body: BillingSettings) -> BillingSetup:
    before = await get_settings(staff)
    await staff.conn.execute(
        "update app.billing_settings set seller_name = %(seller_name)s,"
        " seller_number = %(seller_number)s, seller_vat_id = %(seller_vat_id)s,"
        " seller_address = %(seller_address)s, seller_email = %(seller_email)s,"
        " bank_details = %(bank_details)s, tax_percent = %(tax_percent)s,"
        " payment_days = %(payment_days)s, grace_days = %(grace_days)s,"
        " suspend_automatically = %(suspend_automatically)s",
        body.model_dump(),
    )
    after = await get_settings(staff)
    old, new = before.model_dump(mode="json"), after.model_dump(mode="json")
    changes = {
        k: {"from": old[k], "to": new[k]} for k in BillingSettings.model_fields if old[k] != new[k]
    }
    if changes:
        await staff.record(
            "billing_settings.changed",
            target_type="settings",
            target_id="billing",
            target_label="Billing settings",
            details=changes,
        )
    return after


# Invoices ------------------------------------------------------------

_INVOICE = INVOICE.replace(
    " from app.invoices i",
    ", i.tenant_id as company_id, t.name as company_name"
    " from app.invoices i join app.tenants t on t.id = i.tenant_id",
)


async def list_invoices(
    staff: StaffContext,
    paging: PageParams,
    *,
    query: str | None,
    status: InvoiceStatus | Literal["overdue"] | None,
) -> Page[CompanyInvoice]:
    return await paginate(
        staff.conn,
        CompanyInvoice,
        _INVOICE
        + " and (%(query)s::text is null"
        + "   or strpos(lower(t.name || ' ' || i.number), lower(%(query)s)) > 0)"
        + " and (%(status)s::text is null or i.status = %(status)s"
        + "   or %(status)s = 'overdue' and i.status = 'open' and i.due_at < now())",
        {"query": query, "status": status},
        order="issued_at desc, number desc",
        paging=paging,
    )


async def get_invoice(staff: StaffContext, invoice_id: UUID) -> PlatformInvoice:
    row = await fetch_one(staff.conn, _INVOICE + " and i.id = %s", (invoice_id,))
    if row is None:
        raise AppError(404, "invoice_not_found", "Invoice not found.")
    return PlatformInvoice.model_validate(row)


async def record_payment(
    staff: StaffContext, invoice_id: UUID, body: RecordPayment
) -> PlatformInvoice:
    invoice = await get_invoice(staff, invoice_id)
    await staff.conn.execute(
        "select app.platform_record_payment(%s, %s)", (invoice_id, body.reference)
    )
    await staff.record(
        "invoice.paid",
        target_type="company",
        target_id=invoice.company_id,
        target_label=f"{invoice.number} of {invoice.company_name}",
        details={"reference": body.reference},
    )
    return await get_invoice(staff, invoice_id)


async def void_invoice(staff: StaffContext, invoice_id: UUID, body: VoidInvoice) -> PlatformInvoice:
    invoice = await get_invoice(staff, invoice_id)
    await staff.conn.execute("select app.platform_void_invoice(%s, %s)", (invoice_id, body.reason))
    await staff.record(
        "invoice.voided",
        target_type="company",
        target_id=invoice.company_id,
        target_label=f"{invoice.number} of {invoice.company_name}",
        details={"reason": body.reason},
    )
    return await get_invoice(staff, invoice_id)


async def list_unmatched(staff: StaffContext) -> list[UnmatchedPayment]:
    rows = await fetch_all(
        staff.conn,
        "select e.*, i.number as invoice_number from app.payment_events e"
        " left join app.invoices i on i.id = e.invoice_id where e.outcome = 'unmatched'"
        " order by e.created_at desc limit 50",
    )
    return [UnmatchedPayment.model_validate(row) for row in rows]


# One company ------------------------------------------------------------


async def company_billing(staff: StaffContext, company_id: UUID) -> CompanyBilling:
    await service.get_company(staff, company_id)
    invoices = await fetch_all(
        staff.conn,
        INVOICE + " and i.tenant_id = %s order by i.issued_at desc, i.number desc limit 24",
        (company_id,),
    )
    history = await fetch_all(
        staff.conn,
        "select id, actor_label, changes, created_at from app.subscription_events"
        " where tenant_id = %s order by id desc limit 50",
        (company_id,),
    )
    tax = await fetch_one(
        staff.conn,
        "select percent, note from app.billing_tax where tenant_id = %s",
        (company_id,),
    )
    access = await fetch_all(
        staff.conn,
        "select *, staff_id = %s as is_mine, status = 'approved' and expires_at > now() as is_open"
        " from app.support_access where tenant_id = %s order by created_at desc limit 10",
        (staff.user_id, company_id),
    )
    usage = await fetch_all(
        staff.conn,
        "select metric, day, quantity from app.usage_records where tenant_id = %s"
        " and day > (now() at time zone 'UTC')::date - 30 order by day, metric",
        (company_id,),
    )
    return CompanyBilling.model_validate(
        {
            "invoices": invoices,
            "history": history,
            "tax": tax or {"percent": None},
            "access": access,
            "usage": usage,
        }
    )


async def order_for_company(
    staff: StaffContext, company_id: UUID, body: OrderForCompany
) -> CompanyDetail:
    before = await service.get_company(staff, company_id)
    row = await fetch_one(
        staff.conn,
        "select app.platform_order(%s, %s, %s) as id",
        (company_id, body.plan_code, body.interval),
    )
    invoice = await get_invoice(staff, row["id"]) if row and row["id"] else None
    await staff.record(
        "subscription.ordered",
        target_type="company",
        target_id=company_id,
        target_label=before.name,
        details={**body.model_dump(), "invoice": invoice.number if invoice else None},
    )
    return await service.get_company(staff, company_id)


async def set_tax(staff: StaffContext, company_id: UUID, body: CompanyTax) -> CompanyTax:
    company = await service.get_company(staff, company_id)
    if body.percent is None:
        await staff.conn.execute("delete from app.billing_tax where tenant_id = %s", (company_id,))
    else:
        await staff.conn.execute(
            "insert into app.billing_tax (tenant_id, percent, note) values (%s, %s, %s)"
            " on conflict (tenant_id) do update set percent = excluded.percent,"
            " note = excluded.note",
            (company_id, body.percent, body.note),
        )
    await staff.record(
        "company.tax_changed",
        target_type="company",
        target_id=company_id,
        target_label=company.name,
        details=body.model_dump(),
    )
    return body


async def set_support(staff: StaffContext, company_id: UUID, body: SetSupport) -> CompanyDetail:
    company = await service.get_company(staff, company_id)
    await staff.conn.execute(
        "insert into app.support_cases (tenant_id, status, note, updated_by)"
        " values (%s, %s, %s, %s) on conflict (tenant_id) do update set status = excluded.status,"
        " note = excluded.note, updated_by = excluded.updated_by, updated_at = now()",
        (company_id, body.status, body.note, staff.full_name or staff.email),
    )
    if company.support_status != body.status:
        await staff.record(
            "support.changed",
            target_type="company",
            target_id=company_id,
            target_label=company.name,
            details={"status": {"from": company.support_status, "to": body.status}},
        )
    return await service.get_company(staff, company_id)


async def ask_access(
    staff: StaffContext, company_id: UUID, body: AskSupportAccess
) -> CompanyBilling:
    company = await service.get_company(staff, company_id)
    if company.status != "active":
        raise AppError(409, "not_active", "The owners can only decide while the company is active.")
    try:
        await staff.conn.execute(
            "select app.platform_request_support(%s, %s)", (company_id, body.reason)
        )
    except UniqueViolation as exc:
        raise AppError(409, "already_allowed", "The company allows this already.") from exc
    await staff.record(
        "support.requested",
        target_type="company",
        target_id=company_id,
        target_label=company.name,
        details={"reason": body.reason},
    )
    return await company_billing(staff, company_id)


async def end_access(staff: StaffContext, company_id: UUID) -> CompanyBilling:
    company = await service.get_company(staff, company_id)
    await staff.conn.execute("select app.platform_end_support(%s)", (company_id,))
    await staff.record(
        "support.ended",
        target_type="company",
        target_id=company_id,
        target_label=company.name,
    )
    return await company_billing(staff, company_id)


async def view_failures(staff: StaffContext, company_id: UUID) -> list[Failure]:
    """The database checks the company's permission and writes to both audit logs."""
    rows = await fetch_all(
        staff.conn, "select * from app.platform_support_failures(%s)", (company_id,)
    )
    return [Failure.model_validate(row) for row in rows]
