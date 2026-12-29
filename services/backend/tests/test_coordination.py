"""The Chief of Staff and work between AI employees, with the real engine and database.

The answers come from a scripted stand-in, never from a real AI service."""

import json
import re
from datetime import date, timedelta

import pytest

from tests.stand_in import Say, item, plan, playbook_items, report, result, team
from tests.test_engine import MORE, TOOLS, decide, give, hire, look, messages, start, use
from tests.test_workforce import status

pytestmark = pytest.mark.xdist_group("engine")
EIGHT = ["ATLAS", "JUSTUS", "PULSE", "FINN", "HERA", "MERCURY", "ORION", "SAGE"]


def ask(account, instruction="Prepare the move to the new office", **body):
    return account.add("/initiatives", instruction=instruction, **body)


def see(account, initiative):
    return account.ws("GET", f"/initiatives/{initiative['id']}").json()


def act(account, initiative, path, **body):
    return account.ws("POST", f"/initiatives/{initiative['id']}{path}", json=body)


def begin(account, initiative):
    version = see(account, initiative)["plan"]["version"]
    response = act(account, initiative, "/plan/confirm", version=version)
    assert response.status_code == 200, response.text
    return response.json()


def all_tasks(account):
    return account.ws("GET", "/tasks", params={"view": "all"}).json()["items"]


def by_key(seen):
    return {i["key"]: i for i in seen["items"]}


def owner_of(asked):
    return re.search(r"You are (\w+)", asked.system)[1]


def small_team(owner, *names, **chief):
    helpers = {name: hire(owner, name) for name in names or ("Ann", "Ben", "Cat")}
    boss = hire(owner, "Boss", collaborator_ids=[h["id"] for h in helpers.values()], **chief)
    settings = owner.ws("GET", "/chief").json()["settings"]
    body = {**settings, "chief_agent_id": boss["id"]}
    owner.ws("PUT", "/chief/settings", json=body).raise_for_status()
    return boss, helpers


def script(items=None, work=None, lead=None):
    """The Chief plans these items once, then reports. Others do work(asked)."""

    def say(asked):
        if asked.planning:
            return plan()
        if "chief_plan" not in asked.tools:
            return work(asked) if work else result(f"{owner_of(asked)} did it")
        if lead and (said := lead(asked)):
            return said
        if asked.results:
            return result("Look at this")
        if "All work has ended." in asked.prompt:
            return use("chief_report", **report(asked))
        return use("chief_plan", summary="The approach", items=items(team(asked)))

    return say


def three(names):
    """Two parts at the same time, and one that builds on both."""
    parts = [item("space", names["Ann"]), item("costs", names["Ben"])]
    return [*parts, item("advice", names["Cat"], ("space", "costs"))]


# The whole way ----------------------------------------------------------------------------


