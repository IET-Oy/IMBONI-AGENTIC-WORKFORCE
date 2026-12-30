"""The assistant that writes AI employees, its portraits, and trying one before it works."""

import base64
import io
import json
import re

import psycopg
import pytest
from PIL import Image

from tests.stand_in import Say, employee
from tests.test_knowledge import allow, lead, put_in
from tests.test_workforce import READY, edit, load, status
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")

BRIEF = (
    "Create an AI employee responsible for analysing customer feedback, identifying recurring"
    " complaints, preparing customer satisfaction reports and recommending service improvements."
)


def writes(stand_in, **more):
    """The assistant answers with this. Codes in the values are looked up first."""
    stand_in.script = lambda asked: Say(json.dumps(employee(asked, **more)))


def propose(account, brief=BRIEF, **more):
    return account.ws("POST", "/agent-studio/proposals", json={"brief": brief, **more})


def written(account, **more):
    response = propose(account, **more)
    assert response.status_code == 201, response.text
    return response.json()


def save(account, proposal, **more):
    body = {**proposal["profile"], "proposal_id": proposal["id"], **more}
    return account.ws("POST", "/agents", json=body)


def audit(admin_db, account, action):
    rows = admin_db.execute(
        "select details from app.audit_log where tenant_id = %s and action = %s",
        (account.workspace, action),
    ).fetchall()
    return [r["details"] for r in rows]


def test_a_description_becomes_a_complete_proposal_and_nothing_is_created(owner, stand_in):
    proposal = written(owner)
    profile = proposal["profile"]
    departments = {d["id"]: d["name"] for d in owner.ws("GET", "/departments").json()}
    assert (profile["display_name"], profile["hashtag"]) == ("Echo", "echo")
    assert departments[profile["department_id"]] == "Customer Service"
    assert profile["manager_member_id"] == owner.member_id()
    assert profile["knowledge_needs"] == ["Customer survey results"]
    assert (profile["autonomy"], profile["model"]) == ("assisted", "")
    assert profile["tools"] == ["documents.search", "reports.draft", "messages.post"]
    assert "financial" in profile["approval_categories"]
    assert profile["kpis"][0]["target"] == "At least 90%"
    for part in ("biography", "job_description", "responsibilities", "skills"):
        assert profile[part]
    assert proposal["simulated"] and all(proposal["reasons"].values()) and not proposal["notes"]
    asked = stand_in.requests[0]
    assert BRIEF in asked.prompt and "email.send" not in asked.prompt
    # Nobody's name or address goes to the AI provider.
    assert owner.email not in asked.prompt
    assert owner.ws("GET", "/agents").json()["total"] == 0


def test_what_isnt_real_or_allowed_is_left_out(owner, stand_in):
    writes(
        stand_in,
        hashtag="1 Ünsafe tag!",
        department="D999",
        manager="A7",
        model="gpt-x",
        tools=["documents.search", "email.send", "rm.rf"],
        documents=["F1"],
        kpis=[
            {"name": "x", "period": "monthly", "measure": None, "goal": None}
            | {"direction": "at_least", "unit": "", "target": ""}
        ],
        skills=["  ", "x" * 200],
    )
    proposal = written(owner)
    profile = proposal["profile"]
    assert (profile["department_id"], profile["manager_agent_id"]) == (None, None)
    assert (profile["tools"], profile["model"]) == (["documents.search"], "")
    assert (profile["kpis"], profile["document_ids"]) == ([], [])
    assert profile["skills"] == ["x" * 80]
    assert re.fullmatch(r"[a-z][a-z0-9_]+", profile["hashtag"])
    assert len(proposal["notes"]) == 5


def test_an_unusable_answer_is_an_error(owner, stand_in):
    for answer in ("not json", json.dumps({"display_name": "Echo"})):
        stand_in.script = lambda _, answer=answer: Say(answer)
        assert code(propose(owner)) == (503, "ai_unavailable")
    writes(stand_in, display_name=" ")
    assert code(propose(owner)) == (503, "ai_unavailable")


