"""Stands before every route of both APIs: limits, sizes, safe headers, one reference for each
request, and what the request took."""

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from imboni.core.logs import reference
from imboni.core.monitoring import Monitor

log = logging.getLogger("imboni.requests")
# The largest file is 20 MB, and a form around it needs a little more.
MAX_UPLOAD = 21 * 1024 * 1024
MAX_BODY = 2 * 1024 * 1024
_REMEMBERED = 20_000
_UNLIMITED = ("/health", "/ready", "/status")
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    # Answers are data. Nothing in them may run or be shown inside another page.
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
}


class Limiter:
    """So many a minute for each key. What isn't used builds up again, second by second.

    Counted in this process only: with several, the limit is that much higher."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._most, self._clock = per_minute, clock
        self._left: dict[str, tuple[float, float]] = {}

    def _now(self, key: str) -> float:
        left, at = self._left.get(key, (float(self._most), 0.0))
        return min(self._most, left + (self._clock() - at) * self._most / 60)

    def wait(self, key: str) -> int:
        """Seconds until there is room for one more. 0 if there is now."""
        left = self._now(key)
        return 0 if left >= 1 else int((1 - left) * 60 / self._most) + 1

    def use(self, key: str) -> None:
        if len(self._left) >= _REMEMBERED and key not in self._left:
            # Whoever has all of it back needs no entry. If none has, the oldest half goes.
            kept = {k: v for k, v in self._left.items() if self._now(k) < self._most}
            self._left = dict(list(kept.items())[-_REMEMBERED // 2 :])
        self._left[key] = (self._now(key) - 1, self._clock())


@dataclass(frozen=True)
class Limits:
    # Requests a minute for one sign-in, and for everyone behind one address.
    each_sign_in: int
    each_address: int
    # Refused sign-ins a minute from one address: someone may be guessing.
    refused: int
    # The header in which the host in front gives the visitor's address. Only name one that the
    # host always writes itself, or visitors could choose their own.
    address_header: str = ""


class Guard:
    def __init__(self, app: ASGIApp, limits: Limits, monitor: Callable[[], Monitor | None]) -> None:
        self._app, self._limits, self._monitor = app, limits, monitor
        self._sign_ins = Limiter(limits.each_sign_in)
        self._addresses = Limiter(limits.each_address)
        self._refused = Limiter(limits.refused)

    def _address(self, scope: Scope, headers: Headers) -> str:
        if self._limits.address_header and (given := headers.get(self._limits.address_header)):
            return given.strip()[:64]
        return scope["client"][0] if scope.get("client") else ""

    def _wait(self, address: str, sign_in: str) -> int:
        """Counts this request, unless it is one too many. Then: how long to wait."""
        wait = max(self._refused.wait(address), self._addresses.wait(address))
        if sign_in:
            wait = max(wait, self._sign_ins.wait(sign_in))
        if not wait:
            self._addresses.use(address)
            if sign_in:
                self._sign_ins.use(sign_in)
        return wait

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = time.perf_counter()
        headers = Headers(scope=scope)
        name = uuid.uuid4().hex[:12]
        token = reference.set(name)
        status = 0
        too_large = False
        size = 0
        is_form = headers.get("content-type", "").startswith("multipart/form-data")
        most = MAX_UPLOAD if is_form else MAX_BODY

        async def measured() -> Message:
            nonlocal size, too_large
            message = await receive()
            size += len(message.get("body", b""))
            if size > most:
                # Whoever reads the body stops here. The answer comes from below.
                too_large = True
                return {"type": "http.disconnect"}
            return message

        async def answer(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                if too_large:
                    return
                status = message["status"]
                added = MutableHeaders(scope=message)
                added["X-Request-ID"] = name
                for key, value in _HEADERS.items():
                    added.setdefault(key, value)
                added.setdefault("Cache-Control", "no-store")
            elif too_large and not status:
                return
            await send(message)

        async def refuse(code: int, kind: str, text: str, wait: int = 0) -> None:
            body = json.dumps({"error": {"code": kind, "message": text}}).encode()
            found = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
            if wait:
                found.append((b"retry-after", str(wait).encode()))
            await answer({"type": "http.response.start", "status": code, "headers": found})
            await answer({"type": "http.response.body", "body": body})

        async def refuse_size() -> None:
            nonlocal too_large
            too_large = False
            await refuse(413, "too_large", "This is too large to send.")

        try:
            address = self._address(scope, headers)
            credentials = headers.get("authorization", "")
            sign_in = hashlib.sha256(credentials.encode()).hexdigest() if credentials else ""
            free = scope["path"] in _UNLIMITED
            announced = headers.get("content-length", "0")
            if not free and (wait := self._wait(address, sign_in)):
                await refuse(
                    429,
                    "too_many_requests",
                    "Too many requests. Wait a moment and try again.",
                    wait,
                )
            elif announced.isdigit() and int(announced) > most:
                await refuse_size()
            else:
                await self._app(scope, measured, answer)
                if too_large and not status:
                    await refuse_size()
            if status == 401:
                self._refused.use(address)
        except Exception as exc:
            if too_large and not status:
                await refuse_size()
            else:
                self.note(scope, exc)
                log.exception("unexpected error")
                if status:
                    raise
                await refuse(500, "internal_error", "Something went wrong. Nothing was saved.")
        finally:
            took = time.perf_counter() - started
            if scope["path"] not in _UNLIMITED and (monitor := self._monitor()):
                monitor.answered(status or 499, took)
                log.info(
                    "%s %s %s",
                    scope["method"],
                    _route(scope),
                    status or "gone",
                    extra={"fields": {"status": status, "ms": round(took * 1000)}},
                )
            reference.reset(token)

    def note(self, scope: Scope, exc: BaseException) -> None:
        if monitor := self._monitor():
            place = f"{scope['method']} {_route(scope)}"
            monitor.failed(place, type(exc).__name__, reference.get())


def _route(scope: Scope) -> str:
    """The pattern, not the address: an address can hold the id of a company or person."""
    return str(getattr(scope.get("route"), "path", "") or "unknown address")
