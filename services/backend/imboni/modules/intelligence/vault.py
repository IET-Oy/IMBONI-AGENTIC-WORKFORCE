"""Encrypts provider keys. The key that opens them is a server setting, never in the database."""

import base64
import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from imboni.core.errors import AppError

_NONCE = 12


class Vault:
    def __init__(self, key: str | None) -> None:
        self._cipher = None
        if key:
            raw = base64.b64decode(key, validate=True)
            if len(raw) != 32:
                raise RuntimeError("IMBONI_ENCRYPTION_KEY must be 32 random bytes in base64")
            self._cipher = AESGCM(raw)

    @property
    def ready(self) -> bool:
        return self._cipher is not None

    def _open(self) -> AESGCM:
        if self._cipher is None:
            raise AppError(
                503,
                "key_storage_unavailable",
                "This server can't store keys safely yet. It needs an encryption key.",
            )
        return self._cipher

    def encrypt(self, tenant_id: UUID, provider: str, secret: str) -> bytes:
        nonce = os.urandom(_NONCE)
        return nonce + self._open().encrypt(nonce, secret.encode(), _bound(tenant_id, provider))

    def decrypt(self, tenant_id: UUID, provider: str, stored: bytes) -> str:
        try:
            plain = self._open().decrypt(
                stored[:_NONCE], stored[_NONCE:], _bound(tenant_id, provider)
            )
        except InvalidTag as exc:
            raise AppError(
                503, "ai_credentials_rejected", "The saved AI key can't be read. Enter it again."
            ) from exc
        return plain.decode()


def _bound(tenant_id: UUID, provider: str) -> bytes:
    # A key copied to another company's row can't be opened there.
    return f"{tenant_id}:{provider}".encode()