def test_it_can_never_give_more_freedom_than_assisted(owner, stand_in):
    writes(stand_in, autonomy="controlled_autonomous")
    assert code(propose(owner)) == (503, "ai_unavailable")
    writes(stand_in, autonomy="unchanged")
    base = {**READY, "autonomy": "controlled_autonomous"}
    proposal = written(owner, base=base)
    assert proposal["profile"]["autonomy"] == "assisted"
    assert "Assisted" in proposal["notes"][0]


def test_a_generated_employee_works_only_after_a_review(owner, stand_in, admin_db):
    proposal = written(owner)
    assert code(save(owner, proposal, activate=True)) == (409, "review_needed")
    assert owner.ws("GET", "/agents").json()["total"] == 0
    agent = save(owner, proposal, display_name="Sauti").json()
    assert (agent["status"], agent["needs_review"]) == ("draft", True)
    assert code(status(owner, agent, "active")) == (409, "review_needed")
    # A review counts only for exactly what was looked at.
    changed = edit(owner, agent, tools=["documents.search"]).json()
    old = status(owner, agent, "active", reviewed_version=agent["version"])
    assert code(old) == (409, "changed_meanwhile")
    active = status(owner, agent, "active", reviewed_version=changed["version"]).json()
    assert (active["status"], active["needs_review"]) == ("active", False)
    assert active["reviewed_by_name"] and active["reviewed_at"]
    [entry] = audit(admin_db, owner, "agent.reviewed")
    assert (entry["proposal"], entry["version"]) == (proposal["id"], changed["version"])
    assert entry["changed_by_people"] == ["display_name", "tools"]
    assert (entry["tools"], entry["autonomy"]) == (["documents.search"], "assisted")


def test_the_database_refuses_an_unreviewed_active_employee(owner, stand_in, admin_db):
    agent = save(owner, written(owner)).json()
    with pytest.raises(psycopg.errors.CheckViolation):
        admin_db.execute("update app.agents set status = 'active' where id = %s", (agent["id"],))


def test_reviewing_and_activating_at_once(owner, stand_in, admin_db):
    agent = save(owner, written(owner), activate=True, reviewed=True).json()
    assert (agent["status"], agent["needs_review"]) == ("active", False)
    assert audit(admin_db, owner, "agent.reviewed")[0]["changed_by_people"] == []


def test_copies_and_templates_need_a_review_of_their_own(owner, stand_in):
    agent = save(owner, written(owner), activate=True, reviewed=True).json()
    copy = owner.ws("POST", f"/agents/{agent['id']}/duplicate").json()
    assert copy["needs_review"]
    template = owner.ws(
        "POST", "/agent-templates", json={"agent_id": agent["id"], "name": "Listener"}
    ).json()
    body = {**template["profile"], "template_id": template["id"], "activate": True}
    assert code(owner.ws("POST", "/agents", json=body)) == (409, "review_needed")
    assert owner.ws("POST", "/agents", json={**body, "reviewed": True}).json()["status"] == "active"


def test_a_variation_starts_from_another_profile(owner, stand_in):
    first = save(owner, written(owner)).json()
    base = {k: v for k, v in first.items() if k in written(owner)["profile"]}
    base["approval_categories"].append("data_deletion")
    writes(stand_in, hashtag="echo", job_title="Feedback Analyst for Shops")
    proposal = written(owner, brief="The same, for our shops", base=base)
    assert "Customer Feedback Analyst" in stand_in.requests[-1].prompt
    assert proposal["profile"]["hashtag"] == "echo_2"
    assert "data_deletion" in proposal["profile"]["approval_categories"]
    assert proposal["agent_id"] is None
    both = propose(owner, agent_id=first["id"], base=base)
    assert code(both) == (422, "invalid_reference")


