"""Missing documents, records, authorised systems and conversations, through the real engine."""

from datetime import date, timedelta

import pytest

from tests.stand_in import result
from tests.test_default_workforce import authorise, give_file, propose
from tests.test_engine import decide, give, hire, look, start, steps, use
from tests.test_records import keep, place, save
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")
ASK = use("documents_request", title="Receipt 7", reason="To check the amount")


def last(asked):
    return result(asked.results[-1][1][:1500])


def test_a_document_that_does_not_exist(owner, join, stand_in, engine):
    agent = hire(owner, tools=["documents.search", "documents.request"], autonomy="advisory")
    run = start(owner, give(owner, agent))
    stand_in.script = steps(ASK, last)
    engine()
    request = look(owner, run)["document_requests"][0]
    path = f"/information-requests/{request['id']}/answer"
    assert owner.ws("POST", path, json={}).status_code == 422
    # Someone who has nothing to do with it neither sees nor answers it.
    other = join(owner, "employee")
    assert other.ws("GET", "/information-requests").json()["total"] == 0
    assert other.ws("POST", path, json={"note": "None"}).status_code == 404
    waiting = owner.ws("GET", "/information-requests", params={"show": "waiting"}).json()["items"]
    assert [r["id"] for r in waiting] == [request["id"]]
    assert "Document needed: Receipt 7" in [
        n["title"] for n in owner.ws("GET", "/notifications").json()["items"]
    ]
    done = owner.ws("POST", path, json={"note": "The shop is closed."}).json()
    assert done["status"] == "never_provided"
    assert code(owner.ws("POST", path, json={"note": "x"})) == (409, "already_answered")
    engine()
    assert "The shop is closed." in look(owner, run)["result"]["summary"]


def test_work_waits_until_the_file_has_been_read(owner, stand_in, engine, admin_db):
    agent = hire(owner, tools=["documents.search", "documents.request"])
    run = start(owner, give(owner, agent))
    stand_in.script = steps(ASK, use("documents_search", query="receipt"), last)
    engine()
    given = give_file(owner, run, "The receipt says 41 euros.")
    assert given["reading"] is True
    # As if the engine woke up before the file was read.
    admin_db.execute(
        "update app.executions set status = 'queued', available_at = now() where id = %s",
        (run["id"],),
    )
    engine()
    done = look(owner, run)
    assert done["status"] == "succeeded", done
    assert "41 euros" in done["result"]["summary"]
    # The file is open for this task only.
    other = start(owner, give(owner, agent, "Another task"))
    stand_in.script = steps(use("documents_search", query="receipt"), last)
    engine()
    assert "41 euros" not in look(owner, other)["result"]["summary"]


def test_stopping_the_work_withdraws_the_request(owner, stand_in, engine):
    agent = hire(owner, tools=["documents.request"])
    run = start(owner, give(owner, agent))
    stand_in.script = steps(ASK)
    engine()
    owner.ws("POST", f"/executions/{run['id']}/cancel").raise_for_status()
    assert look(owner, run)["document_requests"][0]["status"] == "cancelled"


def test_records_follow_the_person_and_the_department(owner, join, stand_in, engine):
    finance, hr = place(owner), place(owner, "Human Resources")
    bills, staff = keep(owner), keep(owner, name="Staff", department_id=hr)
    save(owner, staff, "Private person").raise_for_status()
    save(owner, bills, "Rent").raise_for_status()
    tools = ["records.read", "records.save", "memory.save"]
    agent = hire(owner, tools=tools[:2], department_id=finance, autonomy="controlled_autonomous")

    def write(register, **more):
        base = {"record_id": None, "version": None, "title": "New", "why": "Needed"}
        values = [{"field": "price", "value": "7"}]
        return use("records_save", register_id=register["id"], **{**base, "values": values, **more})

    run = start(owner, give(owner, agent))
    stand_in.script = steps(
        use("records_read", register_id=staff["id"], words=None),
        write(staff),
        write(bills, values=[{"field": "price", "value": "a lot"}]),
        write(bills),
        use("records_read", register_id=bills["id"], words="new"),
        use("memory_save", note="Rent is 5", keep_for="this_task"),
        last,
    )
    engine()
    done = look(owner, run)
    calls = [(c["tool"], c["status"]) for c in done["tool_calls"]]
    assert calls == [
        ("records.read", "failed"),  # another department's
        ("records.save", "refused"),
        ("records.save", "refused"),  # not a number
        ("records.save", "succeeded"),
        ("records.read", "succeeded"),
        # What only one department may see never becomes a note for everyone's work.
        ("memory.save", "failed"),
    ]
    assert "Private person" not in str(stand_in.requests[-1].body)

    # The same AI employee sees no more than the person it works for.
    helper = join(owner, "employee", hr)
    task = helper.add("/tasks", title="Look", assignee_agent_id=agent["id"])
    theirs = start(helper, task)
    stand_in.script = steps(
        use("records_read", register_id=bills["id"], words=None), write(bills), last
    )
    engine()
    assert [c["status"] for c in look(helper, theirs)["tool_calls"]] == ["failed", "refused"]

    # Someone who may read all work still doesn't see another department's records in it.
    boss = join(owner, "department_manager", hr)
    seen = look(boss, run)["tool_calls"][3:5]
    assert [(c["output_hidden"], c["output"]) for c in seen] == [(True, None), (True, None)]
    assert seen[0]["arguments"] == {}


