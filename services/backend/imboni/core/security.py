"""Verifies Supabase access tokens against the project's published signing keys."""

import logging
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from imboni.core.errors import AppError

log = logging.getLogger("imboni")
_bearer = HTTPBearer(auto_error=False, description="Supabase access token")

# Asymmetric only: accepting HS256 here would let a public key be used as a secret.
ALGORITHMS = ["ES256", "RS256", "EdDSA"]


@dataclass(frozen=True)
class Identity:
    user_id: UUID


class TokenVerifier:
    def __init__(self, issuer: str) -> None:
        self._issuer = issuer
        self._keys = jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5)

    def verify(self, token: str) -> Identity:
        try:
            key = self._keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                audience="authenticated",
                issuer=self._issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
            if claims.get("role") != "authenticated" or claims.get("is_anonymous"):
                raise jwt.InvalidTokenError("not a signed-in user")
            return Identity(user_id=UUID(claims["sub"]))
        except jwt.PyJWKClientConnectionError as exc:
            log.error("cannot reach the auth service", exc_info=exc)
            raise AppError(503, "auth_unavailable", "Sign-in is temporarily unavailable.") from exc
        except (jwt.PyJWTError, ValueError) as exc:
            raise AppError(401, "not_authenticated", "Sign in to continue.") from exc


async def get_identity(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Identity:
    if credentials is None:
        raise AppError(401, "not_authenticated", "Sign in to continue.")
    verifier: TokenVerifier = request.app.state.verifier
    return await run_in_threadpool(verifier.verify, credentials.credentials)


CurrentIdentity = Annotated[Identity, Depends(get_identity)]
