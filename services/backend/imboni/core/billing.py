"""What the company API and the platform API both show about money. Amounts are in cents."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

Interval = Literal["month", "year"]
SubscriptionStatus = Literal["trialing", "active", "past_due", "suspended", "cancelled"]
InvoiceStatus = Literal["open", "paid", "void"]
# The same list as app.is_billing_currency: all of them have two decimals.
Currency = Literal[
    "EUR", "USD", "GBP", "SEK", "NOK", "DKK", "CHF", "CAD", "AUD", "KES", "ZAR", "NGN", "INR"
]
PlanCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,39}$")]


class InvoiceSummary(BaseModel):
    id: UUID
    number: str
    kind: Literal["start", "change", "renewal"]
    status: InvoiceStatus
    is_overdue: bool
    currency: str
    total_cents: int
    issued_at: datetime
    due_at: datetime
    paid_at: datetime | None


class InvoiceLine(BaseModel):
    text: str
    cents: int


class Seller(BaseModel):
    name: str
    number: str
    vat_id: str
    address: str
    email: str
    bank_details: str


class Buyer(BaseModel):
    name: str
    address: str
    vat_id: str
    email: str
    country: str


class Invoice(InvoiceSummary):
    plan_name: str
    billing_interval: Interval
    period_start: datetime | None
    period_end: datetime | None
    lines: list[InvoiceLine]
    net_cents: int
    tax_percent: float
    tax_cents: int
    tax_note: str
    seller: Seller
    buyer: Buyer
    paid_by: Literal["card", "transfer", "nothing_due"] | None
    payment_reference: str
    payment_problem: str
    voided_at: datetime | None
    void_reason: str


class Quote(BaseModel):
    # now: paid now, and then it starts. period_end: it starts with the next period.
    starts: Literal["now", "period_end"]
    kind: Literal["start", "change", "renewal"]
    price_cents: int
    credit_cents: int
    net_cents: int
    tax_percent: float
    tax_cents: int
    total_cents: int
    currency: str
    tax_note: str
    period_end: datetime


class SubscriptionEvent(BaseModel):
    id: int
    actor_label: str
    changes: dict[str, dict[str, str | int | bool | None]]
    created_at: datetime


INVOICE = (
    "select i.*, p.name as plan_name, i.status = 'open' and i.due_at < now() as is_overdue"
    " from app.invoices i join app.plans p on p.code = i.plan_code where true"
)
