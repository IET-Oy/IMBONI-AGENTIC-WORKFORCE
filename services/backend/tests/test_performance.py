"""Figures come from real records, and say so when there are none."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from imboni.modules.performance.kpis import period_start
from tests.test_workforce import READY
from tests.test_workspace import code

NOW = datetime.now(UTC)


def see(account, **params):
    response = account.ws("GET", "/performance", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def measure(seen, name):
    return next(m for m in seen["measures"] if m["code"] == name)


def value(seen, name):
    return measure(seen, name)["value"]


def rows(account, name, **params):
    params = {"measure": name, **params}
    return account.ws("GET", "/performance/records", params=params).json()["items"]


def finished(account, admin_db, title="Task", *, days=1, took=1, **changes):
    """A task as it looks after it was done `days` ago. Times can't be set over the API."""
    task = account.add(
        "/tasks",
        title=title,
        **{k: changes.pop(k) for k in list(changes) if k.endswith("_id")},
    )
    done = NOW - timedelta(days=days)
    values = {
        "status": "done",
        "created_at": done - timedelta(hours=took + 1),
        "started_at": done - timedelta(hours=1),
        "completed_at": done,
        **changes,
    }
    sets = ", ".join(f"{name} = %({name})s" for name in values)
    # Twice: the database notes a start by itself when the status changes.
    for _ in range(2):
        admin_db.execute(
            f"update app.tasks set {sets} where id = %(id)s", {**values, "id": task["id"]}
        )
    return task["id"]


def run(admin_db, account, agent, task, status="succeeded", *, cost=None, days=1, **more):
    made, when = uuid4(), NOW - timedelta(days=days)
    values = (made, account.workspace, task, agent["id"], agent["department_id"], made, account.id)
    admin_db.execute(
        "insert into app.executions (id, tenant_id, task_id, agent_id, department_id, root_id,"
        " requested_by, complexity, status, finished_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, 'simple', %s, %s)",
        (*values, status, when),
    )
    if cost is not None:
        admin_db.execute(
            "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by,"
            " agent_id, department_id, execution_id, cost_micros, created_at, simulated)"
            " values (%s, 'work', 'openai', 'x', %s, %s, %s, %s, %s, %s, %s)",
            (
                account.workspace,
                account.id,
                agent["id"],
                agent["department_id"],
                made,
                cost,
                when,
                more.get("simulated", False),
            ),
        )
    return made


def nia(account, **changes):
    return account.add("/agents", **{**READY, **changes}, activate=True)


def test_without_records_there_are_no_figures(owner):
    seen = see(owner)
    assert (value(seen, "tasks_completed"), len(seen["measures"])) == (0, 9)
    others = [m for m in seen["measures"] if m["code"] != "tasks_completed"]
    assert [(m["value"], m["sample"]) for m in others] == [(None, 0)] * 8
    assert all(m["how"] for m in seen["measures"])
    assert seen["alerts"] == []
    assert len(seen["points"]) == 30


def test_figures_are_counted_from_tasks(owner, admin_db):
    today = NOW.date()
    finished(owner, admin_db, "In time", due_on=today, took=2)
    finished(owner, admin_db, "Late", due_on=today - timedelta(days=9), took=4)
    finished(owner, admin_db, "Accepted", requires_approval=True, took=6)
    finished(owner, admin_db, "Redone", requires_approval=True, rework_count=2, started_at=None)
    finished(owner, admin_db, "Long ago", days=40)
    owner.add("/tasks", title="Waiting")
    seen = see(owner)
    assert value(seen, "tasks_completed") == 4
    assert (value(seen, "on_time_rate"), measure(seen, "on_time_rate")["sample"]) == (50, 2)
    assert measure(seen, "on_time_rate")["missing"] == ["2 finished tasks have no due date."]
    assert value(seen, "first_time_rate") == 50
    assert value(seen, "rework_rate") == 25
    # The middle of 2, 4 and 6 hours.
    assert value(seen, "response_hours") == pytest.approx(4, abs=0.01)
    assert measure(seen, "response_hours")["missing"] == [
        "1 task hasn't been started yet.",
        "1 older task has no recorded start.",
    ]
    assert measure(seen, "tasks_completed")["before"] == 1  # the 30 days before
    assert sum(p["tasks_completed"] for p in seen["points"]) == 4
    alone = see(owner, compare="none")
    assert (alone["compared_with"], measure(alone, "tasks_completed")["before"]) == (None, None)

    assert {r["title"] for r in rows(owner, "rework_rate")} == {
        "In time",
        "Late",
        "Accepted",
        "Redone",
    }
    late = rows(owner, "on_time_rate", problems_only=True)
    assert [(r["type"], r["title"], r["good"]) for r in late] == [("task", "Late", False)]
    assert [r["value"] for r in rows(owner, "first_time_rate", q="redone")] == [2]


