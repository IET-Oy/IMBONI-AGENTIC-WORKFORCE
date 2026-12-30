"""Collects money for an invoice through a payment provider.

Imboni's own invoices decide what is owed. A provider only offers a page to pay one, and then
tells what happened. Another provider needs these same methods."""

import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol
from uuid import UUID

import httpx

# live: real money. test: the provider's own test mode. simulated: a stand-in on this machine.
Mode = Literal["live", "test", "simulated"]
_PAGE_LASTS = timedelta(hours=1)


class PaymentError(Exception):
    """The provider didn't answer as it should. Its own words stay in the log."""


class NotSignedError(Exception):
    """The message doesn't come from the provider."""


@dataclass(frozen=True)
class PaymentPage:
    url: str
    reference: str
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
        self,
        *,
        invoice_id: UUID,
        number: str,
        amount_cents: int,
        currency: str,
        email: str,
        customer: str,
        back: str,
    ) -> PaymentPage: ...

    async def read(self, content: bytes, signature: str) -> PaymentReport | None:
        """None: it comes from the provider, but isn't about a finished payment."""

    async def check(self, reference: str) -> PaymentReport | None:
        """What became of a payment page. None: nobody finished paying on it."""


class FlutterwavePayments:
    """Flutterwave's version 3 interface, with the payment page that Flutterwave hosts.

    Its messages carry only a shared word, not a signature over the content. So a message is
    never believed: what counts is what Flutterwave answers when asked about that payment."""

    name = "flutterwave"

    def __init__(self, key: str, message_hash: str, test_server: str | None = None) -> None:
        self._key = key
        self._hash = message_hash
        self._server = (test_server or "https://api.flutterwave.com").rstrip("/")
        self.mode: Mode = "simulated" if test_server else "test" if "_TEST" in key else "live"

    async def _ask(
        self, method: str, path: str, *, missing_is_none: bool = False, **more: Any
    ) -> Any:
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                answer = await client.request(
                    method,
                    f"{self._server}/v3{path}",
                    headers={"authorization": f"Bearer {self._key}"},
                    **more,
                )
            if missing_is_none and answer.status_code in (400, 404):
                return None
            answer.raise_for_status()
            said = answer.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PaymentError(type(exc).__name__) from exc
        if not isinstance(said, dict) or said.get("status") != "success":
            raise PaymentError("refused")
        return said.get("data")

    async def page(
        self,
        *,
        invoice_id: UUID,
        number: str,
        amount_cents: int,
        currency: str,
        email: str,
        customer: str,
        back: str,
    ) -> PaymentPage:
        # Flutterwave wants a new reference for each page. The invoice can be read from it.
        reference = f"{invoice_id}.{secrets.token_hex(6)}"
        whole, cents = divmod(amount_cents, 100)
        data = await self._ask(
            "POST",
            "/payments",
            json={
                "tx_ref": reference,
                "amount": amount_cents / 100 if cents else whole,
                "currency": currency,
                "redirect_url": back,
                "customer": {"email": email, "name": customer},
                "customizations": {"title": f"Imboni invoice {number}"},
                "configurations": {"session_duration": int(_PAGE_LASTS.total_seconds() // 60)},
            },
        )
        url = data.get("link") if isinstance(data, dict) else None
        if not isinstance(url, str) or not url.startswith(("https://", self._server)):
            raise PaymentError("no address")
        return PaymentPage(url, reference, datetime.now(UTC) + _PAGE_LASTS)

    async def read(self, content: bytes, signature: str) -> PaymentReport | None:
        if not hmac.compare_digest(signature.encode(), self._hash.encode()):
            raise NotSignedError
        try:
            message = json.loads(content)
            if message.get("event") != "charge.completed":
                return None
            number = int(message["data"]["id"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        return _report(
            await self._ask("GET", f"/transactions/{number}/verify", missing_is_none=True)
        )

    async def check(self, reference: str) -> PaymentReport | None:
        return _report(
            await self._ask(
                "GET",
                "/transactions/verify_by_reference",
                missing_is_none=True,
                params={"tx_ref": reference},
            )
        )


def _report(found: Any) -> PaymentReport | None:
    # A transfer or mobile payment can stay pending for a while. It is reported again later.
    if not isinstance(found, dict) or found.get("status") not in ("successful", "failed"):
        return None
    try:
        # What was asked for, not what the customer was charged with Flutterwave's fee on top.
        amount = int(Decimal(str(found["amount"])) * 100)
        number = int(found["id"])
    except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
        raise PaymentError("unreadable") from exc
    reference = str(found.get("tx_ref", ""))
    try:
        invoice_id = UUID(reference.partition(".")[0])
    except ValueError:
        invoice_id = None
    return PaymentReport(
        # The message and our own question can both bring the same news. It counts once.
        event_id=f"{number}-{found['status']}",
        invoice_id=invoice_id,
        amount_cents=amount,
        currency=str(found.get("currency") or ""),
        reference=str(number),
        succeeded=found["status"] == "successful",
    )