def test_approving_a_record_needs_sight_of_it(owner, join, stand_in, engine):
    finance, hr = place(owner), place(owner, "Human Resources")
    bills = keep(owner)
    agent = hire(owner, tools=["records.save"], department_id=finance, autonomy="assisted")
    run = start(owner, give(owner, agent))
    stand_in.script = steps(
        use(
            "records_save",
            register_id=bills["id"],
            record_id=None,
            version=None,
            title="Private bill",
            values=[{"field": "price", "value": "7"}],
            why="Needed",
        ),
        last,
    )
    engine()
    wait = next(c for c in look(owner, run)["tool_calls"])["approval_id"]
    colleague = join(owner, "department_manager", hr)
    shown = colleague.ws("GET", f"/approvals/{wait}").json()
    assert (shown["arguments"], shown["can_decide"]) == (None, False)
    assert "Private bill" not in str(shown)
    assert owner.ws("GET", f"/approvals/{wait}").json()["arguments"]["title"] == "Private bill"
    decide(owner, run).raise_for_status()
    # The list goes to another department meanwhile, so the approval no longer fits.
    moved = {**bills, "department_id": hr}
    owner.ws("PUT", f"/registers/{bills['id']}", json=moved).raise_for_status()
    engine()
    assert look(owner, run)["tool_calls"][0]["status"] == "refused"
    assert owner.ws("GET", f"/registers/{bills['id']}/records").json()["total"] == 0


def test_nobody_is_asked_to_approve_a_record_that_cannot_be_saved(owner, stand_in, engine):
    bills = keep(owner)
    record = save(owner, bills, "Rent").json()
    agent = hire(owner, tools=["records.save"], department_id=place(owner), autonomy="assisted")
    run = start(owner, give(owner, agent))
    base = {"register_id": bills["id"], "title": "Rent", "why": "Needed"}
    price = [{"field": "price", "value": "7"}]
    stand_in.script = steps(
        use("records_save", **base, record_id=None, version=None, values=[]),
        use("records_save", **base, record_id=record["id"], version=9, values=price),
        # Without the version it would have become a second record.
        use("records_save", **base, record_id=record["id"], version=None, values=price),
        last,
    )
    engine()
    calls = look(owner, run)["tool_calls"]
    assert [(c["status"], c["approval_id"]) for c in calls] == [("refused", None)] * 3
    assert owner.ws("GET", f"/registers/{bills['id']}/records").json()["total"] == 1