def test_the_days_are_the_companys(owner, admin_db):
    admin_db.execute(
        "update app.company_settings set timezone = 'Pacific/Kiritimati' where tenant_id = %s",
        (owner.workspace,),
    )
    # 11:00 UTC is already the next day there.
    at = datetime(2026, 3, 1, 11, tzinfo=UTC)
    finished(
        owner, admin_db, completed_at=at, created_at=at, started_at=at, due_on=date(2026, 3, 1)
    )
    first = see(owner, since="2026-03-01", until="2026-03-01")
    second = see(owner, since="2026-03-02", until="2026-03-02")
    assert (value(first, "tasks_completed"), value(second, "tasks_completed")) == (0, 1)
    assert value(second, "on_time_rate") == 0
    year = see(owner, since="2026-01-01", until="2026-04-30")
    assert year["points_are"] == "weeks"
    assert {date.fromisoformat(p["day"]).weekday() for p in year["points"]} == {0}
    assert sum(p["tasks_completed"] for p in year["points"]) == 1


def test_ai_work_and_its_cost(owner, admin_db):
    department = owner.add("/departments", name="Field")["id"]
    agent = nia(owner, department_id=department)
    task = finished(
        owner, admin_db, "Count", assignee_agent_id=agent["id"], department_id=department
    )
    run(admin_db, owner, agent, task, cost=3_000_000)
    failed = run(admin_db, owner, agent, task, "failed", cost=1_000_000, simulated=True)
    run(admin_db, owner, agent, task, "cancelled")
    finished(owner, admin_db, "By a person")
    company, place, one = (
        see(owner),
        see(owner, department_id=department),
        see(owner, agent_id=agent["id"]),
    )
    assert [s["scope"] for s in (company, place, one)] == ["company", "department", "agent"]
    assert (value(company, "failure_rate"), value(company, "ai_cost")) == (50, 4)
    assert (value(company, "cost_per_task"), value(one, "cost_per_task")) == (2, 4)
    assert "stand-in" in measure(one, "ai_cost")["missing"][0]
    assert "stopped by a person" in measure(one, "failure_rate")["missing"][0]
    shares = {s["name"]: s["values"]["tasks_completed"] for s in company["breakdown"]}
    assert (shares["Field"], shares["No department"]) == (1, 1)
    assert [s["name"] for s in place["breakdown"]] == ["Nia"]
    assert (one["breakdown_by"], one["breakdown"]) == (None, [])
    assert [a["kind"] for a in one["alerts"]] == ["failed_runs"]
    records = rows(owner, "failure_rate", problems_only=True)
    assert [(r["type"], r["id"]) for r in records] == [("run", str(failed))]
    assert [r["value"] for r in rows(owner, "ai_cost", agent_id=agent["id"])] in ([3, 1], [1, 3])


def test_approval_delays(owner, join, admin_db):
    asker = join(owner, "employee")
    done = asker.add("/approvals", title="Buy chairs")
    asker.add("/approvals", title="Still waiting")
    admin_db.execute(
        "update app.approvals set created_at = now() - interval '36 hours' where tenant_id = %s",
        (owner.workspace,),
    )
    owner.ws("POST", f"/approvals/{done['id']}/decision", json={"decision": "rejected"})
    seen = see(owner)
    assert value(seen, "approval_hours") == pytest.approx(36, abs=0.1)
    assert measure(seen, "approval_hours")["missing"] == ["1 request still waits for a decision."]
    assert [a["kind"] for a in seen["alerts"]] == ["waiting_approvals"]


def test_kpis_against_their_targets(owner, admin_db):
    department = owner.add(
        "/departments",
        name="Field",
        kpis=[
            {"name": "Speed", "measure": "on_time_rate", "goal": 90, "period": "yearly"},
            {"name": "Volume", "measure": "tasks_completed", "goal": 5, "period": "yearly"},
            {"name": "Visits", "goal": 10, "period": "monthly"},
            {"name": "Mood", "target": "People are happy", "period": "monthly"},
        ],
    )
    today = datetime.now(UTC).date()
    task = finished(owner, admin_db, department_id=department["id"], due_on=today - timedelta(9))
    admin_db.execute("update app.tasks set completed_at = now() where id = %s", (task,))

    def states():
        return {k["name"]: k["state"] for k in see(owner)["kpis"] if k["owner_name"] == "Field"}

    assert states() == {
        "Speed": "off_target",
        "Volume": "running",
        "Visits": "no_data",
        "Mood": "no_data",
    }
    assert "kpis_off_target" in {a["kind"] for a in see(owner)["alerts"]}
    kpis = {k["name"]: k["id"] for k in department["kpis"]}
    body = {"department_id": department["id"], "measured_on": str(today), "source": "The CRM"}

    def record(name, number, **more):
        sent = {**body, "kpi_id": kpis[name], "value": number, **more}
        return owner.ws("POST", "/performance/kpi-results", json=sent)

    assert record("Visits", 8).status_code == 201
    assert states()["Visits"] == "off_target"
    assert record("Visits", 12).json()["recorded_by_name"] == "Olive Owner"
    assert record("Mood", 7).status_code == 201
    assert (states()["Visits"], states()["Mood"]) == ("on_target", "not_comparable")
    seen = next(k for k in see(owner)["kpis"] if k["name"] == "Visits")
    assert "The CRM" in seen["note"]
    where = {"kpi_id": kpis["Visits"], "owner_id": department["id"]}
    history = owner.ws("GET", "/performance/kpi-results", params=where).json()["items"]
    assert [h["value"] for h in history] == [12, 8]  # both are kept

    assert code(record("Speed", 100)) == (409, "kpi_measured")
    assert code(record("Visits", 1, kpi_id=str(uuid4()))) == (404, "kpi_not_found")
    later = str(today + timedelta(days=2))
    assert code(record("Visits", 1, measured_on=later)) == (422, "in_the_future")
    assert record("Visits", 1, source="").status_code == 422
    entry = owner.ws("GET", "/audit-log", params={"action": "kpi_result.recorded"}).json()
    assert entry["total"] == 3

    renamed = {**owner.ws("GET", f"/departments/{department['id']}").json()}
    renamed["kpis"][2]["name"] = "Customer visits"
    owner.ws("PUT", f"/departments/{department['id']}", json=renamed).raise_for_status()
    assert states()["Customer visits"] == "on_target"  # the results stay with it


