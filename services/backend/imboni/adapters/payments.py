"""Collects money for an invoice through a payment provider.

Imboni's own invoices decide what is owed. A provider only offers a page to pay one, and then
reports what happened in a signed message. Another provider needs these same two methods."""

import secrets
import string
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

import httpx
import stripe

# live: real money. test: the provider's own test mode. simulated: a stand-in on this machine.
Mode = Literal["live", "test", "simulated"]
_PAGE_LASTS = timedelta(hours=1)
_PAID = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
_FAILED = "checkout.session.async_payment_failed"


class PaymentError(Exception):
    """The provider's own words stay in the log, because they can describe the account."""


@dataclass(frozen=True)
class PaymentPage:
    url: str
    expires_at: datetime


@dataclass(frozen=True)
class PaymentReport:
    event_id: str
    invoice_id: UUID | None
    amount_cents: int
    currency: str
    reference: str
    succeeded: bool


class Payments(Protocol):
    name: str
    mode: Mode

    async def page(
        self, *, invoice_id: UUID, number: str, amount_cents: int, currency: str, back: str
    ) -> PaymentPage: ...

    def read(self, content: bytes, signature: str) -> PaymentReport | None:
        """None: signed correctly, but not about a finished payment."""


class StripePayments:
    name = "stripe"

    def __init__(self, key: str, signing_secret: str, test_server: str | None = None) -> None:
        self._client = stripe.StripeClient(
            key,
            base_addresses={"api": test_server} if test_server else {},
            http_client=stripe.HTTPXClient(timeout=20),
            max_network_retries=1,
        )
        self._signing_secret = signing_secret
        self.mode: Mode = "simulated" if test_server else "test" if "_test_" in key else "live"

    async def page(
        self, *, invoice_id: UUID, number: str, amount_cents: int, currency: str, back: str
    ) -> PaymentPage:
        expires_at = datetime.now(UTC) + _PAGE_LASTS
        mark = "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))
        try:
            session = await self._client.v1.checkout.sessions.create_async(
                {
                    "mode": "payment",
                    "client_reference_id": str(invoice_id),
                    "line_items": [
                        {
                            "quantity": 1,
                            "price_data": {
                                "currency": currency.lower(),
                                "unit_amount": amount_cents,
                                # Tax is on our own invoice already, so Stripe adds none.
                                "product_data": {"name": f"Imboni invoice {number}"},
                            },
                        }
                    ],
                    "success_url": f"{back}?payment=sent",
                    "cancel_url": back,
                    "expires_at": int(expires_at.timestamp()),
                    "integration_identifier": f"imboni_invoice_{mark}",
                }
            )
        except (stripe.StripeError, httpx.HTTPError) as exc:
            raise PaymentError(type(exc).__name__) from exc
        if not session.url:
            raise PaymentError("no address")
        return PaymentPage(session.url, expires_at)

    def read(self, content: bytes, signature: str) -> PaymentReport | None:
        try:
            event = self._client.construct_event(content, signature, self._signing_secret)
        except (ValueError, stripe.SignatureVerificationError) as exc:
            raise PaymentError("not signed by the provider") from exc
        if event.type not in _PAID and event.type != _FAILED:
            return None
        found = event.data.object
        # A bank payment can finish the page days before the money arrives. That is reported later.
        if event.type in _PAID and found["payment_status"] == "unpaid":
            return None
        try:
            invoice_id = UUID(str(found["client_reference_id"]))
        except ValueError:
            invoice_id = None
        return PaymentReport(
            event_id=event.id,
            invoice_id=invoice_id,
            amount_cents=int(found["amount_total"] or 0),
            currency=str(found["currency"] or ""),
            reference=str(found["id"]),
            succeeded=event.type != _FAILED,
        )
