"""Autonomy, approvals and the audit log, with the real engine and database.

The AI employees' answers come from a scripted stand-in, never from a real AI service."""

import pytest

from imboni.modules.execution.tools import REGISTRY
from imboni.modules.workforce.catalogue import ACTS
from tests.stand_in import result
from tests.test_engine import decide, give, hire, look, messages, start, steps, use
from tests.test_workforce import edit
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")
HELLO = {"channel": "general", "body": "Hello", "why": "The team waits for it"}
PAYMENT = {
    "action_type": "payment",
    "title": "Pay invoice 41",
    "reason": "It is due on Friday",
    "particulars": [{"name": "Payee", "value": "Acme Oy"}],
    "impact": "The balance goes down by 1,200 euros",
    "amount": 1200.0,
    "currency": "EUR",
    "risk": "low",
    "system_id": None,
}


def rule(account, level, **where):
    return account.ws("PUT", "/governance/autonomy-rules", json={"max_autonomy": level, **where})


def policy(account, action_type, **body):
    return account.ws("PUT", f"/governance/approval-policies/{action_type}", json=body)


def posts(owner, stand_in, engine, agent, times=1):
    """The AI employee tries to post that often."""
    run = start(owner, give(owner, agent))
    stand_in.script = steps(*[use("messages_post", **HELLO)] * times)
    engine()
    return look(owner, run)


def waiting(account, run):
    call = next(c for c in look(account, run)["tool_calls"] if c["status"] == "waiting_approval")
    return account.ws("GET", f"/approvals/{call['approval_id']}").json()


# Section 7 of the prompt ------------------------------------------------------------------------


def test_acceptance_reject_approve_revalidate_and_audit(owner, join, stand_in, engine):
    file = owner.upload("invoices.txt", b"Invoice 41 of Acme is 1200 euros, due Friday.").json()
    agent = hire(
        owner,
        tools=["documents.search", "messages.post", "actions.propose"],
        autonomy="controlled_autonomous",
        document_ids=[file["id"]],
    )
    policy(owner, "payment", decider="owner").raise_for_status()
    manager = join(owner, "administrator")

    # It may post by itself, but a payment always needs the owner, whatever its autonomy.
    run = start(owner, give(owner, agent, "Handle invoice 41"))
    stand_in.script = steps(
        use("documents_search", query="invoice 41"),
        use("actions_propose", **PAYMENT),
        use("actions_propose", **{**PAYMENT, "title": "Pay invoice 41 on Friday"}),
        lambda asked: result(asked.results[-1][1]),
    )
    engine()
    first = waiting(owner, run)
    assert (first["action_type"], first["risk"]) == ("payment", "high")  # it said low
    assert (first["amount"], first["currency"]) == ("1200.00", "EUR")
    assert first["reason"] == "It is due on Friday"
    assert [(e["type"], e["label"]) for e in first["evidence"]] == [("document", "invoices.txt")]
    assert first["arguments"]["particulars"] == PAYMENT["particulars"]
    assert waiting(manager, run)["can_decide"] is False
    refused = manager.ws(
        "POST", f"/approvals/{first['id']}/decision", json={"decision": "approved"}
    )
    assert code(refused) == (403, "not_allowed")

    assert decide(owner, run, "rejected", "Not today").status_code == 200
    engine()
    second = waiting(owner, run)
    assert second["title"] == "Pay invoice 41 on Friday"
    decide(owner, run).raise_for_status()
    engine()
    done = look(owner, run)
    assert "Nothing has been done yet" in done["result"]["summary"]
    assert [c["status"] for c in done["tool_calls"]] == ["succeeded", "refused", "succeeded"]

    # The person carries it out, unless today's rules no longer accept the approval.
    path = f"/approvals/{second['id']}"
    policy(owner, "payment", decider="company", approvals_needed=2).raise_for_status()
    assert "two people" in owner.ws("GET", path).json()["problem"]
    late = owner.ws("POST", f"{path}/carried-out", json={"note": "Paid at the bank"})
    assert code(late) == (409, "approval_not_valid")
    policy(owner, "payment", decider="owner").raise_for_status()
    paid = owner.ws("POST", f"{path}/carried-out", json={"note": "Paid at the bank"}).json()
    assert paid["carried_out_by_name"] == "Olive Owner"
    again = owner.ws("POST", f"{path}/carried-out", json={"note": "Twice"})
    assert code(again) == (409, "already_carried_out")

    history = [step["action"] for step in owner.ws("GET", path).json()["history"]]
    assert history == ["approval.requested", "approval.approved", "approval.carried_out"]
    log = owner.ws("GET", "/audit-log", params={"page_size": 100}).json()["items"]
    actions = {entry["action"] for entry in log}
    assert actions >= {
        "run.planned",
        "tool.used",
        "tool.refused",
        "approval.rejected",
        "approval_policy.updated",
        "run.finished",
    }
    check = owner.ws("GET", "/audit-log/check").json()
    assert (check["intact"], check["first_problem"]) == (True, None)


