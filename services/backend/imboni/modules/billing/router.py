from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from imboni.adapters.payments import PaymentError, Payments
from imboni.core.billing import Invoice, InvoiceSummary, Quote, SubscriptionEvent
from imboni.core.context import WorkspaceContext, WorkspaceSession, require, session
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.billing import service
from imboni.modules.billing.service import (
    Billing,
    BillingProfile,
    DecideSupport,
    Order,
    Ordered,
    PayUrl,
    PlaceOrder,
    SetCancellation,
    SupportAccess,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["billing"])
payments_router = APIRouter(prefix="/v1/payments", tags=["billing"])
Manages = Annotated[WorkspaceContext, Depends(require(Permission.BILLING_MANAGE))]
ManagesSession = Annotated[WorkspaceSession, Depends(session(Permission.BILLING_MANAGE))]
_LONGEST_MESSAGE = 1_000_000


def _payments(request: Request) -> Payments | None:
    payments: Payments | None = request.app.state.payments
    return payments


UsesPayments = Annotated[Payments | None, Depends(_payments)]


@router.get("/billing", operation_id="getBilling")
async def get_billing(ctx: Manages, payments: UsesPayments) -> Billing:
    return await service.overview(ctx, payments)


@router.get("/billing/history", operation_id="listSubscriptionHistory")
async def list_history(ctx: Manages) -> list[SubscriptionEvent]:
    return await service.history(ctx)


@router.put("/billing/profile", operation_id="saveBillingProfile")
async def save_profile(body: BillingProfile, ctx: Manages) -> BillingProfile:
    return await service.save_profile(ctx, body)


@router.post("/billing/quote", operation_id="quoteOrder")
async def quote(body: Order, ctx: Manages) -> Quote:
    return await service.quote(ctx, body)


@router.post("/billing/orders", status_code=201, operation_id="placeOrder")
async def place_order(body: PlaceOrder, ctx: Manages) -> Ordered:
    return await service.order(ctx, body)


@router.put("/billing/cancellation", operation_id="setCancellation")
async def set_cancellation(body: SetCancellation, ctx: Manages, payments: UsesPayments) -> Billing:
    await service.set_cancellation(ctx, body.cancel)
    return await service.overview(ctx, payments)


@router.get("/billing/invoices", operation_id="listInvoices")
async def list_invoices(ctx: Manages, paging: Paging) -> Page[InvoiceSummary]:
    return await service.list_invoices(ctx, paging)


@router.get("/billing/invoices/{invoice_id}", operation_id="getInvoice")
async def get_invoice(invoice_id: UUID, ctx: Manages) -> Invoice:
    return await service.get_invoice(ctx, invoice_id)


@router.post("/billing/invoices/{invoice_id}/withdraw", operation_id="withdrawOrder")
async def withdraw(invoice_id: UUID, ctx: Manages) -> Invoice:
    return await service.withdraw(ctx, invoice_id)


@router.post("/billing/invoices/{invoice_id}/pay", operation_id="payInvoice")
async def pay(
    invoice_id: UUID, session: ManagesSession, payments: UsesPayments, request: Request
) -> PayUrl:
    return await service.pay(session, payments, invoice_id, request.app.state.settings.web_origin)


@router.get("/support-access", operation_id="listSupportAccess")
async def list_support(ctx: Manages) -> list[SupportAccess]:
    return await service.list_support(ctx)


@router.put("/support-access/{access_id}", operation_id="decideSupportAccess")
async def decide_support(access_id: UUID, body: DecideSupport, ctx: Manages) -> SupportAccess:
    return await service.decide_support(ctx, access_id, body)


@payments_router.post("/stripe", status_code=204, include_in_schema=False)
async def receive_stripe(
    request: Request,
    payments: UsesPayments,
    stripe_signature: Annotated[str, Header()] = "",
) -> None:
    """Only a message with Stripe's signature gets any further than this function."""
    if payments is None or payments.name != "stripe":
        raise AppError(404, "not_found", "Not found.")
    content = b""
    async for chunk in request.stream():
        content += chunk
        if len(content) > _LONGEST_MESSAGE:
            raise AppError(413, "too_large", "This message is too large.")
    try:
        report = payments.read(content, stripe_signature)
    except PaymentError as exc:
        raise AppError(400, "bad_signature", "This message isn't from the provider.") from exc
    if report:
        await service.receive(request.app.state.pool, payments.name, report)