def test_changing_an_active_employee_needs_a_review_and_keeps_protections(owner, stand_in):
    kpi = {"name": "Complaints answered in time", "target": "All"}
    more = {"approval_categories": ["data_deletion"], "tools": ["email.send"], "kpis": [kpi]}
    agent = owner.add("/agents", **{**READY, **more}, activate=True)
    writes(stand_in, ask_first=[], hashtag="other", autonomy="unchanged")
    proposal = written(owner, brief="Answer complaints too", agent_id=agent["id"])
    profile = proposal["profile"]
    assert (profile["hashtag"], profile["autonomy"]) == ("nia", "advisory")
    assert "data_deletion" in profile["approval_categories"]
    assert "email.send" in profile["tools"]
    assert profile["kpis"][0]["id"] == agent["kpis"][0]["id"]
    assert load(owner, agent)["job_title"] == "Analyst"
    change = {**profile, "version": agent["version"], "proposal_id": proposal["id"]}
    path = f"/agents/{agent['id']}"
    assert code(owner.ws("PUT", path, json=change)) == (409, "review_needed")
    assert load(owner, agent)["version"] == agent["version"]
    saved = owner.ws("PUT", path, json={**change, "reviewed": True}).json()
    assert (saved["status"], saved["job_title"]) == ("active", "Customer Feedback Analyst")
    # Changes by hand afterwards need no new review.
    assert edit(owner, saved, biography="Mine").json()["status"] == "active"


def test_a_proposal_belongs_to_one_employee_and_one_company(owner, stand_in, sign_up):
    agent = owner.add("/agents", **READY)
    other = owner.add("/agents", **{**READY, "hashtag": "other"})
    proposal = written(owner, agent_id=agent["id"])
    assert code(save(owner, proposal)) == (422, "invalid_reference")
    change = {**other, "proposal_id": proposal["id"]}
    assert code(owner.ws("PUT", f"/agents/{other['id']}", json=change)) == (
        422,
        "invalid_reference",
    )
    outsider = sign_up()
    outsider.create_workspace("Other")
    assert code(propose(outsider, agent_id=agent["id"])) == (404, "agent_not_found")
    foreign = save(outsider, {"id": written(owner)["id"], "profile": READY})
    assert code(foreign) == (422, "invalid_reference")


def test_only_those_who_manage_ai_employees_may_use_the_assistant(owner, stand_in, join):
    person = lead(owner, join)
    for path, body in (
        ("proposals", {"brief": BRIEF}),
        ("portrait", {}),
        ("permissions", READY),
        ("search", {"profile": READY, "query": "holiday"}),
        ("test", {"profile": READY, "message": "Hello"}),
    ):
        assert person.ws("POST", f"/agent-studio/{path}", json=body).status_code == 403, path
    assert stand_in.requests == []


# Portraits


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_a_portrait_is_drawn_counted_and_not_stored(owner, stand_in, admin_db, provider):
    body = {"job_title": "Analyst", "wishes": "Grey hair"}
    answer = owner.ws("POST", "/agent-studio/portrait", json=body)
    # Anthropic is allowed from the start, and draws nothing.
    assert code(answer) == (503, "ai_awaiting_credentials")
    assert owner.ws("GET", "/agent-studio").json()["portrait_generation"] == "awaiting_credentials"
    allow(owner, provider)
    assert owner.ws("GET", "/agent-studio").json()["portrait_generation"] == "simulated"
    drawn = owner.ws("POST", "/agent-studio/portrait", json=body).json()
    with Image.open(io.BytesIO(base64.b64decode(drawn["image_base64"]))) as picture:
        assert (picture.format, picture.size) == ("WEBP", (1024, 1024))
    assert drawn["simulated"]
    [(asked, prompt)] = stand_in.drawn
    assert asked == provider and "Grey hair" in prompt and "fictional" in prompt
    [row] = admin_db.execute(
        "select purpose, status, model, cost_micros, reserved_micros from app.ai_requests"
        " where tenant_id = %s",
        (owner.workspace,),
    ).fetchall()
    assert (row["purpose"], row["status"], row["model"]) == (
        "portrait",
        "succeeded",
        drawn["model"],
    )
    assert 0 < row["cost_micros"] < row["reserved_micros"]


def test_a_portrait_that_fails_says_so(owner, stand_in):
    allow(owner, "openai")
    stand_in.no_drawing = 400
    answer = owner.ws("POST", "/agent-studio/portrait", json={})
    assert code(answer) == (503, "ai_unavailable")
    assert "account secret" not in answer.text


