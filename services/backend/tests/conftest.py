"""Tests run against a real local Supabase stack: real tokens, real RLS, no mocks.

Start it with `supabase start`. Every test uses new accounts, so runs do not collide.
"""

import asyncio
import base64
import hmac
import io
import os
import secrets
import struct
import time
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.rows import dict_row
from pydantic import SecretStr

from imboni.adapters.payments import FlutterwavePayments
from imboni.ai.providers import Providers
from imboni.core.config import EngineSettings, PlatformSettings, Settings
from imboni.engine import Engine
from imboni.main import create_app
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.vault import Vault
from imboni.platform.main import create_platform_app
from tests.outside import APPS
from tests.stand_in import Receiver, StandIn

SUPABASE_URL = os.environ.get("SUPABASE_URL", "http://127.0.0.1:54321")
ADMIN_DB_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
)
PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
# Not a secret: it only opens keys that tests make up.
ENCRYPTION_KEY = "bGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGw="
KEYS = {"anthropic": "test-anthropic", "openai": "test-openai", "google": "test-google"}
ROLE_PASSWORD = "local-only-password"
ROLE_NAMES = {
    "owner": "Company Owner/CEO",
    "administrator": "Company Administrator",
    "department_manager": "Department Manager",
    "supervisor": "Supervisor",
    "employee": "Employee",
    "read_only": "Read-only user",
}
PASSWORD = "correct-horse-battery"

if urlsplit(ADMIN_DB_URL).hostname not in {"127.0.0.1", "localhost"}:
    raise RuntimeError("Tests create data and only run against a local database")


@pytest.fixture(scope="session")
def admin_db() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Bypasses RLS. For arranging and inspecting only, never the thing under test."""
    with psycopg.connect(ADMIN_DB_URL, autocommit=True, row_factory=dict_row) as conn:
        yield conn


def role_url(role: str) -> str:
    parts = urlsplit(ADMIN_DB_URL)
    return urlunsplit(
        parts._replace(netloc=f"{role}:{ROLE_PASSWORD}@{parts.hostname}:{parts.port}")
    )


@pytest.fixture(scope="session")
def api_db_url() -> str:
    return role_url("imboni_api")


def api_settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        supabase_url=SUPABASE_URL,
        supabase_secret_key=SecretStr(SECRET_KEY),
        web_origin="http://127.0.0.1:3000",
        # All tests come from one address.
        rate_limit_address=1_000_000,
        rate_limit_refused=1_000_000,
        imboni_encryption_key=SecretStr(ENCRYPTION_KEY),
        # A developer's own keys must never be used by tests.
        imboni_anthropic_api_key=None,
        imboni_openai_api_key=None,
        imboni_google_api_key=None,
        imboni_ai_test_server=None,
        imboni_integration_test_server=None,
        imboni_virus_scanner=None,
        imboni_flutterwave_key=None,
        imboni_flutterwave_webhook_hash=None,
    )


def services_settings(url: str) -> dict[str, Any]:
    """Imboni's own app at every service but Microsoft, as if IET hadn't registered there yet."""
    found: dict[str, Any] = {"imboni_integration_test_server": f"{url}/outside"}
    for name, (client_id, secret) in APPS.items():
        if name != "microsoft":
            found[f"imboni_oauth_{name}_client_id"] = client_id
            found[f"imboni_oauth_{name}_client_secret"] = SecretStr(secret)
    return found


@pytest.fixture(scope="session")
def client(api_db_url: str) -> Iterator[TestClient]:
    with TestClient(create_app(api_settings(api_db_url))) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def platform_client() -> Iterator[TestClient]:
    settings = PlatformSettings(
        platform_database_url=role_url("imboni_platform"),
        supabase_url=SUPABASE_URL,
        admin_origin="http://127.0.0.1:3100",
        rate_limit_address=1_000_000,
        rate_limit_refused=1_000_000,
    )
    with TestClient(create_platform_app(settings)) as test_client:
        yield test_client


def png(width: int = 60, height: int = 40, kind: str = "PNG", **save: Any) -> bytes:
    """Red on the left half, blue on the right."""
    image = Image.new("RGB", (width, height), "red")
    image.paste("blue", (width // 2, 0, width, height))
    out = io.BytesIO()
    image.save(out, kind, **save)
    return out.getvalue()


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

    def role_id(self, key: str) -> str:
        """Accepts a default role's key or a custom role's name."""
        name = ROLE_NAMES.get(key, key)
        return next(str(r["id"]) for r in self.ws("GET", "/roles").json() if r["name"] == name)

    def add(self, path: str, **body: Any) -> Any:
        response = self.ws("POST", path, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def upload(self, name: str = "plan.txt", content: bytes = b"plan", **data: str) -> Any:
        return self.ws("POST", "/documents", files={"file": (name, content)}, data=data)

    def picture(self, agent_id: str, content: bytes | None = None, **crop: float) -> httpx.Response:
        files = {"file": ("me.png", png() if content is None else content)}
        return self.ws("PUT", f"/agents/{agent_id}/portrait", files=files, data=crop)

    def member_id_of(self, colleague: "Account") -> str:
        """For people who may not look up members themselves."""
        found = colleague.ws("GET", "/members", params={"q": self.email}).json()["items"]
        return str(found[0]["id"])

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
def join(sign_up: Callable[..., Account]) -> Callable[..., Account]:
    """A new person who joins the inviter's workspace through a real invitation."""

    def make(inviter: Account, role: str, department_id: str | None = None) -> Account:
        account = sign_up(f"{role.replace('_', ' ').title()} Person")
        invited = inviter.add(
            "/invitations",
            email=account.email,
            role_id=inviter.role_id(role),
            department_id=department_id,
        )
        token = invited["accept_url"].split("token=")[1]
        accepted = account.call("POST", "/v1/invitations/accept", json={"token": token})
        assert accepted.status_code == 200, accepted.text
        account.workspace = accepted.json()["workspace_id"]
        return account

    return make


