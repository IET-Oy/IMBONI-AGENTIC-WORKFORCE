"""Tests run against a real local Supabase stack: real tokens, real RLS, no mocks.

Start it with `supabase start`. Every test uses new accounts, so runs do not collide.
"""

import os
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from imboni.core.config import Settings
from imboni.main import create_app

SUPABASE_URL = os.environ.get("SUPABASE_URL", "http://127.0.0.1:54321")
ADMIN_DB_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
)
PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
API_ROLE_PASSWORD = "local-only-password"
PASSWORD = "correct-horse-battery"

if urlsplit(ADMIN_DB_URL).hostname not in {"127.0.0.1", "localhost"}:
    raise RuntimeError("Tests create data and only run against a local database")


@pytest.fixture(scope="session")
def admin_db() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Bypasses RLS. For arranging and inspecting only, never the thing under test."""
    with psycopg.connect(ADMIN_DB_URL, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(
            sql.SQL("alter role imboni_api password {}").format(sql.Literal(API_ROLE_PASSWORD))
        )
        yield conn


@pytest.fixture(scope="session")
def api_db_url(admin_db: object) -> str:
    parts = urlsplit(ADMIN_DB_URL)
    netloc = f"imboni_api:{API_ROLE_PASSWORD}@{parts.hostname}:{parts.port}"
    return urlunsplit(parts._replace(netloc=netloc))


@pytest.fixture(scope="session")
def client(api_db_url: str) -> Iterator[TestClient]:
    settings = Settings(
        database_url=api_db_url, supabase_url=SUPABASE_URL, web_origin="http://127.0.0.1:3000"
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@dataclass
class Account:
    client: TestClient
    id: str
    email: str
    token: str
    workspace: str = ""
    _headers: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self._headers = {"Authorization": f"Bearer {self.token}"}

    def call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self.client.request(method, path, headers=self._headers, **kwargs)

    def ws(self, method: str, path: str = "", *, of: str = "", **kwargs: Any) -> httpx.Response:
        return self.call(method, f"/v1/workspaces/{of or self.workspace}{path}", **kwargs)

    def create_workspace(self, name: str = "Acme") -> str:
        body = {"name": name, "country": "KE", "currency": "KES", "timezone": "Africa/Nairobi"}
        response = self.call("POST", "/v1/workspaces", json=body)
        assert response.status_code == 201, response.text
        self.workspace = response.json()["workspace_id"]
        return self.workspace

    def member_id(self) -> str:
        items = self.ws("GET", "/members", params={"q": self.email}).json()["items"]
        return str(items[0]["id"])


@pytest.fixture(scope="session")
def sign_up(client: TestClient) -> Callable[..., Account]:
    def make(name: str = "Test Person") -> Account:
        email = f"{secrets.token_hex(8)}@example.com"
        created = httpx.post(
            f"{SUPABASE_URL}/auth/v1/admin/users",
            headers={"apikey": SECRET_KEY, "Authorization": f"Bearer {SECRET_KEY}"},
            json={
                "email": email,
                "password": PASSWORD,
                "email_confirm": True,
                "user_metadata": {"full_name": name},
            },
        )
        created.raise_for_status()
        signed_in = httpx.post(
            f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
            headers={"apikey": PUBLISHABLE_KEY},
            json={"email": email, "password": PASSWORD},
        )
        signed_in.raise_for_status()
        return Account(client, created.json()["id"], email, signed_in.json()["access_token"])

    return make


@pytest.fixture
def owner(sign_up: Callable[..., Account]) -> Account:
    account = sign_up("Olive Owner")
    account.create_workspace()
    return account


@pytest.fixture
def join(sign_up: Callable[..., Account]) -> Callable[[Account, str], Account]:
    """A new person who joins the inviter's workspace through a real invitation."""

    def make(inviter: Account, role: str) -> Account:
        account = sign_up(f"{role.title()} Person")
        invited = inviter.ws("POST", "/invitations", json={"email": account.email, "role": role})
        assert invited.status_code == 201, invited.text
        token = invited.json()["accept_url"].split("token=")[1]
        accepted = account.call("POST", "/v1/invitations/accept", json={"token": token})
        assert accepted.status_code == 200, accepted.text
        account.workspace = accepted.json()["workspace_id"]
        return account

    return make
