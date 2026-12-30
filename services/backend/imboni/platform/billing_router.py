from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from imboni.core.billing import InvoiceStatus
from imboni.core.pagination import Page, Paging
from imboni.platform import billing, operations, reports
from imboni.platform.billing import (
    AskSupportAccess,
    BillingSettings,
    BillingSetup,
    CompanyBilling,
    CompanyInvoice,
    CompanyTax,
    Failure,
    OrderForCompany,
    PlatformInvoice,
    RecordPayment,
    SetSupport,
    UnmatchedPayment,
    VoidInvoice,
)
from imboni.platform.context import Staff
from imboni.platform.operations import Operations, ServiceState
from imboni.platform.reports import Report, Revenue
from imboni.platform.service import CompanyDetail

router = APIRouter(prefix="/v1", tags=["platform"])
Days = Annotated[int, Query(ge=1, le=366)]
Search = Annotated[str | None, Query(max_length=100)]


@router.get("/reports/usage", operation_id="getUsageReport")
async def usage_report(staff: Staff, days: Days = 30) -> Report:
    return await reports.report(staff, days)


@router.get("/reports/revenue", operation_id="getRevenueReport")
async def revenue_report(staff: Staff, days: Days = 30) -> Revenue:
    return await reports.revenue(staff, days)


@router.get("/reports/health", operation_id="getHealthReport")
async def health_report(staff: Staff, request: Request) -> list[ServiceState]:
    return await operations.health(staff, request.app.state.settings.supabase_url)


@router.get("/reports/operations", operation_id="getOperationsReport")
async def operations_report(
    staff: Staff, hours: Annotated[int, Query(ge=1, le=168)] = 24
) -> Operations:
    return await operations.report(staff, hours)


@router.get("/billing-settings", operation_id="getBillingSettings")
async def get_billing_settings(staff: Staff) -> BillingSetup:
    return await billing.get_settings(staff)


@router.put("/billing-settings", operation_id="saveBillingSettings")
async def save_billing_settings(body: BillingSettings, staff: Staff) -> BillingSetup:
    return await billing.save_settings(staff, body)


@router.get("/invoices", operation_id="listPlatformInvoices")
async def list_invoices(
    staff: Staff,
    paging: Paging,
    q: Search = None,
    status: InvoiceStatus | Literal["overdue"] | None = None,
) -> Page[CompanyInvoice]:
    return await billing.list_invoices(staff, paging, query=q or None, status=status)


@router.get("/invoices/{invoice_id}", operation_id="getPlatformInvoice")
async def get_invoice(invoice_id: UUID, staff: Staff) -> PlatformInvoice:
    return await billing.get_invoice(staff, invoice_id)


@router.post("/invoices/{invoice_id}/payment", operation_id="recordPayment")
async def record_payment(invoice_id: UUID, body: RecordPayment, staff: Staff) -> PlatformInvoice:
    return await billing.record_payment(staff, invoice_id, body)


@router.post("/invoices/{invoice_id}/void", operation_id="voidInvoice")
async def void_invoice(invoice_id: UUID, body: VoidInvoice, staff: Staff) -> PlatformInvoice:
    return await billing.void_invoice(staff, invoice_id, body)


@router.get("/unmatched-payments", operation_id="listUnmatchedPayments")
async def list_unmatched(staff: Staff) -> list[UnmatchedPayment]:
    return await billing.list_unmatched(staff)


@router.get("/companies/{company_id}/billing", operation_id="getCompanyBilling")
async def company_billing(company_id: UUID, staff: Staff) -> CompanyBilling:
    return await billing.company_billing(staff, company_id)


@router.post("/companies/{company_id}/orders", status_code=201, operation_id="orderForCompany")
async def order_for_company(company_id: UUID, body: OrderForCompany, staff: Staff) -> CompanyDetail:
    return await billing.order_for_company(staff, company_id, body)


@router.put("/companies/{company_id}/tax", operation_id="setCompanyTax")
async def set_tax(company_id: UUID, body: CompanyTax, staff: Staff) -> CompanyTax:
    return await billing.set_tax(staff, company_id, body)


@router.put("/companies/{company_id}/support", operation_id="setSupport")
async def set_support(company_id: UUID, body: SetSupport, staff: Staff) -> CompanyDetail:
    return await billing.set_support(staff, company_id, body)


@router.post("/companies/{company_id}/support-access", operation_id="askSupportAccess")
async def ask_access(company_id: UUID, body: AskSupportAccess, staff: Staff) -> CompanyBilling:
    return await billing.ask_access(staff, company_id, body)


@router.delete("/companies/{company_id}/support-access", operation_id="endSupportAccess")
async def end_access(company_id: UUID, staff: Staff) -> CompanyBilling:
    return await billing.end_access(staff, company_id)


@router.post("/companies/{company_id}/failures", operation_id="viewCompanyFailures")
async def view_failures(company_id: UUID, staff: Staff) -> list[Failure]:
    """A POST, because looking is recorded."""
    return await billing.view_failures(staff, company_id)