# Autonomy -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("autonomy", "status"),
    [
        ("advisory", "refused"),
        ("assisted", "waiting_approval"),
        ("approved_autonomous", "waiting_approval"),
        ("controlled_autonomous", "succeeded"),
    ],
)
def test_what_each_level_may_do(owner, stand_in, engine, autonomy, status):
    seen = posts(owner, stand_in, engine, hire(owner, autonomy=autonomy))
    assert seen["tool_calls"][0]["status"] == status
    assert len(messages(owner)) == (status == "succeeded")


@pytest.mark.parametrize("where", ["company", "department", "agent", "tool", "action_type"])
def test_the_strictest_rule_wins(owner, stand_in, engine, where):
    department = owner.add("/departments", name="Careful")["id"]
    agent = hire(owner, autonomy="controlled_autonomous", department_id=department)
    places = {
        "company": {},
        "department": {"department_id": department},
        "agent": {"agent_id": agent["id"]},
        "tool": {"tool": "messages.post"},
        "action_type": {"action_type": "internal_message", "agent_id": agent["id"]},
    }
    rule(owner, "assisted", **places[where]).raise_for_status()
    # A looser rule changes nothing.
    rule(owner, "controlled_autonomous", department_id=department, tool="tasks.create")
    assert posts(owner, stand_in, engine, agent)["status"] == "waiting_approval"
    limits = owner.ws("GET", f"/agents/{agent['id']}").json()["limits"]
    general = where in ("company", "department", "agent")
    assert limits["autonomy"] == ("assisted" if general else "controlled_autonomous")
    assert len(limits["narrower"]) == (not general)


def test_a_new_rule_counts_for_work_that_already_waits(owner, stand_in, engine):
    agent = hire(owner)
    run = posts(owner, stand_in, engine, agent)
    decide(owner, run).raise_for_status()
    rule(owner, "advisory", tool="messages.post").raise_for_status()
    engine()
    call = look(owner, run)["tool_calls"][0]
    assert (call["status"], messages(owner)) == ("refused", [])


def test_rules_are_for_people_with_the_right_and_can_be_removed(owner, join):
    manager = join(owner, "department_manager")
    assert code(rule(manager, "advisory")) == (403, "not_allowed")
    assert code(policy(manager, "payment")) == (403, "not_allowed")
    saved = rule(owner, "advisory").json()
    assert len(rule(owner, "assisted").json()) == 1  # takes the old one's place
    path = f"/governance/autonomy-rules/{saved[0]['id']}"
    assert owner.ws("DELETE", path).json() == []
    assert code(owner.ws("DELETE", path)) == (404, "rule_not_found")
    both = {"tool": "messages.post", "action_type": "internal_message"}
    assert rule(owner, "advisory", **both).status_code == 422


# Standing approvals ---------------------------------------------------------------------------------


def allow(account, agent, **body):
    body = {"tool": "messages.post", "note": "Daily updates", **body}
    return account.ws(
        "POST", "/governance/standing-approvals", json={"agent_id": agent["id"], **body}
    )


