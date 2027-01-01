"""Asks other services for information, over the same guarded path as webhooks."""

import asyncio
import json
from typing import Any, Literal
from urllib.parse import urlencode

import httpx

from imboni.adapters.webhooks import BadAddress, locate

TIMEOUT = 15
_LONGEST = 5_000_000
Reason = Literal["rejected", "not_allowed", "missing", "busy", "unreachable", "unexpected"]
_MESSAGES: dict[Reason, str] = {
    "rejected": "{host} no longer accepts the saved sign-in.",
    "not_allowed": "{host} doesn't allow this for the connected account.",
    "missing": "{host} didn't find this.",
    "busy": "{host} is limiting requests right now. Try again later.",
    "unreachable": "{host} couldn't be reached.",
    "unexpected": "{host} gave an answer that wasn't expected.",
}
_STATUS: dict[int, Reason] = {401: "rejected", 403: "not_allowed", 404: "missing", 429: "busy"}


class OutsideError(Exception):
    """Holds none of the service's own words: those can describe the account or repeat a key."""

    def __init__(self, reason: Reason, host: str, *, maybe_done: bool = False) -> None:
        super().__init__(_MESSAGES[reason].format(host=host))
        self.reason = reason
        # The service may have done what was asked, although it didn't say so.
        self.maybe_done = maybe_done


class Outside:
    def __init__(self, test_server: str | None = None) -> None:
        # For tests on this machine only: everything goes there instead.
        self.test_server = test_server

    @property
    def simulated(self) -> bool:
        return self.test_server is not None

    async def call(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        query: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        form: dict[str, str] | None = None,
        body: Any = None,
    ) -> Any:
        """The answer as JSON. Never follows a redirect: it could carry a key somewhere else."""
        if query:
            url += ("&" if "?" in url else "?") + urlencode(query)
        sent = {"Accept": "application/json", "User-Agent": "Imboni-Integrations/1"}
        content: bytes | None = None
        if form is not None:
            content = urlencode(form).encode()
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            content = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        try:
            host, address, extensions = await locate(url, self.test_server)
        except BadAddress as exc:
            raise OutsideError("unreachable", "The service") from exc
        try:
            async with (
                asyncio.timeout(TIMEOUT * 2),
                # No proxies or keys from the environment.
                httpx.AsyncClient(trust_env=False, timeout=TIMEOUT) as client,
                client.stream(
                    method,
                    address,
                    content=content,
                    headers={**sent, **(headers or {}), "Host": host},
                    extensions=extensions,
                ) as response,
            ):
                answer = b""
                async for chunk in response.aiter_bytes():
                    answer += chunk
                    if len(answer) > _LONGEST:
                        raise OutsideError("unexpected", host, maybe_done=True)
        except (httpx.HTTPError, TimeoutError) as exc:
            never = isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)
            raise OutsideError("unreachable", host, maybe_done=not never) from exc
        if response.status_code >= 500:
            raise OutsideError("unreachable", host, maybe_done=True)
        if not response.is_success:
            raise OutsideError(_STATUS.get(response.status_code, "unexpected"), host)
        try:
            return json.loads(answer) if answer else {}
        except ValueError as exc:
            raise OutsideError("unexpected", host, maybe_done=True) from exc
