"""Looks at a website the way any visitor's browser does: one request, nothing sent or tried.

Goes over the same guarded path as webhooks, so it can't be pointed at an internal address."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ssl import cert_time_to_seconds

import httpx

from imboni.adapters.webhooks import BadAddress, locate

_TIMEOUT = 15
# What a browser is told to do to protect visitors.
PROTECTIONS = {
    "strict-transport-security": "Always use a secure connection",
    "content-security-policy": "Only load what the site allows",
    "x-content-type-options": "Don't guess file types",
    "x-frame-options": "Don't show the site inside another site",
    "referrer-policy": "Limit what other sites learn about visits",
}


@dataclass(frozen=True)
class Look:
    host: str
    problem: str = ""
    status: int | None = None
    certificate_until: datetime | None = None
    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


async def look_at(url: str, test_server: str | None) -> Look:
    try:
        host, address, extensions = await locate(url, test_server)
    except BadAddress as exc:
        return Look(url, str(exc))
    try:
        async with (
            asyncio.timeout(_TIMEOUT * 2),
            # No proxies from the environment, and no following to other addresses: those are
            # not authorised.
            httpx.AsyncClient(trust_env=False, timeout=_TIMEOUT) as client,
            client.stream(
                "GET",
                address,
                headers={"Host": host, "User-Agent": "Imboni-SystemCheck/1"},
                extensions=extensions,
            ) as response,
        ):
            tls = response.extensions["network_stream"].get_extra_info("ssl_object")
            ends = tls.getpeercert().get("notAfter") if tls else None
    except httpx.ConnectError as exc:
        wrong = "CERTIFICATE_VERIFY_FAILED" in str(exc)
        reason = "Its certificate isn't valid." if wrong else "It didn't accept the connection."
        return Look(host, reason)
    except (httpx.HTTPError, TimeoutError):
        return Look(host, "It didn't answer in time.")
    names = {code: name in response.headers for name, code in PROTECTIONS.items()}
    return Look(
        host,
        status=response.status_code,
        certificate_until=datetime.fromtimestamp(cert_time_to_seconds(ends), UTC) if ends else None,
        present=[name for name, there in names.items() if there],
        missing=[name for name, there in names.items() if not there],
    )