def test_routine_actions_run_under_a_standing_approval(owner, stand_in, engine, admin_db):
    agent = hire(owner)
    standing = allow(owner, agent, max_per_day=1).json()[0]
    assert standing["problem"] is None
    seen = posts(owner, stand_in, engine, agent, times=2)
    # The second one of the day needs a person.
    assert [c["status"] for c in seen["tool_calls"]] == ["succeeded", "waiting_approval"]
    entry = owner.ws("GET", "/audit-log", params={"action": "tool.used"}).json()["items"][0]
    assert entry["details"]["standing_approval_id"] == standing["id"]
    assert owner.ws("GET", "/governance").json()["standing_approvals"][0]["used_today"] == 1
    owner.ws("POST", f"/governance/standing-approvals/{standing['id']}/end").raise_for_status()
    other = posts(owner, stand_in, engine, agent)
    assert other["status"] == "waiting_approval"


@pytest.mark.parametrize("why", ["expired", "granter", "version", "assisted", "category"])
def test_a_standing_approval_stops_counting(owner, join, stand_in, engine, admin_db, why):
    manager = join(owner, "administrator")
    agent = hire(owner)
    allow(manager, agent).raise_for_status()
    where = (owner.workspace,)
    if why == "expired":
        admin_db.execute(
            "update app.standing_approvals set created_at = now() - interval '2 days',"
            " expires_at = now() - interval '1 day' where tenant_id = %s",
            where,
        )
    elif why == "version":
        admin_db.execute(
            "update app.standing_approvals set tool_version = 0 where tenant_id = %s", where
        )
    elif why == "granter":
        role = {"role_id": owner.role_id("read_only")}
        owner.ws("PATCH", f"/members/{manager.member_id()}", json=role).raise_for_status()
    elif why == "assisted":
        rule(owner, "assisted", agent_id=agent["id"]).raise_for_status()
    else:
        # Someone else has to approve these now.
        policy(owner, "internal_message", decider="owner").raise_for_status()
    seen = posts(owner, stand_in, engine, agent)
    assert (seen["status"], messages(owner)) == ("waiting_approval", [])


def test_only_routine_tools_can_be_approved_beforehand(owner, join):
    agent = hire(owner, tools=["messages.post", "actions.propose"])
    assert code(allow(owner, agent, tool="actions.propose")) == (422, "not_routine")
    assert code(allow(owner, agent, tool="tasks.create")) == (409, "not_available")
    employee = join(owner, "employee")
    assert code(allow(employee, agent)) == (403, "not_allowed")
    allow(owner, agent).raise_for_status()
    assert code(allow(owner, agent)) == (409, "already_approved")


def test_passed_on_work_cannot_borrow_a_standing_approval(owner, stand_in, engine):
    helper = hire(owner, "Bo", autonomy="approved_autonomous")
    allow(owner, helper).raise_for_status()
    lead = hire(
        owner, "Cy", tools=["work.delegate", "messages.post"], collaborator_ids=[helper["id"]]
    )
    run = start(owner, give(owner, lead))
    body = {
        "agent_id": helper["id"],
        "work": "Post hello for me",
        "deliverable": "",
        "due_on": None,
    }
    stand_in.script = steps(
        use("work_delegate", **body, priority="normal"), use("messages_post", **HELLO)
    )
    engine()
    child = look(owner, run)["colleagues"][0]
    assert look(owner, child)["tool_calls"][0]["status"] == "waiting_approval"
    assert messages(owner) == []


# Answers --------------------------------------------------------------------------------------------


def test_changes_can_be_asked_for_and_the_new_request_names_the_old(owner, stand_in, engine):
    agent = hire(owner)
    run = start(owner, give(owner, agent))
    stand_in.script = steps(
        use("messages_post", **HELLO),
        lambda asked: use("messages_post", **{**HELLO, "body": "Good morning"}),
    )
    engine()
    first = waiting(owner, run)
    assert first["reason"] == "The team waits for it"
    assert "why" not in first["arguments"]
    path = f"/approvals/{first['id']}/decision"
    empty = owner.ws("POST", path, json={"decision": "changes_requested"})
    assert empty.status_code == 422
    decide(owner, run, "changes_requested", "Say good morning").raise_for_status()
    engine()
    second = waiting(owner, run)
    assert second["revises_id"] == first["id"]
    assert owner.ws("GET", f"/approvals/{first['id']}").json()["revised_by_id"] == second["id"]
    assert "Say good morning" in look(owner, run)["tool_calls"][0]["output"]["message"]
    decide(owner, run).raise_for_status()
    engine()
    assert [m["body"] for m in messages(owner)] == ["Good morning"]