def one_time_code(secret: str) -> str:
    """What an authenticator app shows for this secret now (RFC 6238)."""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), "sha1").digest()
    start = digest[-1] & 15
    number = struct.unpack(">I", digest[start : start + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06}"


def two_step(token: str) -> str:
    """Sets an authenticator app up, and returns the token of the confirmed sign-in."""

    def post(path: str, body: dict[str, str]) -> Any:
        headers = {"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {token}"}
        answer = httpx.post(f"{SUPABASE_URL}/auth/v1/factors{path}", headers=headers, json=body)
        answer.raise_for_status()
        return answer.json()

    factor = post("", {"factor_type": "totp", "friendly_name": "test"})
    try:
        challenge = post(f"/{factor['id']}/challenge", {})
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code < 500:
            raise
        # Seen once in CI: Supabase's own service failed here. Asking again only makes a new question.
        warnings.warn(f"The sign-in service failed once: {exc.response.text}", stacklevel=2)
        challenge = post(f"/{factor['id']}/challenge", {})
    code = one_time_code(factor["totp"]["secret"])
    body = {"challenge_id": challenge["id"], "code": code}
    return str(post(f"/{factor['id']}/verify", body)["access_token"])


@pytest.fixture
def staff(sign_up: Callable[..., Account], platform_client: TestClient, admin_db: Any) -> Account:
    """A platform administrator, talking to the platform API."""
    account = sign_up("Pia Platform")
    admin_db.execute("select app.grant_platform_administrator(%s)", (account.email,))
    return Account(platform_client, account.id, account.email, two_step(account.token))


@pytest.fixture
def stand_in(client: TestClient) -> Iterator[StandIn]:
    """The app, connected to the stand-in for every provider. Set .script to change answers."""
    server = StandIn()
    server.start()
    state = client.app.state  # type: ignore[attr-defined]
    before = state.ai, state.services, state.payments
    vault = Vault(ENCRYPTION_KEY)
    state.ai = AI(Providers(KEYS, server.url), vault)  # type: ignore[arg-type]
    settings = api_settings("").model_copy(update=services_settings(server.url))
    state.services = Services.from_settings(settings, vault)
    state.payments = FlutterwavePayments(
        "FLWSECK_TEST-x", server.payments.HASH, f"{server.url}/flutterwave"
    )
    yield server
    state.ai, state.services, state.payments = before
    server.server.shutdown()


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    """Stands in for every system outside that a workflow sends to."""
    server = Receiver()
    server.start()
    yield server
    server.server.shutdown()


@pytest.fixture
def engine(stand_in: StandIn, receiver: Receiver, admin_db: Any) -> Callable[..., int]:
    """Runs a real engine process's work until nothing is left. Returns how many pieces it did.
    Tests that use it share one queue, so mark them with the 'engine' group."""
    admin_db.execute(
        "update app.executions set status = 'failed', lease_token = null, finished_at = now()"
        " where finished_at is null"
    )
    admin_db.execute(
        "update app.initiatives set status = 'stopped', finished_at = now(), check_at = null"
        " where finished_at is null or check_at is not null"
    )
    admin_db.execute(
        "update app.documents set text_status = 'failed' where text_status = 'pending'"
    )
    admin_db.execute(
        "update app.knowledge_settings set meaning_provider = null"
        " where meaning_provider is not null"
    )
    admin_db.execute(
        "update app.workflow_runs set status = 'cancelled', finished_at = now(), check_at = null"
        " where finished_at is null"
    )
    admin_db.execute(
        "update app.workflow_starts set status = 'skipped', check_at = null"
        " where status = 'waiting'"
    )
    admin_db.execute("update app.workflows set status = 'inactive' where status = 'active'")
    # Companies of earlier tests aren't asked for their daily reports.
    admin_db.execute("update app.daily_report_settings set counts_from = now()")
    admin_db.execute("update app.weekly_report_settings set counts_from = now()")
    admin_db.execute("update app.report_rounds set check_at = null where check_at is not null")

    admin_db.execute("update app.information_settings set check_at = null")

    admin_db.execute("update app.schedules set check_at = null where check_at is not null")
    admin_db.execute("update app.schedule_runs set check_at = null where check_at is not null")
    admin_db.execute(
        "update app.notification_emails set status = 'skipped', check_at = null"
        " where check_at is not null"
    )

    def run(most: int = 50) -> int:
        if not stand_in.looks:
            admin_db.execute("update app.information_settings set enabled = false where enabled")
        # The hour for reports can strike while the tests run. Only a test that moved this date
        # back wants them, and no company of a test next to it.
        for kind in ("daily", "weekly"):
            admin_db.execute(
                f"update app.{kind}_report_settings set counts_from = now()"
                " where counts_from > now() - interval '1 hour'"
            )

        async def work() -> int:
            worker = make_engine(stand_in.url, receiver.url)
            done = 0
            async with worker.open():
                while await worker.read_once() or await worker.index_once():
                    pass
                await worker.housekeeping()
                while await worker.remove_file_once():
                    pass
                while done < most:
                    while await worker.plan_schedule_once() or await worker.run_schedule_once():
                        pass
                    while await worker.coordinate_once():
                        pass
                    while await worker.look_once():
                        pass
                    while await worker.start_workflow_once() or await worker.move_workflow_once():
                        pass
                    while await worker.report_once():
                        pass
                    while await worker.mail_once():
                        pass
                    if not await worker.work_once():
                        break
                    done += 1
            return done

        return asyncio.run(work())

    return run


def make_engine(
    url: str, outside: str = "http://127.0.0.1:9", scanner: str | None = None
) -> Engine:
    settings = api_settings(role_url("imboni_api")).model_dump()
    settings |= {
        "worker_database_url": role_url("imboni_worker"),
        "engine_retry_seconds": 0,
        "imboni_ai_test_server": url,
        "imboni_webhook_test_server": outside,
        "imboni_virus_scanner": scanner,
        **services_settings(url),
        **{f"imboni_{name}_api_key": SecretStr(key) for name, key in KEYS.items()},
    }
    return Engine(EngineSettings(**settings))
