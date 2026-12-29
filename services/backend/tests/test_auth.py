import base64
import hmac
import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from tests.conftest import SUPABASE_URL


def me(client, token):
    return client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def claims(owner, **changes):
    return {**jwt.decode(owner.token, options={"verify_signature": False}), **changes}


def test_requires_a_token(client):
    response = client.get("/v1/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_accepts_a_real_supabase_token(owner):
    body = owner.call("GET", "/v1/me").json()
    assert body["email"] == owner.email
    assert [(w["id"], w["role"]) for w in body["workspaces"]] == [(owner.workspace, "owner")]


def test_rejects_forged_tokens(client, owner):
    kid = jwt.get_unverified_header(owner.token)["kid"]
    headers = {"kid": kid}
    wrong_key = jwt.encode(claims(owner), ec.generate_private_key(ec.SECP256R1()), "ES256", headers)
    unsigned = jwt.encode(claims(owner), None, "none", headers)
    jwk = httpx.get(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json").json()["keys"][0]
    # PyJWT refuses to build this classic attack, so sign it by hand.
    signed_part = ".".join(
        b64(json.dumps(part).encode())
        for part in ({"alg": "HS256", "typ": "JWT", "kid": kid}, claims(owner))
    )
    digest = hmac.new(json.dumps(jwk).encode(), signed_part.encode(), "sha256").digest()
    public_as_secret = f"{signed_part}.{b64(digest)}"
    head, _, signature = owner.token.split(".")
    payload = json.dumps(claims(owner, exp=int(time.time()) + 999_999)).encode()
    altered = f"{head}.{b64(payload)}.{signature}"
    for token in (wrong_key, unsigned, public_as_secret, altered, "nonsense"):
        assert me(client, token).status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        {"exp": 1},
        {"aud": "other"},
        {"iss": "https://other"},
        {"role": "service_role"},
        {"is_anonymous": True},
    ],
)
def test_rejects_wrong_claims_even_when_signed(owner, change):
    """Uses a verifier with our own key, because only Supabase holds the real one."""
    from types import SimpleNamespace

    from imboni.core.errors import AppError
    from imboni.core.security import TokenVerifier

    key = ec.generate_private_key(ec.SECP256R1())
    issuer = f"{SUPABASE_URL}/auth/v1"
    verifier = TokenVerifier(issuer)
    verifier._keys = SimpleNamespace(  # type: ignore[assignment]
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())
    )
    assert str(verifier.verify(jwt.encode(claims(owner), key, "ES256")).user_id) == owner.id
    with pytest.raises(AppError) as caught:
        verifier.verify(jwt.encode(claims(owner, **change), key, "ES256"))
    assert caught.value.status == 401


def test_refuses_to_start_with_a_role_that_bypasses_rls():
    from fastapi.testclient import TestClient

    from imboni.core.config import Settings
    from imboni.main import create_app
    from tests.conftest import ADMIN_DB_URL

    app = create_app(Settings(database_url=ADMIN_DB_URL, supabase_url=SUPABASE_URL, web_origin="x"))
    with pytest.raises(RuntimeError, match="cannot bypass row level security"), TestClient(app):
        pass
