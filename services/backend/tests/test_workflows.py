"""Workflows from drawing to result, with the real engine, database and approvals.

AI answers and outside systems are stand-ins (tests/stand_in.py)."""

import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor

import pytest

import imboni.modules.execution.flows as flows
from tests.stand_in import Say, plan, result
from tests.test_engine import hire, use
from tests.test_tasks import detail, kinds, status
from tests.test_workflow_rules import line, node
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")


def build(account, nodes, edges, name="Offers", **settings):
    """Draws, saves, versions and activates a workflow. Returns it."""
    made = account.add("/workflows", name=name)
    path = f"/workflows/{made['id']}"
    body = {"name": name, "graph": {"nodes": nodes, "edges": edges}, "revision": 1, **settings}
    saved = account.ws("PUT", path, json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["problems"] == []
    versions = account.ws("POST", f"{path}/versions", json={"revision": 2}).json()["versions"]
    active = account.ws("POST", f"{path}/activate", json={"version_id": versions[0]["id"]})
    assert active.status_code == 200, active.text
    return active.json()


def chain(*nodes):
    """Start, these one after another, End."""
    return [*nodes], [line(a["id"], b["id"]) for a, b in zip(nodes, nodes[1:], strict=False)]


def simple(account, *middle, start=None, **more):
    return build(account, *chain(start or node("start"), *middle, node("end")), **more)


def begin(account, workflow, **given):
    return account.add(f"/workflows/{workflow['id']}/runs", input=given)


def look(account, run):
    response = account.ws("GET", f"/workflow-runs/{run['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def step(account, run, node_id):
    return next(s for s in look(account, run)["steps"] if s["node_id"] == node_id)


def do(account, run, action):
    return account.ws("POST", f"/workflow-runs/{run['id']}/{action}")


def answer(account, approval_id, decision="approved", note=""):
    body = {"decision": decision, "note": note}
    return account.ws("POST", f"/approvals/{approval_id}/decision", json=body)


def says(**answers):
    """Each AI employee answers with its own text. The name is in its instructions."""

    def script(asked):
        if asked.planning:
            return plan()
        for name, said in answers.items():
            if name in asked.system.split("\n")[0]:
                return said(asked) if callable(said) else result(said)
        return result()

    return script


def test_acceptance_two_agents_an_approval_a_pause_and_a_recovery(owner, stand_in, engine):
    """Section 6 of prompt 5, in one run."""
    atlas, finn = hire(owner, "Atlas"), hire(owner, "Finn")
    nodes = [
        node("start", fields=[{"key": "customer", "label": "Customer"}]),
        node("ai_agent", "offer", agent_id=atlas["id"], instruction="Offer for {{start.customer}}"),
        node("ai_agent", "budget", agent_id=finn["id"], instruction="Check {{offer.summary}}"),
        node("approval", "agree", title="Send the offer to {{start.customer}}?"),
        node("notification", "tell", message="Agreed: {{budget.summary}}"),
        node("end", "good", message="Offer agreed"),
        node("end", "bad", message="Not agreed", outcome="failure"),
    ]
    edges = [line("start", "offer"), line("offer", "budget"), line("budget", "agree")]
    edges += [line("agree", "tell", "approved"), line("agree", "bad", "rejected")]
    edges += [line("tell", "good")]

    # A mistake is found, and a version with it can't be activated.
    made = owner.add("/workflows", name="Offers")
    path = f"/workflows/{made['id']}"
    broken = {"name": "Offers", "graph": {"nodes": nodes, "edges": edges[:-1]}, "revision": 1}
    draft = owner.ws("PUT", path, json=broken).json()
    assert [p["node_id"] for p in draft["problems"]] == ["tell", "good"]
    first = owner.ws("POST", f"{path}/versions", json={"revision": 2}).json()["versions"][0]
    refused = owner.ws("POST", f"{path}/activate", json={"version_id": first["id"]})
    assert code(refused) == (422, "workflow_has_problems")
    fixed = {**broken, "graph": {"nodes": nodes, "edges": edges}, "revision": 2}
    assert owner.ws("PUT", path, json=fixed).json()["problems"] == []
    second = owner.ws("POST", f"{path}/versions", json={"revision": 3}).json()["versions"][0]
    active = owner.ws("POST", f"{path}/activate", json={"version_id": second["id"]}).json()
    assert (active["status"], active["active_version"]) == ("active", 2)

    down = [True]
    stand_in.script = says(
        Atlas="An offer of 900.",
        Finn=lambda _: Say(status=529) if down[0] else result("900 is within budget."),
    )
    run = begin(owner, active, customer="Kivi Oy")
    assert do(owner, run, "pause").json()["status"] == "paused"
    engine()
    assert {s["status"] for s in look(owner, run)["steps"]} == {"pending"}
    assert do(owner, run, "resume").status_code == 200

    engine()
    failed = look(owner, run)
    assert (failed["status"], failed["can_retry"]) == ("failed", True)
    assert step(owner, run, "offer")["output"]["summary"] == "An offer of 900."
    assert step(owner, run, "budget")["status"] == "failed"
    assert "workflow_failed" in kinds(owner)
    overview = owner.ws("GET", "/workflow-overview").json()
    assert [(f["step_name"], f["failures"]) for f in overview["failing_steps"]] == [("Budget", 1)]

    down[0] = False
    offers = len([r for r in stand_in.requests if "Atlas" in r.system.split("\n")[0]])
    assert do(owner, run, "retry").json()["status"] == "running"
    engine()
    waiting = look(owner, run)
    assert (waiting["status"], waiting["needs_person"]) == ("running", True)
    assert waiting["waiting_on"] == ["Agree"]
    # What was done is not done again.
    assert len([r for r in stand_in.requests if "Atlas" in r.system.split("\n")[0]]) == offers
    question = step(owner, run, "agree")
    assert question["input"]["question"] == "Send the offer to Kivi Oy?"

    assert answer(owner, question["approval_id"], note="Good").status_code == 200
    engine()
    done = look(owner, run)
    assert (done["status"], done["message"]) == ("succeeded", "Offer agreed")
    states = {s["node_id"]: s["status"] for s in done["steps"]}
    assert states.pop("bad") == "skipped"
    assert set(states.values()) == {"succeeded"}
    assert step(owner, run, "agree")["output"]["note"] == "Good"
    assert step(owner, run, "budget")["simulated"] is True
    assert done["cost_micros"] == sum(s["cost_micros"] for s in done["steps"]) > 0
    assert {"system", "person"} == {entry["origin"] for entry in done["log"]}
    notes = owner.ws("GET", "/notifications").json()["items"]
    assert "Agreed: 900 is within budget." in [n["title"] for n in notes]
    overview = owner.ws("GET", "/workflow-overview").json()
    assert (overview["succeeded"], overview["failed"], overview["running"]) == (1, 0, 0)
    assert overview["average_seconds"] >= 0 and overview["cost_micros"] == done["cost_micros"]
    log = owner.ws("GET", "/audit-log", params={"q": "workflow Offers"}).json()["items"]
    assert "task.created" in {e["action"] for e in log}


def test_a_crash_undoes_the_move_and_nothing_happens_twice(
    owner, stand_in, engine, admin_db, monkeypatch
):
    steps = [node("task", "one", title="First", wait=False), node("task", "two", title="Second")]
    run = begin(owner, simple(owner, *steps))
    normal, calls = flows._Mover._create_task, []

    async def crash(self, *args):
        await normal(self, *args)
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("the machine stopped")

    monkeypatch.setattr(flows._Mover, "_create_task", crash)
    with pytest.raises(RuntimeError):
        engine()
    assert owner.ws("GET", "/tasks", params={"view": "all"}).json()["total"] == 0
    # The claim makes sure that it is looked at again.
    admin_db.execute("update app.workflow_runs set check_at = now() where id = %s", (run["id"],))
    engine()
    assert owner.ws("GET", "/tasks", params={"view": "all"}).json()["total"] == 2


def test_conditions_and_joins(owner, engine):
    """Two ways that meet again: the step after them waits for what is still possible."""
    nodes = [
        node("start", fields=[{"key": "amount", "label": "Amount"}]),
        node(
            "transform",
            "tax",
            steps=[
                {
                    "key": "tax",
                    "operation": "multiply",
                    "value": "{{start.amount}}",
                    "argument": "0.24",
                },
                {
                    "key": "total",
                    "operation": "add",
                    "value": "{{start.amount}}",
                    "argument": "{{tax.tax}}",
                },
            ],
        ),
        node(
            "condition",
            "large",
            rules=[{"value": "{{tax.total}}", "operator": "greater_than", "compare": "100"}],
        ),
        node("task", "check", title="Check {{tax.total}}"),
        node("transform", "small", steps=[{"key": "x", "value": "small"}]),
        node("end", message="[{{check.status}}] [{{small.x}}]"),
    ]
    edges = [line("start", "tax"), line("tax", "large"), line("large", "check", "yes")]
    edges += [line("large", "small", "no"), line("check", "end"), line("small", "end")]
    workflow = build(owner, nodes, edges)
    little, much = (begin(owner, workflow, amount=a) for a in ("10", "1000"))
    engine()
    assert look(owner, little)["message"] == "[] [small]"
    waiting = step(owner, much, "check")
    assert (waiting["status"], waiting["input"]["title"]) == ("waiting", "Check 1240")
    assert status(owner, {"id": waiting["task_id"]}, "done").status_code == 200
    engine()
    assert look(owner, much)["message"] == "[done] []"

    wrong = begin(owner, workflow, amount="a lot")
    engine()
    assert "not a number" in step(owner, wrong, "tax")["error"]
    missing = owner.ws("POST", f"/workflows/{workflow['id']}/runs", json={})
    assert code(missing) == (422, "input_missing")


def test_a_failed_branch_does_not_stop_the_other(owner, engine):
    nodes = [node("start"), node("task", "slow", title="Slow work"), node("end", "one")]
    nodes += [
        node(
            "transform",
            "bad",
            steps=[{"key": "x", "operation": "divide", "value": "1", "argument": "0"}],
        ),
        node("end", "two"),
    ]
    edges = [line("start", "slow"), line("slow", "one"), line("start", "bad"), line("bad", "two")]
    run = begin(owner, build(owner, nodes, edges))
    engine()
    seen = look(owner, run)
    assert (seen["status"], seen["steps_failed"], seen["can_retry"]) == ("running", 1, True)
    status(owner, {"id": step(owner, run, "slow")["task_id"]}, "done")
    engine()
    seen = look(owner, run)
    assert (seen["status"], step(owner, run, "one")["status"]) == ("failed", "succeeded")
    assert step(owner, run, "two")["status"] == "pending"


def test_an_unanswered_question_is_asked_again_with_the_answer(owner, stand_in, engine):
    nia = hire(owner)
    run = begin(owner, simple(owner, node("ai_agent", agent_id=nia["id"], instruction="Book it")))
    asks = {"outcome": "needs_person", "open_questions": ["Which day?"]}
    stand_in.script = says(
        Nia=lambda a: (
            result("Booked for Monday.")
            if "Monday" in a.prompt
            else result("I need a day.", **asks)
        )
    )
    engine()
    failed = step(owner, run, "ai_agent")
    assert "Which day?" in failed["error"]
    task = {"id": failed["task_id"]}
    assert detail(owner, task)["status"] == "blocked"
    direct = owner.ws("POST", f"/tasks/{task['id']}/executions", json={})
    assert code(direct) == (409, "workflow_step")
    owner.add(f"/tasks/{task['id']}/comments", body="Monday, please")
    do(owner, run, "retry")
    engine()
    assert look(owner, run)["status"] == "succeeded"
    assert step(owner, run, "ai_agent")["output"]["summary"] == "Booked for Monday."
    assert detail(owner, task)["status"] == "done"


def test_stopping_ends_running_work_and_open_questions(owner, stand_in, engine):
    nia = hire(owner)
    nodes = [node("start"), node("approval", title="Go on?"), node("task", title="Wait for me")]
    nodes += [node("ai_agent", agent_id=nia["id"], instruction="Post it"), node("end")]
    edges = [line("start", n) for n in ("approval", "task", "ai_agent")]
    edges += [line("approval", "end", p) for p in ("approved", "rejected")]
    edges += [line("task", "end"), line("ai_agent", "end")]
    run = begin(owner, build(owner, nodes, edges))
    stand_in.script = says(Nia=lambda _: use("messages_post", channel="general", body="Hi"))
    engine()
    assert do(owner, run, "cancel").json()["status"] == "cancelled"
    engine()
    seen = look(owner, run)
    assert {s["status"] for s in seen["steps"] if s["node_id"] != "start"} == {"cancelled"}
    execution = owner.ws("GET", f"/executions/{step(owner, run, 'ai_agent')['execution_id']}")
    assert execution.json()["status"] == "cancelled"
    approvals = owner.ws("GET", "/approvals").json()["items"]
    assert {a["status"] for a in approvals} == {"withdrawn"} and len(approvals) == 2
    tasks = owner.ws("GET", "/tasks", params={"view": "all"}).json()["items"]
    assert {t["status"] for t in tasks} == {"cancelled"}
    assert code(do(owner, run, "retry")) == (409, "cannot_retry")


def test_pausing_keeps_work_that_was_under_way(owner, stand_in, engine):
    nia = hire(owner)
    steps = [node("ai_agent", agent_id=nia["id"], instruction="x"), node("task", title="After")]
    run = begin(owner, simple(owner, *steps))
    stand_in.script = says(Nia=lambda _: do(owner, run, "pause") and result("Finished anyway."))
    engine()
    assert look(owner, run)["status"] == "paused"
    assert step(owner, run, "ai_agent")["output"]["summary"] == "Finished anyway."
    assert step(owner, run, "task")["status"] == "pending"
    do(owner, run, "resume")
    engine()
    assert step(owner, run, "task")["status"] == "waiting"


def test_a_delay_and_the_time_limit(owner, engine, admin_db):
    run = begin(owner, simple(owner, node("delay", amount=2, unit="days"), run_hours=24))
    engine()
    assert step(owner, run, "delay")["status"] == "waiting"
    admin_db.execute(
        "update app.workflow_steps set wake_at = now() where run_id = %s and wake_at is not null",
        (run["id"],),
    )
    admin_db.execute("update app.workflow_runs set check_at = now() where id = %s", (run["id"],))
    engine()
    assert look(owner, run)["status"] == "succeeded"

    late = begin(owner, simple(owner, node("task", title="Never done"), name="Late"))
    engine()
    admin_db.execute(
        "update app.workflow_runs set deadline = now(), check_at = now() where id = %s",
        (late["id"],),
    )
    engine()
    seen = look(owner, late)
    assert (seen["status"], seen["message"]) == (
        "failed",
        "It took longer than the workflow allows.",
    )
    assert detail(owner, {"id": step(owner, late, "task")["task_id"]})["status"] == "cancelled"
    assert seen["can_retry"]


def hook(account, **more):
    return account.add(
        "/connections", name="Our n8n", url="https://n8n.example.com/webhook/secret-path", **more
    )


def test_sending_outside_needs_approval_of_the_exact_content(owner, engine, receiver, admin_db):
    made = hook(owner)
    connection = made["connection"]
    assert "secret-path" not in str(made) and connection["host"] == "n8n.example.com"
    stored = admin_db.execute(
        "select secret_ciphertext from app.webhook_connections where id = %s", (connection["id"],)
    ).fetchone()
    assert b"secret-path" not in bytes(stored["secret_ciphertext"])
    send = node(
        "integration",
        connection_id=connection["id"],
        payload=[{"key": "total", "value": "{{start.total}}"}],
    )
    start = node("start", fields=[{"key": "total", "label": "Total"}])
    workflow = simple(owner, send, start=start)
    run = begin(owner, workflow, total="900")
    engine()
    assert receiver.received == []
    waiting = step(owner, run, "integration")
    asked = owner.ws("GET", "/approvals").json()["items"][0]
    assert asked["arguments"] == {
        "connection": "Our n8n",
        "host": "n8n.example.com",
        "data": {"total": "900"},
    }
    answer(owner, waiting["approval_id"])
    engine()
    seen = step(owner, run, "integration")
    assert (seen["status"], seen["output"]["response"]) == ("succeeded", "thanks")
    assert seen["simulated"] is True
    [(path, headers, body, raw)] = receiver.received
    assert (path, body["data"]) == ("/webhook/secret-path", {"total": "900"})
    assert headers["Idempotency-Key"] == seen["id"]
    stamp, signature = (p.split("=")[1] for p in headers["X-Imboni-Signature"].split(","))
    expected = hmac.new(made["signing_key"].encode(), f"{stamp}.".encode() + raw, hashlib.sha256)
    assert signature == expected.hexdigest()

    # An approval for the old address doesn't count for a new one.
    second = begin(owner, workflow, total="1")
    engine()
    change = {"name": "Our n8n", "url": "https://elsewhere.example.com/x"}
    owner.ws("PUT", f"/connections/{connection['id']}", json=change).raise_for_status()
    answer(owner, step(owner, second, "integration")["approval_id"])
    engine()
    assert "changed" in step(owner, second, "integration")["error"]
    third = begin(owner, workflow, total="2")
    engine()
    answer(owner, step(owner, third, "integration")["approval_id"], "rejected", "Too early")
    engine()
    assert "Too early" in step(owner, third, "integration")["error"]
    assert len(receiver.received) == 1


def test_sending_again_uses_the_same_key(owner, engine, receiver, admin_db):
    connection = hook(owner, requires_approval=False)["connection"]
    send = node("integration", connection_id=connection["id"])
    run = begin(owner, simple(owner, send))
    receiver.answers = [(503, b""), (0, b"")]
    engine()
    assert step(owner, run, "integration")["status"] == "waiting"  # busy: tried again later
    admin_db.execute(
        "update app.workflow_steps set wake_at = now() where run_id = %s and wake_at is not null",
        (run["id"],),
    )
    admin_db.execute("update app.workflow_runs set check_at = now() where id = %s", (run["id"],))
    engine()
    lost = step(owner, run, "integration")
    assert lost["status"] == "failed" and "may or may not" in lost["error"]
    engine()
    assert len(receiver.received) == 2  # never again by itself
    do(owner, run, "retry")
    engine()
    assert look(owner, run)["status"] == "succeeded"
    assert len({h["Idempotency-Key"] for _, h, _, _ in receiver.received}) == 1


def test_a_crash_while_sending_is_left_to_a_person(owner, engine, receiver, admin_db, monkeypatch):
    connection = hook(owner, requires_approval=False)["connection"]
    run = begin(owner, simple(owner, node("integration", connection_id=connection["id"])))

    async def crash(*_):
        raise RuntimeError("the machine stopped")

    with monkeypatch.context() as patch:
        patch.setattr(flows, "_note_delivery", crash)
        with pytest.raises(RuntimeError):
            engine()
    assert step(owner, run, "integration")["status"] == "sending"
    admin_db.execute(
        "update app.workflow_steps set wake_at = now() where run_id = %s and wake_at is not null",
        (run["id"],),
    )
    admin_db.execute("update app.workflow_runs set check_at = now() where id = %s", (run["id"],))
    engine()
    assert "don't know whether it arrived" in step(owner, run, "integration")["error"]
    assert len(receiver.received) == 1


def test_events_start_workflows_but_never_themselves(owner, engine):
    start = node("event", event="task.created")
    task = node("task", title="Follow up: {{event.title}}", wait=False)
    workflow = simple(owner, task, start=start)
    owner.add("/tasks", title="New customer")
    engine()
    titles = [t["title"] for t in owner.ws("GET", "/tasks").json()["items"]]
    assert sorted(titles) == ["Follow up: New customer", "New customer"]
    starts = owner.ws("GET", f"/workflows/{workflow['id']}").json()["starts"]
    assert [(s["status"], s["reason"]) for s in starts] == [
        ("skipped", "A workflow can't start itself."),
        ("started", ""),
    ]
    by_hand = owner.ws("POST", f"/workflows/{workflow['id']}/runs", json={})
    assert code(by_hand) == (409, "starts_by_itself")


def test_a_chain_of_workflows_ends(owner, engine):
    for n in range(6):
        simple(
            owner,
            node("task", title=f"Made by {n}", wait=False),
            start=node("event", event="task.created"),
            name=f"Flow {n}",
        )
    # Each new task would start every other workflow: 6 + 6*5 + 6*5*4 + … without an end.
    owner.ws("PUT", "/ai/policy", json={})
    owner.add("/tasks", title="Go")
    engine()
    runs = owner.ws("GET", "/workflow-runs", params={"page_size": 100}).json()
    assert runs["total"] == 100  # the plan's daily limit stops even a wide chain


def test_a_schedule_starts_once_and_plans_the_next(owner, engine, admin_db):
    workflow = simple(owner, start=node("schedule", every="day", at="08:00"))
    assert workflow["next_due_at"] is not None
    engine()
    assert owner.ws("GET", "/workflow-runs").json()["total"] == 0
    admin_db.execute(
        "update app.workflow_starts set due_at = now(), check_at = now() where workflow_id = %s",
        (workflow["id"],),
    )
    engine()
    engine()
    runs = owner.ws("GET", "/workflow-runs").json()["items"]
    assert [(r["started_by"], r["status"]) for r in runs] == [("schedule", "succeeded")]
    after = owner.ws("GET", f"/workflows/{workflow['id']}").json()
    assert [s["status"] for s in after["starts"]] == ["waiting", "started"]
    off = owner.ws("PUT", f"/workflows/{workflow['id']}/status", json={"status": "inactive"})
    assert off.json()["next_due_at"] is None


def test_a_run_never_has_more_rights_than_its_person_has_now(owner, join, engine, admin_db):
    boss = join(owner, "administrator")
    workflow = simple(owner, node("delay"), node("task", title="Secretly"), name="Later")
    run = begin(boss, workflow)
    engine()
    owner.ws("PATCH", f"/members/{boss.member_id()}", json={"role_id": owner.role_id("read_only")})
    admin_db.execute(
        "update app.workflow_steps set wake_at = now() where run_id = %s and wake_at is not null",
        (run["id"],),
    )
    admin_db.execute("update app.workflow_runs set check_at = now() where id = %s", (run["id"],))
    engine()
    seen = look(owner, run)
    assert (seen["status"], owner.ws("GET", "/tasks").json()["total"]) == ("cancelled", 0)
    assert "no longer" in seen["message"]


def test_a_workflow_stops_starting_when_its_activator_loses_access(owner, join, engine):
    boss = join(owner, "administrator")
    workflow = simple(boss, start=node("event", event="task.created"))
    owner.ws(
        "PATCH", f"/members/{boss.member_id()}", json={"status": "suspended"}
    ).raise_for_status()
    owner.add("/tasks", title="New customer")
    engine()
    after = owner.ws("GET", f"/workflows/{workflow['id']}").json()
    assert (after["status"], after["runs"]) == ("inactive", 0)
    assert "no longer" in after["starts"][0]["reason"]


def test_delegated_work_has_no_more_freedom_than_either_side(owner, stand_in, engine):
    bo = hire(owner, "Bo", autonomy="controlled_autonomous")
    ann = hire(owner, "Ann", autonomy="assisted", collaborator_ids=[bo["id"]])
    alone = hire(owner, "Cid")
    step_ = node(
        "delegate",
        from_agent_id=ann["id"],
        agent_id=bo["id"],
        instruction="Post it",
        deliverable="A message",
    )
    wrong = {**step_, "agent_id": alone["id"]}
    graph = dict(zip(("nodes", "edges"), chain(node("start"), wrong, node("end")), strict=True))
    found = owner.ws("POST", "/workflows/check", json={"graph": graph}).json()
    assert "don't work together" in str(found)

    run = begin(owner, simple(owner, step_))
    seen = []

    def script(asked):
        seen.append(asked)
        if asked.planning:
            return plan()
        return (
            result("Couldn't post.")
            if asked.results
            else use("messages_post", channel="general", body="Hi")
        )

    stand_in.script = script
    engine()
    assert look(owner, run)["status"] == "succeeded"
    assert "Ann passes this task on to you" in seen[0].prompt
    assert "messages_post" not in seen[-1].tools  # Ann may only prepare work
    channel = owner.ws("GET", "/channels").json()[0]["id"]
    assert owner.ws("GET", f"/channels/{channel}/messages").json()["items"] == []


def test_an_ai_employee_can_start_a_workflow_with_approval(owner, stand_in, engine):
    workflow = simple(
        owner,
        node("task", title="Welcome {{start.name}}", wait=False),
        start=node("start", fields=[{"key": "name", "label": "Name"}]),
        name="Welcome",
    )
    nia = hire(owner, tools=["workflows.run"])
    task = owner.add("/tasks", title="Greet them", assignee_agent_id=nia["id"])
    execution = owner.ws("POST", f"/tasks/{task['id']}/executions", json={}).json()
    stand_in.script = says(
        Nia=lambda a: (
            result("Started.")
            if a.results
            else use("workflows_run", workflow="welcome", values=[{"key": "name", "value": "Eve"}])
        )
    )
    engine()
    assert owner.ws("GET", "/workflow-runs").json()["total"] == 0
    calls = owner.ws("GET", f"/executions/{execution['id']}").json()["tool_calls"]
    answer(owner, calls[0]["approval_id"])
    engine()
    [run] = owner.ws("GET", "/workflow-runs", params={"workflow_id": workflow["id"]}).json()[
        "items"
    ]
    assert (run["started_by"], run["started_by_agent_name"]) == ("agent", "Nia")
    assert "Welcome Eve" in [t["title"] for t in owner.ws("GET", "/tasks").json()["items"]]


def test_someone_else_has_to_decide(owner, join, engine):
    second = join(owner, "administrator")
    question = node("approval", title="Pay it?", someone_else=True, wait_hours=1)
    nodes = [node("start"), question, node("end", "paid"), node("end", "not")]
    edges = [line("start", "approval"), line("approval", "paid", "approved")]
    run = begin(owner, build(owner, nodes, [*edges, line("approval", "not", "rejected")]))
    engine()
    approval = step(owner, run, "approval")["approval_id"]
    assert answer(owner, approval).status_code == 403
    alone = owner.ws("POST", f"/approvals/{approval}/withdraw")
    assert alone.status_code in (404, 405, 409)
    assert answer(second, approval, "rejected").status_code == 200
    engine()
    assert step(owner, run, "not")["status"] == "succeeded"
    assert step(owner, run, "paid")["status"] == "skipped"


def test_no_answer_in_time_counts_as_no(owner, engine, admin_db):
    nodes = [
        node("start"),
        node("approval", title="Pay it?", wait_hours=1),
        node("end", "a"),
        node("end", "b"),
    ]
    edges = [
        line("start", "approval"),
        line("approval", "a", "approved"),
        line("approval", "b", "rejected"),
    ]
    run = begin(owner, build(owner, nodes, edges))
    engine()
    admin_db.execute(
        "update app.approvals set expires_at = now() where workflow_run_id = %s", (run["id"],)
    )
    engine()
    assert step(owner, run, "approval")["output"]["note"] == "No answer in time."
    assert step(owner, run, "b")["status"] == "succeeded"


def test_the_budget_of_a_run_stops_its_ai_work(owner, stand_in, engine):
    nia = hire(owner)
    workflow = simple(
        owner, node("ai_agent", agent_id=nia["id"], instruction="x"), budget_micros=1000
    )
    run = begin(owner, workflow)
    engine()
    assert step(owner, run, "ai_agent")["status"] == "failed"
    assert stand_in.requests == []


def test_who_may_see_start_and_build(owner, join):
    workflow = simple(owner, node("task", title="Count"))
    worker, reader = join(owner, "employee"), join(owner, "read_only")
    assert [w["name"] for w in worker.ws("GET", "/workflows").json()["items"]] == ["Offers"]
    seen = worker.ws("GET", f"/workflows/{workflow['id']}").json()
    assert (seen["draft"]["nodes"], seen["versions"], seen["can_edit"]) == ([], [], False)
    assert worker.ws("POST", "/workflows", json={"name": "Mine"}).status_code == 403
    assert reader.ws("GET", "/workflows").json()["total"] == 0
    assert reader.ws("POST", f"/workflows/{workflow['id']}/runs", json={}).status_code == 403
    mine, others = begin(worker, workflow), begin(owner, workflow)
    assert worker.ws("GET", "/workflow-runs").json()["total"] == 1
    assert worker.ws("GET", f"/workflow-runs/{others['id']}").status_code == 404
    assert do(worker, mine, "pause").status_code == 200
    assert do(owner, mine, "cancel").status_code == 200
    for path in ("/connections", "/workflows/check"):
        assert worker.ws("POST", path, json={"name": "xx", "graph": {}}).status_code == 403
    owner.ws("PUT", f"/workflows/{workflow['id']}/status", json={"status": "inactive"})
    assert worker.ws("GET", "/workflows").json()["total"] == 0


def test_a_department_manager_only_changes_workflows_of_that_department(owner, join):
    mine, other = (owner.add("/departments", name=n)["id"] for n in ("Shops", "Stores"))
    manager = join(owner, "department_manager", mine)
    ours = manager.add("/workflows", name="Ours", department_id=mine)
    body = {"name": "Ours", "department_id": other, "graph": {}, "revision": 1}
    assert manager.ws("PUT", f"/workflows/{ours['id']}", json=body).status_code == 403
    theirs = owner.add("/workflows", name="Theirs", department_id=other)
    body = {**body, "name": "Theirs"}
    assert manager.ws("PUT", f"/workflows/{theirs['id']}", json=body).status_code == 403
    assert manager.ws("POST", "/workflows", json={"name": "All"}).status_code == 403


def test_two_people_can_not_undo_each_others_changes(owner):
    made = owner.add("/workflows", name="Offers")
    path, body = f"/workflows/{made['id']}", {"name": "Offers", "graph": {}, "revision": 1}
    assert owner.ws("PUT", path, json=body).status_code == 200
    assert code(owner.ws("PUT", path, json=body)) == (409, "changed_meanwhile")


def test_plan_limits(owner, admin_db):
    code_ = f"tiny{owner.workspace[:8]}"
    admin_db.execute(
        "insert into app.plans (code, name, max_users, max_agents, max_storage_mb, trial_days,"
        " max_workflows, max_workflow_runs_per_day) values (%s, %s, 5, 5, 5, 0, 1, 1)",
        (code_, code_),
    )
    admin_db.execute(
        "update app.subscriptions set plan_code = %s where tenant_id = %s", (code_, owner.workspace)
    )
    workflow = simple(owner)
    begin(owner, workflow)
    again = owner.ws("POST", f"/workflows/{workflow['id']}/runs", json={})
    assert code(again) == (429, "workflow_run_limit_reached")
    second = owner.add("/workflows", name="Second")
    path = f"/workflows/{second['id']}"
    version = owner.ws("POST", f"{path}/versions", json={"revision": 1}).json()["versions"][0]
    more = owner.ws("POST", f"{path}/activate", json={"version_id": version["id"]})
    assert code(more) == (409, "workflow_limit_reached")


def test_two_starts_at_once_respect_the_limit(owner, admin_db, engine):
    workflow = simple(owner)
    path = f"/workflows/{workflow['id']}/runs"
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: owner.ws("POST", path, json={}).status_code, range(4)))
    assert answers == [201] * 4
    engine()
    assert {r["status"] for r in owner.ws("GET", "/workflow-runs").json()["items"]} == {"succeeded"}