def test_two_people_have_to_agree(owner, join, stand_in, engine):
    agent = hire(owner)
    assert code(policy(owner, "internal_message", approvals_needed=2)) == (409, "not_enough_people")
    second = join(owner, "administrator")
    policy(owner, "internal_message", approvals_needed=2).raise_for_status()
    run = posts(owner, stand_in, engine, agent)
    asked = [n["kind"] for n in second.ws("GET", "/notifications").json()["items"]]
    assert "run_waiting" in asked
    half = decide(owner, run).json()
    assert (half["status"], half["approvals_given"], half["can_decide"]) == ("pending", 1, False)
    assert code(decide(owner, run)) == (409, "already_answered")
    engine()
    assert messages(owner) == []
    assert decide(second, run).json()["status"] == "approved"
    # One of the two loses the right before the action.
    owner.ws(
        "PATCH", f"/members/{second.member_id()}", json={"role_id": owner.role_id("read_only")}
    ).raise_for_status()
    engine()
    assert look(owner, run)["tool_calls"][0]["status"] == "refused"
    assert messages(owner) == []


def test_evidence_hides_what_the_reader_may_not_open(owner, join, stand_in, engine):
    file = owner.upload("pay.txt", b"The bonus is 500 euros.").json()
    agent = hire(owner, tools=["documents.search", "messages.post"], document_ids=[file["id"]])
    run = start(owner, give(owner, agent))
    stand_in.script = steps(use("documents_search", query="bonus"), use("messages_post", **HELLO))
    engine()
    role = owner.add("/roles", name="Judge", permissions=["approvals.read", "approvals.decide"])
    judge = join(owner, "employee")
    member = f"/members/{judge.member_id()}"
    owner.ws("PATCH", member, json={"role_id": role["id"]}).raise_for_status()
    seen = judge.ws("GET", f"/approvals/{waiting(owner, run)['id']}").json()
    assert seen["evidence"][0]["label"] == "A document you can't see"
    assert seen["evidence"][0]["id"] == ""


def test_people_can_revise_their_own_request(owner, join):
    asker = join(owner, "employee")
    body = {"title": "New laptop", "action_type": "financial_commitment", "impact": "One-off cost"}
    first = asker.add("/approvals", **body, amount="900", currency="eur")
    assert (first["risk"], first["currency"], first["needs_person"]) == ("high", "EUR", True)
    path = f"/approvals/{first['id']}/decision"
    owner.ws("POST", path, json={"decision": "changes_requested", "note": "Cheaper"})
    page = f"/approvals/{first['id']}"
    assert asker.ws("GET", page).json()["can_revise"]
    assert not owner.ws("GET", page).json()["can_revise"]
    second = asker.add("/approvals", **body, revises_id=first["id"])
    assert not asker.ws("GET", page).json()["can_revise"]
    assert second["revises_id"] == first["id"]
    other = owner.ws("POST", "/approvals", json={**body, "revises_id": first["id"]})
    assert code(other) == (422, "invalid_reference")
    assert asker.ws("POST", "/approvals", json={**body, "amount": "5"}).status_code == 422


def test_every_tool_that_acts_is_known_to_the_rules():
    """Otherwise a new tool would act without a level of independence for it."""
    assert set(ACTS) == {code for code, tool in REGISTRY.items() if tool.kind == "act"}


