"""Virus scanning by ClamAV, over the network protocol of its clamd program.

The connection has no password or encryption, so clamd may only be reachable in the private
network of the servers."""

import asyncio
import logging
import struct
from contextlib import suppress
from datetime import UTC, datetime

from imboni.core.errors import AppError

log = logging.getLogger("imboni")
SECONDS = 60
_PIECE = 256 * 1024


class Scanner:
    def __init__(self, address: str) -> None:
        host, _, port = address.rpartition(":")
        if not host or not port.isdigit():
            raise ValueError("The address of the virus scanner has to look like host:3310")
        self._host, self._port = host, int(port)

    async def _ask(self, command: bytes, content: bytes | None = None) -> str:
        try:
            async with asyncio.timeout(SECONDS):
                reader, writer = await asyncio.open_connection(self._host, self._port)
                try:
                    writer.write(b"z" + command + b"\0")
                    if content is not None:
                        # clamd stops listening once it knows enough. Its answer is there anyway.
                        with suppress(ConnectionError):
                            for start in range(0, len(content), _PIECE):
                                piece = content[start : start + _PIECE]
                                writer.write(struct.pack(">I", len(piece)) + piece)
                                await writer.drain()
                            writer.write(struct.pack(">I", 0))
                            await writer.drain()
                    answer = await reader.read(4096)
                finally:
                    writer.close()
        except (OSError, TimeoutError) as exc:
            log.error("cannot reach the virus scanner", exc_info=exc)
            raise _unavailable() from exc
        return answer.rstrip(b"\0\n").decode("utf-8", "replace")

    async def find_virus(self, content: bytes) -> str | None:
        """The name of what was found, or None for a clean file. Anything but a clear answer
        is an error: a file is never called clean because the scanner had a problem."""
        answer = await self._ask(b"INSTREAM", content)
        if answer == "stream: OK":
            return None
        if answer.startswith("stream: ") and answer.endswith(" FOUND"):
            return answer.removeprefix("stream: ").removesuffix(" FOUND")[:200] or "unnamed"
        log.error("the virus scanner answered: %s", answer[:200])
        raise _unavailable()

    async def list_age_days(self) -> int:
        """How old its list of known viruses is. A new one comes out nearly every day."""
        answer = await self._ask(b"VERSION")  # ClamAV 1.5.5/28210/Sun Dec 13 06:26:32 2026
        try:
            made = datetime.strptime(answer.split("/")[2], "%a %b %d %H:%M:%S %Y")
        except (IndexError, ValueError):
            log.error("the virus scanner has no list: %s", answer[:200])
            raise _unavailable() from None
        return max(0, (datetime.now(UTC) - made.replace(tzinfo=UTC)).days)


def _unavailable() -> AppError:
    return AppError(
        503,
        "virus_check_unavailable",
        "Files can't be checked for viruses at the moment. Try again in a few minutes.",
    )
