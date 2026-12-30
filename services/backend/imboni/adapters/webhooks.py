"""Sends JSON to an address outside Imboni.

HTTPS only, and only to public addresses. The name is looked up once and that exact address is
used, so a name can't point somewhere else between the check and the request."""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import socket
import time
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

TIMEOUT = 15
_LONGEST_ANSWER = 20_000


@dataclass(frozen=True)
class Target:
    url: str
    signing_key: str


@dataclass(frozen=True)
class Delivery:
    # refused: not reached, or the receiver said no. unknown: it may have arrived.
    outcome: Literal["delivered", "refused", "unknown"]
    message: str = ""
    status: int = 0
    answer: str = ""

    @property
    def worth_repeating(self) -> bool:
        """The receiver was not reached, or was too busy to look at it."""
        return self.outcome == "refused" and self.status in (0, 429, 503)


class BadAddress(Exception):
    pass


def host_of(url: str) -> str:
    """Checks the form of an address. Where the name leads is checked at every request."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError as exc:
        raise BadAddress("This isn't a web address.") from exc
    if parts.scheme != "https" or not host:
        raise BadAddress("Use an address that starts with https://")
    if parts.username or parts.password:
        raise BadAddress("Leave the user name and password out of the address.")
    if port not in (None, 443):
        raise BadAddress("Use the normal port for https.")
    if "." not in host or host.endswith((".local", ".internal", ".localhost")):
        raise BadAddress("Use a public address.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        return host
    raise BadAddress(f"Use a name, not {literal}.")


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        # 64:ff9b::/96 leads to an IPv4 address as well.
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast


async def _find(host: str) -> str:
    try:
        async with asyncio.timeout(5):
            found = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, TimeoutError) as exc:
        raise BadAddress(f"{host} can't be found.") from exc
    addresses = [str(entry[4][0]) for entry in found]
    if not addresses or not all(map(is_public, addresses)):
        raise BadAddress(f"{host} doesn't lead to a public address.")
    return addresses[0]


async def locate(url: str, test_server: str | None) -> tuple[str, str, dict[str, str]]:
    """The host, the address to really send to, and what httpx needs to check the certificate."""
    host = host_of(url)
    parts = urlsplit(url)
    path = parts.path or "/"
    path += f"?{parts.query}" if parts.query else ""
    if test_server:
        return host, test_server.rstrip("/") + path, {}
    address = await _find(host)
    shown = f"[{address}]" if ":" in address else address
    # The certificate is still checked against the name.
    return host, f"https://{shown}{path}", {"sni_hostname": host}


class Webhooks:
    def __init__(self, test_server: str | None = None) -> None:
        # For tests on this machine only: everything goes there instead.
        self.test_server = test_server

    @property
    def simulated(self) -> bool:
        return self.test_server is not None

    async def send(self, target: Target, key: str, payload: dict[str, Any]) -> Delivery:
        """The key is the same each time one step is sent, so a receiver can leave out repeats."""
        body = json.dumps(payload, ensure_ascii=False).encode()
        stamp = str(int(time.time()))
        signature = hmac.new(
            target.signing_key.encode(), stamp.encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Imboni-Workflows/1",
            "Idempotency-Key": key,
            "X-Imboni-Signature": f"t={stamp},v1={signature}",
        }
        try:
            host, url, extensions = await locate(target.url, self.test_server)
        except BadAddress as exc:
            return Delivery("refused", str(exc))
        try:
            async with (
                asyncio.timeout(TIMEOUT * 2),
                # No proxies or keys from the environment, and no following to other addresses.
                httpx.AsyncClient(trust_env=False, timeout=TIMEOUT) as client,
                client.stream(
                    "POST",
                    url,
                    content=body,
                    headers={**headers, "Host": host},
                    extensions=extensions,
                ) as response,
            ):
                answer = b""
                async for chunk in response.aiter_bytes():
                    answer += chunk
                    if len(answer) > _LONGEST_ANSWER:
                        break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return Delivery("refused", f"{host} didn't accept the connection.")
        except (httpx.HTTPError, TimeoutError):
            return Delivery("unknown", f"{host} didn't answer, so it may or may not have arrived.")
        text = answer[:_LONGEST_ANSWER].decode(errors="replace").replace("\x00", "")
        if response.is_success:
            return Delivery("delivered", status=response.status_code, answer=text)
        return Delivery(
            "refused", f"{host} answered with code {response.status_code}.", response.status_code
        )