def test_requests_can_be_filtered(owner, join):
    asker = join(owner, "employee")
    asker.add("/approvals", title="Buy chairs", action_type="payment")
    done = asker.add("/approvals", title="Paint the wall")
    owner.ws("POST", f"/approvals/{done['id']}/decision", json={"decision": "approved"})

    def titles(**params):
        return [a["title"] for a in owner.ws("GET", "/approvals", params=params).json()["items"]]

    assert titles(view="waiting") == ["Buy chairs"]
    assert titles(view="history") == ["Paint the wall"]
    assert (
        titles(action_type="payment") == titles(risk="high") == titles(q="CHAIR") == ["Buy chairs"]
    )


# The audit log ----------------------------------------------------------------------------------------


def test_messages_are_on_record_without_what_they_say(owner):
    channel = owner.ws("GET", "/channels").json()[0]
    owner.add(f"/channels/{channel['id']}/messages", body="Something private")
    log = owner.ws("GET", "/audit-log", params={"area": "communication"})
    assert [e["action"] for e in log.json()["items"]] == ["message.sent"]
    assert "private" not in log.text
    data = owner.ws("GET", "/audit-log", params={"area": "data", "actor_type": "user"}).json()
    assert "message.sent" not in {e["action"] for e in data["items"]}


@pytest.mark.parametrize("table", ["audit_log", "audit_seals", "platform_audit_log"])
def test_not_even_the_databases_owner_can_change_the_log(admin_db, table):
    for statement in (f"delete from app.{table}", f"truncate app.{table} cascade"):
        with pytest.raises(Exception, match="only be added to"):
            admin_db.execute(statement)


@pytest.mark.parametrize("harm", ["changed", "removed", "added"])
def test_a_forged_log_is_noticed(owner, admin_db, harm):
    """Someone with full control of the database turns the protection off."""
    for name in ("One", "Two", "Three"):
        owner.add("/tasks", title=name)
    noted = owner.ws("GET", "/audit-log/check").json()
    assert noted["intact"] is True
    entry = owner.ws("GET", "/audit-log", params={"q": "Two"}).json()["items"][0]["id"]
    statement = {
        "changed": "update app.audit_log set target_label = 'Forged' where id = %(id)s",
        "removed": "delete from app.audit_log where id = %(id)s",
        "added": "insert into app.audit_log (tenant_id, actor_type, actor_label, action,"
        " target_type) values (%(t)s, 'system', 'x', 'forged', 'x')",
    }[harm]
    with admin_db.transaction():
        admin_db.execute("set local session_replication_role = replica")
        admin_db.execute(statement, {"id": entry, "t": owner.workspace})
    found = owner.ws("GET", "/audit-log/check", params={"code": noted["code"]}).json()
    assert found["intact"] is False
    assert found["first_problem"] == noted["entries"] - (0 if harm == "added" else 1) + (
        1 if harm == "added" else 0
    )
    # Take this company's log away, so that checks of the whole database show real faults only.
    with admin_db.transaction():
        admin_db.execute("set local session_replication_role = replica")
        for table in ("audit_seals", "audit_log"):
            admin_db.execute(f"delete from app.{table} where tenant_id = %s", (owner.workspace,))


def test_a_noted_code_shows_whether_the_past_was_rewritten(owner):
    noted = owner.ws("GET", "/audit-log/check").json()["code"]
    owner.add("/tasks", title="Later")
    again = owner.ws("GET", "/audit-log/check", params={"code": noted}).json()
    assert (again["code_matches"], again["intact"]) == (True, True)
    place, value = noted.split("-")
    wrong = f"{place}-{'0' * len(value)}"
    assert (
        owner.ws("GET", "/audit-log/check", params={"code": wrong}).json()["code_matches"] is False
    )
    assert code(owner.ws("GET", "/audit-log/check", params={"code": "x"})) == (422, "invalid_code")


def test_a_profile_edit_shows_the_limits_that_apply(owner):
    agent = hire(owner, autonomy="controlled_autonomous")
    rule(owner, "assisted").raise_for_status()
    edited = edit(owner, owner.ws("GET", f"/agents/{agent['id']}").json(), biography="New")
    assert edited.json()["limits"]["autonomy"] == "assisted"
    assert edited.json()["autonomy"] == "controlled_autonomous"