# Trying it


def test_permissions_are_shown_as_the_backend_applies_them(owner):
    strict = owner.add("/departments", name="Strict", blocked_tools=["reports.draft"])
    tools = ["documents.search", "reports.draft", "messages.post", "email.send"]

    def check(**more):
        body = {**READY, "tools": tools, **more}
        found = owner.ws("POST", "/agent-studio/permissions", json=body).json()
        assert all(c["why"] for c in found)
        return {c["code"]: c["rule"] for c in found}

    assert check() == {
        "documents.search": "allowed",
        "reports.draft": "not_allowed",
        "messages.post": "not_allowed",
        "email.send": "unavailable",
    }
    assert check(autonomy="assisted")["messages.post"] == "needs_approval"
    assert check(autonomy="controlled_autonomous")["messages.post"] == "allowed"
    inside = check(autonomy="controlled_autonomous", department_id=strict["id"])
    assert inside["reports.draft"] == "not_allowed"


def test_it_finds_only_what_the_profile_and_the_person_may_see(owner, engine):
    given = put_in(owner, "given.txt", b"The holiday starts in July")
    put_in(owner, "secret.txt", b"The holiday bonus is secret")
    of_department = put_in(owner, "team.txt", b"The holiday list of the team")
    team = owner.add("/departments", name="Team", document_ids=[of_department["id"]])
    engine()

    def found(**more):
        body = {"profile": {**READY, **more}, "query": "holiday"}
        answer = owner.ws("POST", "/agent-studio/search", json=body).json()
        return {(p["document"], p["access"]) for p in answer["passages"]}

    assert found() == set()
    assert found(document_ids=[given["id"]]) == {("given.txt", "agent")}
    both = found(document_ids=[given["id"]], department_id=team["id"])
    assert both == {("given.txt", "agent"), ("team.txt", "department")}


def test_a_sample_task_searches_for_real_and_does_nothing_else(owner, stand_in, engine, admin_db):
    document = put_in(owner, "survey.txt", b"Customers complain about slow delivery")
    engine()
    profile = {**READY, "autonomy": "assisted", "document_ids": [document["id"]]}
    profile["tools"] = ["documents.search", "messages.post", "email.send"]
    body = {"profile": profile, "message": "complain"}
    answer = owner.ws("POST", "/agent-studio/test", json=body).json()
    assert answer["answer"] == "This is a simulated answer."
    search, post = answer["steps"]
    assert (search["tool"], search["ran"], search["rule"]) == ("documents.search", True, "allowed")
    assert "slow delivery" in search["passages"][0]["text"]
    assert (post["tool"], post["ran"], post["rule"]) == ("messages.post", False, "needs_approval")
    told = dict(stand_in.requests[-1].results)
    assert "slow delivery" in told["documents_search"]
    assert "nothing was done" in told["messages_post"]
    assert sorted(stand_in.requests[0].tools) == ["documents_search", "messages_post"]
    left = admin_db.execute(
        "select (select count(*) from app.messages where tenant_id = %(t)s and body = 'Simulated')"
        " + (select count(*) from app.approvals where tenant_id = %(t)s)"
        " + (select count(*) from app.agents where tenant_id = %(t)s) as n",
        {"t": owner.workspace},
    ).fetchone()
    assert left["n"] == 0


def test_a_sample_task_refuses_tools_it_wasnt_given_and_ends(owner, stand_in):
    stand_in.script = lambda _: Say(
        calls=[("messages_post", {"channel": "general", "body": "Hi"}), ("documents_search", {})]
    )
    body = {"profile": {**READY, "tools": ["documents.search", "messages.post"]}, "message": "Go"}
    answer = owner.ws("POST", "/agent-studio/test", json=body).json()
    assert {s["tool"] for s in answer["steps"]} == {"documents.search"}
    assert not any(s["ran"] for s in answer["steps"])
    assert "a test ends after a few steps" in answer["answer"]
    assert "don't have this tool" in dict(stand_in.requests[-1].results)["messages_post"]
    assert len(stand_in.requests) == 7