def test_ai_work_searches_only_the_files_of_its_task(owner, stand_in, engine):
    nia = hire(owner)
    given = owner.upload("offer.txt", b"The discount is 7 percent.").json()
    owner.upload("salaries.txt", b"The discount for directors is 99 percent.")
    task = owner.add("/tasks", title="Find the discount", assignee_agent_id=nia["id"])
    owner.add(f"/tasks/{task['id']}/documents", document_id=given["id"], kind="attachment")
    owner.ws("POST", f"/tasks/{task['id']}/executions", json={}).raise_for_status()
    stand_in.script = says(
        Nia=lambda a: (
            result("7 percent.") if a.results else use("documents_search", query="discount")
        )
    )
    engine()
    last = stand_in.requests[-1]
    assert "7 percent" in str(last.results) and "99 percent" not in str(last.results)
    assert "offer.txt" in last.prompt


def test_ai_work_that_needs_approval_is_decided_by_the_person_it_worked_for(
    owner, stand_in, engine
):
    nia = hire(owner)
    task = owner.add(
        "/tasks", title="Write it", assignee_agent_id=nia["id"], requires_approval=True
    )
    owner.ws("POST", f"/tasks/{task['id']}/executions", json={}).raise_for_status()
    stand_in.script = says(Nia="Written.")
    engine()
    seen = detail(owner, task)
    assert seen["status"] == "in_review"
    assert answer(owner, seen["approval_id"]).status_code == 200
    assert detail(owner, task)["status"] == "done"