def test_acceptance_a_won_project_across_eight_departments(owner, stand_in, engine):
    """Section 7 of prompt 4: from the instruction to the final review."""
    owner.ws("POST", "/agents/default-team").raise_for_status()
    agents = owner.ws("GET", "/agents", params={"page_size": 100}).json()["items"]
    ids = {a["display_name"]: a["id"] for a in agents}
    for name in [*EIGHT, "CHIEF"]:
        assert status(owner, {"id": ids[name]}, "active").status_code == 200
    goal = {"title": "Grow in Kenya", "priority": "high"}
    owner.ws("POST", "/objectives", json=goal).raise_for_status()
    owner.upload("salaries.txt", b"Secret: the director earns 900")
    contract = owner.upload("contract.txt", b"Penalty: 5 percent for each late week").json()
    initiative = ask(
        owner,
        "We won the Kamau project. SECRET-ASIDE: the CEO is tired.",
        playbook="customer_project",
        document_ids=[contract["id"]],
        due_on=str(date.today() + timedelta(days=90)),
    )
    assert initiative["status"] == "planning"
    asked_teammate = []

    def lead(asked):
        done = [name for name, _ in asked.results]
        if "All work has ended." in asked.prompt:
            if not done:
                return use(
                    "chief_raise_issue",
                    kind="conflict",
                    severity="high",
                    title="The start date and the hiring time differ",
                    details="PULSE plans to start in 2 weeks. HERA needs 6 weeks to hire.",
                    item_keys=["project", "staffing"],
                )
            if done == ["chief_raise_issue"]:
                return use("chief_report", **report(asked, headline="Kamau can start in March"))
        return None

    def work(asked):
        me = owner_of(asked)
        if me == "ORION" and not asked.results:
            hera = re.search(r"- HERA .*?\(id ([0-9a-f-]{36})\)", asked.prompt)[1]
            return use("team_ask", agent_id=hera, question="How many people?", reason="To plan")
        if me == "HERA" and "How many people?" in asked.prompt:
            asked_teammate.append(asked.prompt)
            return result("Four people")
        return result(f"{me} did it", answer=f"RESULT-OF-{me}")

    stand_in.script = script(lambda _: [], work, lead)
    plans = script(None, work, lead)

    def with_playbook(asked):
        if "chief_plan" in asked.tools and not asked.results and "usual steps" in asked.prompt:
            items = playbook_items(asked)
            return use("chief_plan", summary="Eight departments", items=items)
        return plans(asked)

    stand_in.script = with_playbook
    engine()
    seen = see(owner, initiative)
    assert seen["status"] == "plan_review"
    assert [i["agent_name"] for i in seen["plan"]["items"]] == EIGHT
    assert seen["items"] == []  # a proposal does nothing
    assert owner.ws("GET", "/tasks").json()["total"] == 1
    briefed = next(r.prompt for r in stand_in.requests if "chief_plan" in r.tools)
    assert "Grow in Kenya" in briefed

    begin(owner, initiative)
    engine()
    seen = see(owner, initiative)
    assert seen["status"] == "report_review", seen["issues"]
    items = by_key(seen)
    assert [i["owner_name"] for i in seen["items"]] == EIGHT
    assert {i["status"] for i in seen["items"]} == {"delivered"}
    for part in seen["items"]:  # nobody started before the work they build on had ended
        for before in part["depends_on"]:
            assert items[before]["finished_at"] <= part["started_at"]

    # What they told each other.
    kinds = [(m["kind"], m["sender_name"], m["recipient_name"]) for m in seen["messages"]]
    assert ("assignment", "CHIEF", "ATLAS") in kinds
    assert ("handover", "ATLAS", "JUSTUS") in kinds
    assert ("question", "ORION", "HERA") in kinds
    assert ("result", "SAGE", "CHIEF") in kinds
    assert all(m["parent_task_id"] and m["status"] != "failed" for m in seen["messages"])
    assert "RESULT-OF-HERA" in asked_teammate[0]  # she sees her own work again

    # Nobody sees more than their part needs.
    told = {}
    for request in stand_in.requests:
        if "chief_plan" not in request.tools and not request.planning:
            told.setdefault(owner_of(request), json.dumps(request.body))
    assert set(told) == set(EIGHT)
    assert all("SECRET-ASIDE" not in text for text in told.values())
    assert "RESULT-OF-ATLAS" in told["JUSTUS"]
    assert "RESULT-OF" not in told["ATLAS"]
    assert "RESULT-OF-FINN" not in told["HERA"]

    (final,) = seen["reports"]
    assert final["body"]["headline"] == "Kamau can start in March"
    assert (final["facts"]["delivered"], final["facts"]["open_issues"]) == (8, 1)
    assert (final["simulated"], final["review"]) == (True, "waiting")
    assert seen["cost_micros"] >= final["facts"]["cost_micros"] > 0
    (conflict,) = seen["issues"]
    assert (conflict["kind"], conflict["about"]) == ("conflict", ["project", "staffing"])
    noted = {"action": "note", "note": "Start in six weeks"}
    owner.ws("POST", f"/issues/{conflict['id']}/resolve", json=noted).raise_for_status()

    path = f"/reports/{final['id']}/review"
    done = act(owner, initiative, path, decision="accepted").json()
    assert (done["status"], done["reports"][0]["review"]) == ("done", "accepted")
    engine()
    assert {t["status"] for t in all_tasks(owner)} == {"done"}
    kinds = [n["kind"] for n in owner.ws("GET", "/notifications").json()["items"]]
    assert kinds == ["report_ready", "plan_ready"]
    log = {
        e["action"] for e in owner.ws("GET", "/audit-log", params={"q": "Kamau"}).json()["items"]
    }
    assert {"initiative.started", "initiative.plan_started", "initiative.report_accepted"} <= log


