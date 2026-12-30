"""Preview, writing help and test conversations.

No real AI provider is called here. A stand-in server on this machine answers with fixed
text, to check what we send, what we record and how failures are handled.
"""

import json

import pytest

from tests.stand_in import Say
from tests.test_workforce import NEW, READY
from tests.test_workspace import code

DRAFT = {
    "biography": "Helps.",
    "job_description": "Does analysis.",
    "responsibilities": ["Analyse"],
    "skills": ["Maths"],
    "system_instructions": "Check.",
}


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
        "openai": "awaiting_credentials",
        "google": "awaiting_credentials",
    }
    assert catalogue["writing_help"] == "awaiting_credentials"
    assert catalogue["portrait_generation"] == "awaiting_credentials"
    tools = {t["code"]: t["status"] for t in catalogue["tools"]}
    assert (tools["documents.search"], tools["email.send"]) == ("implemented", "unavailable")
    assert code(ask(owner)) == (503, "ai_awaiting_credentials")
    draft = owner.ws("POST", "/agent-studio/draft", json={"job_title": "Analyst"})
    assert code(draft) == (503, "ai_awaiting_credentials")
    assert used(admin_db, owner) == []


def test_preview_shows_the_real_instructions(owner):
    department = owner.add("/departments", name="Careful", max_autonomy="advisory")
    profile = {**READY, "department_id": department["id"], "autonomy": "controlled_autonomous"}
    preview = owner.ws("POST", "/agent-studio/preview", json=profile).json()
    for part in (
        "Nia, Analyst in Careful at Acme",
        "Check every figure.",
        "You advise and propose.",
    ):
        assert part in preview["instructions"]
    assert (preview["missing"], preview["limits"]["autonomy"]) == ([], "advisory")
    assert len(owner.ws("POST", "/agent-studio/preview", json=NEW).json()["missing"]) == 3


def test_a_test_conversation_sends_the_profile_and_records_usage(owner, stand_in, admin_db):
    answer = ask(owner, model_provider="anthropic", model="claude-opus-5-6", effort="low").json()
    expected = {"answer": "This is a simulated answer.", "model": "claude-opus-5-6"}
    assert answer == {**expected, "simulated": True, "steps": []}
    headers, body = stand_in.requests[0].headers, stand_in.requests[0].body
    assert headers["Authorization"] == "Bearer test-anthropic"
    assert "Check every figure." in body["system"]
    assert "This is a test conversation" in body["system"]
    assert (body["output_config"], body["fallbacks"]) == ({"effort": "low"}, "default")
    assert "tools" not in body
    assert used(admin_db, owner) == [
        {
            "purpose": "profile_test",
            "status": "succeeded",
            "input_tokens": 1200,
            "output_tokens": 300,
        }
    ]


def test_a_draft_is_returned_and_never_saved(owner, stand_in):
    text = json.dumps({**DRAFT, "skills": ["x" * 200, " "]})
    stand_in.script = lambda _: Say(text)
    body = {"job_title": "Analyst", "brief": "Weekly figures"}
    draft = owner.ws("POST", "/agent-studio/draft", json=body).json()
    assert draft == {**DRAFT, "skills": ["x" * 80]}
    assert "Weekly figures" in stand_in.requests[0].prompt
    assert owner.ws("GET", "/agents").json()["total"] == 0


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"stop": "refusal"}, (422, "ai_declined")),
        ({"stop": "max_tokens"}, (422, "ai_answer_too_long")),
        ({"text": ""}, (503, "ai_unavailable")),
        ({"status": 401}, (503, "ai_credentials_rejected")),
        ({"status": 400}, (503, "ai_unavailable")),
    ],
)
def test_failures_are_reported_and_counted(owner, stand_in, admin_db, change, expected):
    stand_in.script = lambda _: Say(**{"text": "Hello.", **change})
    response = ask(owner)
    assert code(response) == expected
    assert "account secret" not in response.text
    assert {u["status"] for u in used(admin_db, owner)} == {"failed"}


def test_a_draft_in_the_wrong_shape_is_an_error(owner, stand_in):
    stand_in.script = lambda _: Say("not json")
    response = owner.ws("POST", "/agent-studio/draft", json={"job_title": "Analyst"})
    assert code(response) == (503, "ai_unavailable")


def test_only_listed_models_are_accepted(owner, stand_in):
    unknown = ask(owner, model_provider="openai", model="gpt-x")
    mismatch = ask(owner, model_provider="openai", model="claude-opus-5-6")
    assert code(unknown) == code(mismatch) == (422, "invalid_model")
    assert stand_in.requests == []


def test_the_daily_limit_is_enforced(owner, stand_in, admin_db):
    admin_db.execute(
        "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by)"
        " select %s, 'profile_test', 'anthropic', 'x', %s from generate_series(1, 100)",
        (owner.workspace, owner.id),
    )
    assert code(ask(owner)) == (429, "ai_limit_reached")
    assert stand_in.requests == []
