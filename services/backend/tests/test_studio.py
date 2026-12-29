"""Preview, writing help and test conversations.

No real AI provider is called here. A stand-in server on this machine answers with fixed
text, to check what we send, what we record and how failures are handled.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from imboni.ai.providers import Anthropic
from tests.test_workforce import NEW, READY
from tests.test_workspace import code

DRAFT = {
    "biography": "Helps.",
    "job_description": "Does analysis.",
    "responsibilities": ["Analyse"],
    "skills": ["Maths"],
    "system_instructions": "Check.",
}


@pytest.fixture
def provider(client):
    """The app, connected to the stand-in. Set .reply or .http_status to change the answer."""
    state = type("State", (), {"text": "Hello.", "stop": "end_turn", "http_status": 200})()
    state.requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state.requests.append((self.headers, body))
            answer = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [{"type": "text", "text": state.text}],
                "stop_reason": state.stop,
                "stop_sequence": None,
                "usage": {"input_tokens": 12, "output_tokens": 3},
            }
            if state.http_status != 200:
                answer = {"type": "error", "error": {"type": "x", "message": "account secret"}}
            content = json.dumps(answer).encode()
            self.send_response(state.http_status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before = client.app.state.anthropic
    client.app.state.anthropic = Anthropic("test-key", f"http://127.0.0.1:{server.server_port}")
    yield state
    client.app.state.anthropic = before
    server.shutdown()


def ask(account, **profile):
    body = {"profile": {**READY, **profile}, "message": "Who are you?"}
    return account.ws("POST", "/agent-studio/test", json=body)


def used(admin_db, account):
    return admin_db.execute(
        "select purpose, status, input_tokens, output_tokens from app.ai_requests"
        " where tenant_id = %s",
        (account.workspace,),
    ).fetchall()


def test_without_a_key_the_product_says_so(owner, admin_db):
    catalogue = owner.ws("GET", "/agent-studio").json()
    assert {p["code"]: p["status"] for p in catalogue["providers"]} == {
        "anthropic": "awaiting_credentials",
        "openai": "unavailable",
        "google": "unavailable",
    }
    assert catalogue["writing_help"] == "awaiting_credentials"
    assert catalogue["portrait_generation"] == "unavailable"
    assert {t["status"] for t in catalogue["tools"]} == {"unavailable"}
    assert code(ask(owner)) == (503, "ai_awaiting_credentials")
    draft = owner.ws("POST", "/agent-studio/draft", json={"job_title": "Analyst"})
    assert code(draft) == (503, "ai_awaiting_credentials")
    assert used(admin_db, owner) == []


def test_preview_shows_the_real_instructions(owner):
    department = owner.add("/departments", name="Careful", max_autonomy="advisory")
    profile = {**READY, "department_id": department["id"], "autonomy": "controlled_autonomous"}
    preview = owner.ws("POST", "/agent-studio/preview", json=profile).json()
    for part in ("Nia, Analyst in Careful at Acme", "Check every figure.", "You give advice."):
        assert part in preview["instructions"]
    assert (preview["missing"], preview["limits"]["autonomy"]) == ([], "advisory")
    assert len(owner.ws("POST", "/agent-studio/preview", json=NEW).json()["missing"]) == 4


def test_a_test_conversation_sends_the_profile_and_records_usage(owner, provider, admin_db):
    answer = ask(owner, effort="low").json()
    assert answer == {"answer": "Hello.", "model": "claude-opus-5-6"}
    headers, body = provider.requests[0]
    assert headers["Authorization"] == "Bearer test-key"
    assert "Check every figure." in body["system"]
    assert "This is a test conversation" in body["system"]
    assert (body["output_config"], body["fallbacks"]) == ({"effort": "low"}, "default")
    assert "tools" not in body
    assert used(admin_db, owner) == [
        {
            "purpose": "profile_test",
            "status": "succeeded",
            "input_tokens": 12,
            "output_tokens": 3,
        }
    ]


def test_a_draft_is_returned_and_never_saved(owner, provider):
    provider.text = json.dumps({**DRAFT, "skills": ["x" * 200, " "]})
    body = {"job_title": "Analyst", "brief": "Weekly figures"}
    draft = owner.ws("POST", "/agent-studio/draft", json=body).json()
    assert draft == {**DRAFT, "skills": ["x" * 80]}
    assert "Weekly figures" in provider.requests[0][1]["messages"][0]["content"]
    assert owner.ws("GET", "/agents").json()["total"] == 0


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"stop": "refusal"}, (422, "ai_declined")),
        ({"stop": "max_tokens"}, (422, "ai_answer_too_long")),
        ({"text": ""}, (503, "ai_unavailable")),
        ({"http_status": 401}, (503, "ai_credentials_rejected")),
        ({"http_status": 400}, (503, "ai_unavailable")),
    ],
)
def test_failures_are_reported_and_counted(owner, provider, admin_db, change, expected):
    for name, value in change.items():
        setattr(provider, name, value)
    response = ask(owner)
    assert code(response) == expected
    assert "account secret" not in response.text
    assert [u["status"] for u in used(admin_db, owner)] == ["failed"]


def test_a_draft_in_the_wrong_shape_is_an_error(owner, provider):
    provider.text = "not json"
    response = owner.ws("POST", "/agent-studio/draft", json={"job_title": "Analyst"})
    assert code(response) == (503, "ai_unavailable")


def test_other_providers_are_not_pretended(owner, provider):
    assert code(ask(owner, model_provider="openai", model="gpt-x")) == (
        409,
        "ai_provider_unavailable",
    )
    assert provider.requests == []


def test_the_daily_limit_is_enforced(owner, provider, admin_db):
    admin_db.execute(
        "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by)"
        " select %s, 'profile_test', 'anthropic', 'x', %s from generate_series(1, 100)",
        (owner.workspace, owner.id),
    )
    assert code(ask(owner)) == (429, "ai_limit_reached")
    assert provider.requests == []