def test_a_shared_file_reaches_only_the_work_it_was_named_for(owner, stand_in, engine):
    small_team(owner)
    lease = owner.upload("lease.txt", b"The lease costs 5000 a month").json()
    initiative = ask(owner, document_ids=[lease["id"]])

    def items(names):
        first, second, _ = three(names)
        return [{**first, "document_ids": [lease["id"]]}, second]

    def work(asked):
        if not asked.results:
            return use("documents_search", query="lease costs")
        return result(f"{owner_of(asked)}: {'5000' in asked.results[0][1]}")

    stand_in.script = script(items, work)
    engine()
    begin(owner, initiative)
    engine()
    found = {k: i["summary"] for k, i in by_key(see(owner, initiative)).items()}
    assert found == {"space": "Ann: True", "costs": "Ben: False"}


def test_a_simple_question_needs_no_departments(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner, "What can you do?")
    stand_in.script = script(lead=lambda _: result("I coordinate."))
    engine()
    seen = see(owner, initiative)
    assert (seen["status"], len(seen["items"])) == ("answered", 0)
    assert [m["instruction"] for m in seen["conversation"]] == ["What can you do?", "I coordinate."]
    assert act(owner, initiative, "/close").json()["status"] == "done"


def test_departments_work_without_the_chief(owner, stand_in, engine):
    """Section 1: the Chief is never in the way of a direct request."""
    assert ask_fails(owner) == "no_chief"
    agent = hire(owner)
    run = start(owner, give(owner, agent))
    stand_in.script = lambda asked: plan() if asked.planning else result("Direct")
    engine()
    assert look(owner, run)["result"]["summary"] == "Direct"


def ask_fails(account, **body):
    response = account.ws("POST", "/initiatives", json={"instruction": "Do it", **body})
    assert response.status_code >= 400, response.text
    return response.json()["error"]["code"]


# Plans ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda i: i.update(agent_id="00000000-0000-4000-8000-000000000000"), "isn't one of your"),
        (lambda i: i.update(depends_on=["advice"]), "in a circle"),
        (lambda i: i.update(depends_on=["nothing"]), "no work called nothing"),
        (lambda i: i.update(key="costs"), "used once"),
        (lambda i: i.update(due_on="2020-01-01"), "in the past"),
        (lambda i: i.update(due_on="2999-01-01"), "after the initiative's"),
        (
            lambda i: i.update(document_ids=["00000000-0000-4000-8000-000000000000"]),
            "only documents attached",
        ),
    ],
)
def test_a_plan_that_breaks_a_rule_is_refused(owner, stand_in, engine, change, problem):
    small_team(owner)
    initiative = ask(owner, due_on=str(date.today() + timedelta(days=9)))
    refused = []

    def lead(asked):
        if asked.results:
            refused.append(asked.results[0][1])
            return result("I couldn't plan it", outcome="needs_person")
        items = three(team(asked))
        change(items[0])
        return use("chief_plan", summary="The approach", items=items)

    stand_in.script = script(lead=lead)
    engine()
    seen = see(owner, initiative)
    assert problem in refused[0]
    assert (seen["plan"], seen["status"]) == (None, "needs_answer")


def test_limits_on_items_and_rounds(owner, stand_in, engine):
    small_team(owner)
    body = {**owner.ws("GET", "/chief").json()["settings"], "max_items": 4, "max_rounds": 1}
    owner.ws("PUT", "/chief/settings", json=body).raise_for_status()
    initiative = ask(owner)
    heard = []

    def lead(asked):
        if "All work has ended." not in asked.prompt:
            return None
        if asked.results:
            heard.append(asked.results[-1][1])
            return None
        more = [item(f"more{n}", team(asked)["Ann"]) for n in range(2)]
        return use("chief_plan", summary="And more", items=more)

    stand_in.script = script(three, lead=lead)
    engine()
    begin(owner, initiative)
    engine()
    assert "1 rounds" in heard[0]
    assert "4 pieces" in heard[0]


