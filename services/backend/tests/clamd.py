"""A stand-in for ClamAV's clamd, for tests only. It speaks the same protocol, but knows a single
virus: EICAR, the harmless text that every scanner agrees to find."""

import socketserver
import struct
import threading
from typing import Any

# In pieces, so that a scanner on a developer's computer leaves this file alone.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-" + b"TEST-FILE!$H+H*"


class FakeClamd(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.address = f"127.0.0.1:{self.server_address[1]}"
        self.version = "ClamAV 1.5.5/28210/Sun Dec 13 06:26:32 2026"
        # Said in place of the real answer.
        self.says: str | None = None
        self.seen: list[bytes] = []

    def start(self) -> None:
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Handler(socketserver.StreamRequestHandler):
    server: Any

    def handle(self) -> None:
        command = b""
        while not command.endswith(b"\0"):
            command += self.rfile.read(1)
        if command == b"zVERSION\0":
            answer = self.server.version
        else:
            content = b""
            while size := struct.unpack(">I", self.rfile.read(4))[0]:
                content += self.rfile.read(size)
            self.server.seen.append(content)
            answer = "stream: Eicar-Test-Signature FOUND" if EICAR in content else "stream: OK"
        self.wfile.write((self.server.says or answer).encode() + b"\0")