def test_only_authorised_systems_are_looked_at(owner, join, stand_in, engine, admin_db):
    system = authorise(owner)
    server = authorise(owner, name="Server", kind="server", address="")
    assert authorise(owner, name="Later")["status"] == "valid"
    body = {"name": "X", "kind": "website", "address": "https://x.example.com", "scope": "Look"}
    body |= {"valid_until": str(date.today()), "confirmed": True}
    for wrong in (
        {"confirmed": False},
        {"address": "http://x.example.com"},
        {"address": "https://127.0.0.1"},
        {"valid_until": str(date.today() - timedelta(days=3))},
        {"valid_until": str(date.today() + timedelta(days=900))},
    ):
        refused = owner.ws("POST", "/governance/systems", json={**body, "name": "XX", **wrong})
        assert refused.status_code == 422, wrong
    manager = join(owner, "department_manager", place(owner))
    assert code(manager.ws("POST", "/governance/systems", json={**body, "name": "XX"})) == (
        403,
        "not_allowed",
    )

    agent = hire(owner, tools=["systems.monitor", "actions.propose"], autonomy="advisory")
    run = start(owner, give(owner, agent))
    fix = propose("security_remediation", "Update the shop", system["id"])
    stand_in.script = steps(
        use("systems_monitor", system_id=None),
        use("systems_monitor", system_id=system["id"]),
        use("systems_monitor", system_id=server["id"]),
        use("systems_monitor", system_id=agent["id"]),
        propose("security_remediation", "Change something else", agent["id"]),
        propose("security_remediation", "Change anything"),
        fix,
        last,
    )
    engine()
    calls = look(owner, run)["tool_calls"]
    assert [c["status"] for c in calls] == [
        "succeeded",
        "succeeded",
        "failed",  # only websites can be looked at from here
        "failed",
        "refused",
        "refused",
        "waiting_approval",
    ]
    assert {s["name"] for s in calls[0]["output"]["systems"]} == {"Web shop", "Server", "Later"}
    looked = calls[1]["output"]
    assert (looked["reachable"], looked["answered_with_code"], looked["simulated"]) == (
        True,
        200,
        True,
    )
    assert "Always use a secure connection" in looked["protections_missing"]
    asked = [a for a in stand_in.outside.asked if a[1] == "shop.example.com"]
    assert [(a[0], a[2]) for a in asked] == [("GET", "/")]

    # Approved, but the authorisation is withdrawn before it is used.
    decide(owner, run).raise_for_status()
    path = f"/governance/systems/{system['id']}/withdraw"
    listed = owner.ws("POST", path).json()
    assert next(s for s in listed if s["id"] == system["id"])["status"] == "withdrawn"
    assert owner.ws("POST", path).status_code == 404
    engine()
    after = look(owner, run)["tool_calls"][-1]
    assert (after["status"], "not authorised" in after["output"]["message"]) == ("refused", True)
    admin_db.execute(
        "update app.authorised_systems set valid_until = current_date - 2 where id = %s",
        (server["id"],),
    )
    listed = owner.ws("GET", "/governance/systems").json()
    assert next(s for s in listed if s["id"] == server["id"])["status"] == "expired"


def test_a_conversation_with_an_ai_employee(owner, join, stand_in, engine):
    agent = hire(owner, notice="Written by AI.", autonomy="controlled_autonomous")
    path = f"/agents/{agent['id']}/conversations"
    run = owner.add(path, message="How many chairs do we have?\nIn the office.")
    stand_in.script = steps(result("There are 10.", answer="**10** chairs."))
    engine()
    task_path = f"/tasks/{run['task_id']}"
    task = owner.ws("GET", task_path).json()
    # An answer doesn't end the conversation.
    assert (task["title"], task["status"]) == (
        "Conversation: How many chairs do we have?",
        "in_progress",
    )
    question, answer = task["comments"]
    assert (question["is_mine"], answer["is_ai"]) == (True, True)
    assert answer["reply_to_id"] == question["id"]
    assert answer["body"] == "**10** chairs.\n\nWritten by AI."

    owner.ws("PUT", f"{task_path}/status", json={"status": "done"}).raise_for_status()
    again = owner.add(f"{task_path}/ask", message="And tables?")
    assert code(owner.ws("POST", f"{task_path}/ask", json={"message": "Well?"})) == (
        409,
        "already_running",
    )

    def remembers(asked):
        assert "How many chairs" in asked.prompt and "And tables?" in asked.prompt
        return result("x" * 1990, answer="y" * 9000)

    stand_in.script = steps(remembers)
    engine()
    assert look(owner, again)["status"] == "succeeded"
    comments = owner.ws("GET", task_path).json()["comments"]
    # The refused question left nothing behind.
    assert len(comments) == 4
    assert len(comments[-1]["body"]) == 5000 and comments[-1]["body"].endswith("Written by AI.")

    reader = join(owner, "read_only")
    assert code(reader.ws("POST", path, json={"message": "Hi"})) == (403, "not_allowed")
    assert code(reader.ws("POST", f"{task_path}/ask", json={"message": "Hi"})) == (
        403,
        "not_allowed",
    )


def test_a_private_answer_stays_out_of_the_conversation(owner, stand_in, engine):
    finance = place(owner)
    bills = keep(owner)
    save(owner, bills, "Rent of 900").raise_for_status()
    agent = hire(owner, tools=["records.read"], department_id=finance)
    run = owner.add(f"/agents/{agent['id']}/conversations", message="What is the rent?")
    stand_in.script = steps(
        use("records_read", register_id=bills["id"], words=None), result("The rent is 900.")
    )
    engine()
    answer = owner.ws("GET", f"/tasks/{run['task_id']}").json()["comments"][-1]["body"]
    assert "900" not in answer and "in the work itself" in answer
    assert "900" in look(owner, run)["result"]["summary"]