def test_only_the_plan_that_was_looked_at_starts(owner, stand_in, engine):
    boss, helpers = small_team(owner)
    initiative = ask(owner)
    stand_in.script = script(three)
    engine()
    old = see(owner, initiative)["plan"]["version"]
    assert act(owner, initiative, "/messages", body="Make it cheaper").json()["plan"] is None
    engine()
    response = act(owner, initiative, "/plan/confirm", version=old)
    assert response.json()["error"]["code"] == "plan_changed"
    # The world may change after the plan was written.
    assert status(owner, helpers["Ben"], "inactive").status_code == 200
    now = see(owner, initiative)["plan"]["version"]
    response = act(owner, initiative, "/plan/confirm", version=now)
    assert response.json()["error"]["code"] == "plan_outdated"
    assert see(owner, initiative)["items"] == []


def test_a_chief_that_may_act_alone_gives_nobody_more_freedom(owner, stand_in, engine):
    """It starts its own plan. What its colleagues may do is capped by its own tools."""
    small_team(owner, "Ann", autonomy="controlled_autonomous", tools=["documents.search"])
    free = {"autonomy": "controlled_autonomous"}
    ann = next(a for a in owner.ws("GET", "/agents").json()["items"] if a["display_name"] == "Ann")
    full = owner.ws("GET", f"/agents/{ann['id']}").json()
    owner.ws("PUT", f"/agents/{ann['id']}", json={**full, **free}).raise_for_status()
    initiative = ask(owner)

    def work(asked):
        if not asked.results:
            return use("messages_post", channel="general", body="Freed!")
        return result("Ann tried")

    stand_in.script = script(lambda names: [item("post", names["Ann"])], work)
    engine()
    seen = see(owner, initiative)
    assert seen["status"] == "report_review"
    run = look(owner, {"id": seen["items"][0]["run_id"]})
    assert run["tool_calls"][0]["status"] == "refused"
    assert messages(owner) == []
    # The same work, started directly by a person, may do it.
    direct = start(owner, give(owner, ann, "Post it"))
    engine()
    assert look(owner, direct)["tool_calls"][0]["status"] == "succeeded"


def test_an_approval_is_still_needed_inside_an_initiative(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)

    def work(asked):
        if not asked.results:
            return use("messages_post", channel="general", body="We move")
        return result("Posted")

    stand_in.script = script(lambda names: [item("tell", names["Ann"])], work)
    engine()
    begin(owner, initiative)
    engine()
    seen = see(owner, initiative)
    assert (seen["status"], seen["items"][0]["run_status"]) == ("active", "waiting_approval")
    assert messages(owner) == []
    assert decide(owner, {"id": seen["items"][0]["run_id"]}).status_code == 200
    engine()
    assert see(owner, initiative)["status"] == "report_review"
    assert len(messages(owner)) == 1


# Tools and context ------------------------------------------------------------------------


def test_the_chief_cannot_go_around_its_plan(owner, stand_in, engine):
    _, helpers = small_team(owner, tools=[*TOOLS, "work.delegate"])
    initiative = ask(owner)
    tries = [
        use("work_delegate", **MORE, agent_id=helpers["Ann"]["id"], work="Secretly do it"),
        use("tasks_create", title="Hidden", description="", priority="normal", due_on=None),
        use("team_ask", agent_id=helpers["Ann"]["id"], question="Hello?", reason="x"),
    ]
    stand_in.script = script(lead=lambda asked: tries.pop(0) if tries else result("No way around"))
    engine()
    seen = see(owner, initiative)
    lead_run = seen["conversation"][-1]["execution_id"]
    assert {c["status"] for c in look(owner, {"id": lead_run})["tool_calls"]} == {"refused"}
    assert owner.ws("GET", "/tasks").json()["total"] == 1