def test_a_role_sees_only_what_it_may(owner, join, admin_db):
    finished(owner, admin_db, "Private matter")
    reader = join(owner, "employee")
    role = owner.add("/roles", name="Figures", permissions=["reports.read"])["id"]
    member = f"/members/{reader.member_id()}"
    owner.ws("PATCH", member, json={"role_id": role}).raise_for_status()
    assert value(see(reader), "tasks_completed") == 1
    for name in ("tasks_completed", "approval_hours", "ai_cost"):
        refused = reader.ws("GET", "/performance/records", params={"measure": name})
        assert code(refused) == (403, "not_allowed")
    assert not any(k["can_record"] for k in see(reader)["kpis"])
    department = next(d for d in owner.ws("GET", "/departments").json() if d["status"] == "active")
    body = {
        "department_id": department["id"],
        "kpi_id": str(uuid4()),
        "value": 1,
        "measured_on": "2026-01-01",
        "source": "Me",
    }
    refused = reader.ws("POST", "/performance/kpi-results", json=body)
    assert code(refused) == (403, "not_allowed")
    none = owner.add("/roles", name="Nothing", permissions=["tasks.read"])["id"]
    owner.ws("PATCH", member, json={"role_id": none}).raise_for_status()
    assert code(reader.ws("GET", "/performance")) == (403, "not_allowed")


def test_someone_elses_initiative_stays_out_of_the_records(owner, join, admin_db):
    lead = finished(owner, admin_db, "Secret plan")
    agent = nia(owner)
    made = uuid4()
    admin_db.execute(
        "insert into app.initiatives (id, tenant_id, title, requested_by, chief_agent_id,"
        " lead_task_id, budget_micros, check_at) values (%s, %s, 'Secret plan', %s, %s, %s, 1000, null)",
        (made, owner.workspace, owner.id, agent["id"], lead),
    )
    admin_db.execute("update app.tasks set initiative_id = %s where id = %s", (made, lead))
    role = owner.add("/roles", name="Figures", permissions=["reports.read", "tasks.read"])["id"]
    reader = join(owner, "employee")
    member = f"/members/{reader.member_id()}"
    owner.ws("PATCH", member, json={"role_id": role}).raise_for_status()
    assert rows(reader, "tasks_completed") == []
    assert len(rows(owner, "tasks_completed")) == 1


def test_a_period_has_to_make_sense(owner):
    for wrong in (
        {"since": "2026-01-01"},
        {"since": "2026-02-01", "until": "2026-01-01"},
        {"since": "2024-01-01", "until": "2026-01-01"},
        {"department_id": str(uuid4()), "agent_id": str(uuid4())},
    ):
        assert code(owner.ws("GET", "/performance", params=wrong)) == (422, "invalid_period")


def test_a_period_starts_on_its_first_day():
    day = date(2026, 8, 19)  # a Wednesday
    starts = [period_start(p, day) for p in ("daily", "weekly", "monthly", "quarterly", "yearly")]
    assert starts == [
        day,
        date(2026, 8, 17),
        date(2026, 8, 1),
        date(2026, 7, 1),
        date(2026, 1, 1),
    ]


def test_work_that_is_sent_back_counts_as_rework(owner, join):
    worker = join(owner, "employee")
    task = owner.add("/tasks", title="Draft", assignee_member_id=worker.member_id())
    path = f"/tasks/{task['id']}/status"
    for step in ("in_progress", "done", "open", "in_progress", "done"):
        assert worker.ws("PUT", path, json={"status": step}).status_code == 200, step
    seen = see(owner)
    assert (value(seen, "rework_rate"), value(seen, "tasks_completed")) == (100, 1)
    assert measure(seen, "response_hours")["sample"] == 1