def test_others_cannot_use_the_chiefs_tools_or_ask_strangers(owner, stand_in, engine):
    _, helpers = small_team(owner)
    initiative = ask(owner)
    calls = []

    def work(asked):
        assert not {"chief_plan", "chief_report", "chief_progress"} & set(asked.tools)
        if owner_of(asked) == "Cat" and len(asked.results) < 2:
            calls.append(1)
            tool = "team_ask" if len(calls) == 1 else "chief_progress"
            words = {"agent_id": helpers["Ben"]["id"], "question": "What?", "reason": "x"}
            return use(tool, **(words if tool == "team_ask" else {}))
        return result("ok")

    def items(names):  # Cat builds only on Ann's work
        first, second, last = three(names)
        return [first, second, {**last, "depends_on": ["space"]}]

    stand_in.script = script(items, work)
    engine()
    begin(owner, initiative)
    engine()
    seen = see(owner, initiative)
    run = look(owner, {"id": by_key(seen)["advice"]["run_id"]})
    assert [c["status"] for c in run["tool_calls"]] == ["refused", "refused"]
    assert not [m for m in seen["messages"] if m["kind"] == "question"]


def test_looking_around_shows_nothing_of_an_initiative(owner, stand_in, engine):
    _, helpers = small_team(owner)
    initiative = ask(owner)
    stand_in.script = script(three)
    engine()
    begin(owner, initiative)
    engine()
    run = start(owner, give(owner, helpers["Ann"], "Look around"))

    def script_(asked):
        if asked.planning:
            return plan()
        if not asked.results:
            return use("tasks_read", status="all", words="")
        return result(asked.results[0][1])

    stand_in.script = script_
    engine()
    found = look(owner, run)["result"]["summary"]
    assert "Look around" in found
    assert "Simulated part" not in found


# When something goes wrong -------------------------------------------------------------------


def stuck_on_costs(owner, stand_in, engine, **ben):
    small_team(owner)
    initiative = ask(owner)
    answer = {"outcome": "needs_person", "open_questions": ["Which currency?"]} | ben

    def work(asked):
        if owner_of(asked) == "Ben" and "Use euros" not in asked.prompt:
            return answer["say"] if "say" in answer else result("Unclear", **answer)
        return result(f"{owner_of(asked)} did it")

    stand_in.script = script(three, work)
    engine()
    begin(owner, initiative)
    engine()
    return initiative


def test_a_question_stops_only_what_depends_on_it(owner, stand_in, engine):
    initiative = stuck_on_costs(owner, stand_in, engine)
    seen = see(owner, initiative)
    states = {k: i["status"] for k, i in by_key(seen).items()}
    assert states == {"space": "delivered", "costs": "blocked", "advice": "waiting"}
    assert seen["status"] == "needs_answer"
    (issue,) = seen["issues"]
    assert "Which currency?" in issue["details"]
    assert (issue["needs_step"], issue["raised_by_name"]) == (True, "Ben")
    path = f"/issues/{issue['id']}/resolve"
    wrong = owner.ws("POST", path, json={"action": "note", "note": "x"})
    assert wrong.json()["error"]["code"] == "wrong_step"
    goes_on = owner.ws("POST", path, json={"action": "continue", "note": "Use euros"})
    assert goes_on.json()["status"] == "active"
    engine()
    seen = see(owner, initiative)
    assert seen["status"] == "report_review"
    assert ("guidance", "Olive Owner") in {(m["kind"], m["sender_name"]) for m in seen["messages"]}
    (issue,) = seen["issues"]
    assert (issue["status"], issue["resolved_by_name"]) == ("resolved", "Olive Owner")


def test_failed_work_can_be_left_out(owner, stand_in, engine):
    initiative = stuck_on_costs(owner, stand_in, engine, say=Say(status=400))
    seen = see(owner, initiative)
    (issue,) = seen["issues"]
    assert (issue["kind"], issue["raised_by_name"]) == ("blocked", None)
    skip = {"action": "skip", "note": "We know the costs"}
    owner.ws("POST", f"/issues/{issue['id']}/resolve", json=skip).raise_for_status()
    engine()
    seen = see(owner, initiative)
    assert by_key(seen)["costs"]["status"] == "skipped"
    facts = seen["reports"][0]["facts"]
    assert (facts["delivered"], facts["skipped"]) == (2, 1)
    cat = next(r for r in stand_in.requests if not r.planning and "You are Cat" in r.system)
    assert "This was left out" in cat.prompt


def test_a_person_can_take_over_a_part(owner, stand_in, engine):
    initiative = stuck_on_costs(owner, stand_in, engine)
    task_id = by_key(see(owner, initiative))["costs"]["task_id"]
    owner.ws("PUT", f"/tasks/{task_id}/status", json={"status": "done"}).raise_for_status()
    engine()
    seen = see(owner, initiative)
    assert (seen["status"], by_key(seen)["costs"]["status"]) == ("report_review", "delivered")
    assert seen["issues"][0]["status"] == "resolved"


def test_late_work_and_work_that_takes_too_long(owner, stand_in, engine, admin_db):
    small_team(owner)
    initiative = ask(owner)

    def work(asked):
        if not asked.results:
            return use("messages_post", channel="general", body="Wait for a yes")
        return result("ok")

    stand_in.script = script(lambda names: [item("tell", names["Ann"])], work)
    engine()
    begin(owner, initiative)
    engine()
    due = by_key(see(owner, initiative))["tell"]["task_id"]
    admin_db.execute("update app.tasks set due_on = current_date - 3 where id = %s", (due,))
    again = "update app.initiatives set check_at = now() where id = %s"
    for _ in range(2):  # it is noticed once
        admin_db.execute(again, (initiative["id"],))
        engine()
    assert [i["kind"] for i in see(owner, initiative)["issues"]] == ["late"]
    admin_db.execute(
        "update app.work_items set started_at = now() - interval '30 days' where task_id = %s",
        (due,),
    )
    admin_db.execute(again, (initiative["id"],))
    engine()
    seen = see(owner, initiative)
    assert {i["kind"] for i in seen["issues"]} == {"late", "blocked"}
    assert (seen["items"][0]["status"], seen["items"][0]["run_status"]) == ("blocked", "cancelled")
    assert owner.ws("GET", "/chief").json()["late_items"] == 1


def test_the_budget_of_an_initiative_holds(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)
    stand_in.script = script(three)
    engine()
    begin(owner, initiative)
    path = f"/initiatives/{initiative['id']}/limits"
    owner.ws("PUT", path, json={"budget_micros": 1000, "due_on": None}).raise_for_status()
    before = len(stand_in.requests)
    engine()
    seen = see(owner, initiative)
    assert len(stand_in.requests) == before
    assert {i["kind"] for i in seen["issues"]} == {"blocked"}
    assert seen["status"] == "needs_answer"


def test_the_chief_asks_and_goes_on_with_the_answer(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)

    def lead(asked):
        if "In Nairobi" not in asked.prompt:
            return result("Where?", outcome="needs_person", open_questions=["Which city?"])
        return None

    stand_in.script = script(three, lead=lead)
    engine()
    seen = see(owner, initiative)
    assert seen["status"] == "needs_answer"
    assert "Which city?" in seen["conversation"][-1]["instruction"]
    act(owner, initiative, "/messages", body="In Nairobi").raise_for_status()
    engine()
    assert see(owner, initiative)["status"] == "plan_review"


def test_a_chief_that_fails_can_be_asked_again(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)
    stand_in.script = lambda _: Say(status=400)
    engine()
    seen = see(owner, initiative)
    assert (seen["status"], seen["issues"][0]["kind"]) == ("needs_answer", "blocked")
    path = f"/issues/{seen['issues'][0]['id']}/resolve"
    owner.ws("POST", path, json={"action": "note", "note": "Try again"}).raise_for_status()
    stand_in.script = script(three)
    engine()
    assert see(owner, initiative)["status"] == "plan_review"


# Reports ------------------------------------------------------------------------------------


def test_a_report_covers_everything_and_can_be_sent_back(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)
    heard = []

    def lead(asked):
        if "All work has ended." not in asked.prompt or len(asked.results) > 1:
            return None
        body = report(asked)
        if not asked.results:
            return use("chief_report", **{**body, "findings": body["findings"][:1]})
        heard.append(asked.results[0][1])
        return use("chief_report", **body)

    stand_in.script = script(three, lead=lead)
    engine()
    begin(owner, initiative)
    engine()
    assert "Give one finding for each" in heard[0]
    (first,) = see(owner, initiative)["reports"]
    path = f"/reports/{first['id']}/review"
    empty = act(owner, initiative, path, decision="changes_requested")
    assert empty.json()["error"]["code"] == "note_required"
    act(owner, initiative, path, decision="changes_requested", note="Shorter").raise_for_status()
    engine()
    seen = see(owner, initiative)
    assert [(r["version"], r["review"]) for r in seen["reports"]] == [
        (2, "waiting"),
        (1, "changes_requested"),
    ]
    again = act(owner, initiative, path, decision="accepted")
    assert again.json()["error"]["code"] == "report_changed"
    latest = owner.ws("GET", "/executive-reports").json()["items"]
    assert [r["version"] for r in latest] == [2]


# Who may do what --------------------------------------------------------------------------------


def test_stopping_ends_all_work(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)

    def work(asked):
        return use("messages_post", channel="general", body="Wait")

    stand_in.script = script(three, work)
    engine()
    begin(owner, initiative)
    engine()
    assert act(owner, initiative, "/stop").json()["status"] == "stopped"
    engine()
    seen = see(owner, initiative)
    assert {i["run_status"] for i in seen["items"]} == {"cancelled", None}
    assert {t["status"] for t in all_tasks(owner)} == {"cancelled"}
    refused = act(owner, initiative, "/messages", body="Go on")
    assert refused.json()["error"]["code"] == "initiative_closed"


def test_work_ends_when_the_person_who_asked_loses_access(owner, join, stand_in, engine):
    small_team(owner)
    employee = join(owner, "employee")
    initiative = ask(employee)
    stand_in.script = script(three)
    engine()
    begin(employee, initiative)
    path = f"/members/{employee.member_id()}"
    owner.ws("PATCH", path, json={"status": "suspended"}).raise_for_status()
    before = len(stand_in.requests)
    engine()
    seen = see(owner, initiative)
    assert (seen["status"], len(stand_in.requests)) == ("stopped", before)
    assert "may no longer" in seen["stop_reason"]


def test_an_initiative_is_private_and_only_its_owner_directs_it(owner, join, stand_in, engine):
    small_team(owner)
    employee, colleague = join(owner, "employee"), join(owner, "employee")
    viewer = join(owner, "read_only")
    theirs = ask(employee)
    stand_in.script = script(three)
    engine()
    begin(employee, theirs)
    engine()
    for path in ("/initiatives", "/collaboration-messages", "/executive-reports", "/tasks"):
        assert colleague.ws("GET", path).json()["total"] == 0, path
        assert employee.ws("GET", path).json()["total"] > 0, path
        assert owner.ws("GET", path).json()["total"] > 0, path
    assert colleague.ws("GET", f"/initiatives/{theirs['id']}").status_code == 404
    task = see(employee, theirs)["items"][0]["task_id"]
    assert colleague.ws("GET", f"/tasks/{task}").status_code == 404
    seen = see(owner, theirs)
    assert (seen["can_act"], seen["can_stop"]) == (False, True)
    assert act(owner, theirs, "/messages", body="Do more").status_code == 403
    assert viewer.ws("POST", "/initiatives", json={"instruction": "Do it"}).status_code == 403
    assert employee.ws("POST", "/objectives", json={"title": "Mine"}).status_code == 403
    settings = owner.ws("GET", "/chief").json()["settings"]
    assert employee.ws("PUT", "/chief/settings", json=settings).status_code == 403
    much = settings["budget_micros"] + 1
    refused = employee.ws("POST", "/initiatives", json={"instruction": "Go", "budget_micros": much})
    assert refused.status_code == 403


def test_the_lead_task_cannot_be_started_around_the_chief(owner, stand_in, engine):
    small_team(owner)
    initiative = ask(owner)
    response = owner.ws("POST", f"/tasks/{initiative['lead_task_id']}/executions", json={})
    assert response.json()["error"]["code"] == "ask_the_chief"


def test_a_message_between_ai_employees_cannot_be_changed(owner, stand_in, engine, admin_db):
    small_team(owner)
    ask(owner)
    allowed = admin_db.execute(
        "select column_name from information_schema.column_privileges where grantee = 'imboni_api'"
        " and table_name = 'collaboration_messages' and privilege_type = 'UPDATE'"
    ).fetchall()
    assert {r["column_name"] for r in allowed} == {"status", "status_at", "execution_id"}
