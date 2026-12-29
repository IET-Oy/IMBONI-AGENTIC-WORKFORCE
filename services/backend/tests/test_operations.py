"""The operational workspace: departments, AI employees, tasks, channels, files, approvals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from tests.test_workspace import code

AGENT = {"display_name": "Ada", "hashtag": "ada", "job_title": "Analyst"}


def test_department_lifecycle(owner):
    department = owner.add("/departments", name="Sales", manager_member_id=owner.member_id())
    assert department["manager_name"] == "Olive Owner"
    assert code(owner.ws("POST", "/departments", json={"name": "SALES"})) == (409, "name_taken")
    path = f"/departments/{department['id']}"
    assert owner.ws("PUT", path, json={"name": "Sales", "is_archived": True}).status_code == 200
    late = {"title": "Late", "department_id": department["id"]}
    assert code(owner.ws("POST", "/tasks", json=late)) == (422, "department_archived")


def test_agent_keeps_its_id_when_everything_else_changes(owner):
    agent = owner.add("/agents", **AGENT)
    changed = {**AGENT, "display_name": "Zed", "hashtag": "ZED", "job_title": "Closer"}
    saved = owner.ws("PUT", f"/agents/{agent['id']}", json=changed).json()
    assert (saved["id"], saved["display_name"], saved["hashtag"]) == (agent["id"], "Zed", "zed")
    owner.add("/agents", **AGENT)
    assert code(owner.ws("POST", "/agents", json={**AGENT, "hashtag": "zed"})) == (
        409,
        "hashtag_taken",
    )
    assert owner.ws("GET", "/agents", params={"q": "#zed"}).json()["total"] == 1


@pytest.mark.parametrize("change", [{"status": "active"}, {"hashtag": "no spaces"}])
def test_agent_cannot_be_activated_or_misnamed(owner, change):
    assert owner.ws("POST", "/agents", json={**AGENT, **change}).status_code == 422


def test_agent_limit_holds_under_concurrency_and_archiving_frees_a_place(owner, admin_db):
    code_ = f"t{owner.workspace[:8]}".replace("-", "")
    admin_db.execute(
        "insert into app.plans (code, name, max_users, max_agents) values (%s, 'Test', 10, 2)",
        (code_,),
    )
    admin_db.execute(
        "update app.subscriptions set plan_code = %s where tenant_id = %s",
        (code_, owner.workspace),
    )
    with ThreadPoolExecutor(5) as pool:
        results = list(
            pool.map(
                lambda n: owner.ws("POST", "/agents", json={**AGENT, "hashtag": f"a{n}"}),
                range(5),
            )
        )
    assert sorted(r.status_code for r in results) == [201, 201, 409, 409, 409]
    first = next(r.json() for r in results if r.status_code == 201)
    owner.ws("PUT", f"/agents/{first['id']}", json={**first, "status": "archived"})
    owner.add("/agents", **AGENT)
    assert code(
        owner.ws("PUT", f"/agents/{first['id']}", json={**first, "status": "inactive"})
    ) == (409, "agent_limit_reached")


def test_task_rights(owner, join):
    worker, bystander = join(owner, "employee"), join(owner, "employee")
    viewer = join(owner, "read_only")
    task = owner.add("/tasks", title="Call client", assignee_member_id=worker.member_id())
    path = f"/tasks/{task['id']}"
    done = {"status": "done"}
    for person in (bystander, viewer):
        assert code(person.ws("PUT", f"{path}/status", json=done)) == (403, "not_allowed")
    assert code(worker.ws("PUT", path, json={"title": "Mine now"})) == (403, "not_allowed")
    assert code(viewer.ws("POST", "/tasks", json={"title": "No"})) == (403, "not_allowed")
    finished = worker.ws("PUT", f"{path}/status", json=done).json()
    assert finished["completed_at"]
    reopened = worker.ws("PUT", f"{path}/status", json={"status": "open"}).json()
    assert reopened["completed_at"] is None
    own = worker.add("/tasks", title="My own")
    assert worker.ws("PUT", f"/tasks/{own['id']}", json={"title": "Renamed"}).status_code == 200


def test_task_views_and_overdue_use_the_company_date(owner):
    body = owner.ws("GET").json()
    # Always at least a calendar day ahead of UTC or level with it.
    owner.ws("PUT", json={**body, "timezone": "Pacific/Kiritimati"})
    today = (datetime.now(UTC) + timedelta(hours=14)).date()
    owner.add("/tasks", title="Late", due_on=str(today - timedelta(days=1)))
    owner.add("/tasks", title="Today", due_on=str(today), assignee_member_id=owner.member_id())
    finished = owner.add("/tasks", title="Finished", due_on=str(today - timedelta(days=9)))
    owner.ws("PUT", f"/tasks/{finished['id']}/status", json={"status": "done"})

    def titles(**p):
        return [t["title"] for t in owner.ws("GET", "/tasks", params=p).json()["items"]]

    assert titles() == ["Late", "Today"]
    assert titles(view="overdue") == ["Late"]
    assert titles(view="mine") == ["Today"]
    assert titles(view="all", status="done") == ["Finished"]
    board = owner.ws("GET", "/dashboard").json()
    assert (board["tasks_active"], board["tasks_overdue"]) == (2, 1)
    assert len(board["task_trend"]) == 14
    assert board["task_trend"][-1] == {"day": str(today), "created": 3, "completed": 1}


def test_messages_page_backwards_and_stop_when_archived(owner, join):
    channel = owner.ws("GET", "/channels").json()[0]
    path = f"/channels/{channel['id']}"
    for n in range(53):
        owner.add(f"{path}/messages", body=f"m{n}")
    first = owner.ws("GET", f"{path}/messages").json()
    assert (first["items"][0]["body"], len(first["items"]), first["has_more"]) == ("m52", 50, True)
    rest = owner.ws("GET", f"{path}/messages", params={"before": first["items"][-1]["id"]}).json()
    assert ([m["body"] for m in rest["items"]], rest["has_more"]) == (["m2", "m1", "m0"], False)
    viewer = join(owner, "read_only")
    assert viewer.ws("GET", f"{path}/messages").status_code == 200
    assert code(viewer.ws("POST", f"{path}/messages", json={"body": "hi"})) == (403, "not_allowed")
    owner.ws("PATCH", path, json={"description": "", "is_archived": True})
    assert code(owner.ws("POST", f"{path}/messages", json={"body": "hi"})) == (
        409,
        "channel_archived",
    )


def test_document_round_trip(owner, join):
    content = bytes(range(256)) * 40
    name = "Plan ä <b> 100%.html"
    document = owner.upload(name, content)
    assert document.status_code == 201, document.text
    body = document.json()
    assert (body["name"], body["size_bytes"]) == (name, len(content))
    got = owner.ws("GET", f"/documents/{body['id']}/content")
    assert got.content == content
    assert got.headers["content-type"] == "application/octet-stream"
    assert got.headers["content-disposition"].startswith("attachment;")
    colleague = join(owner, "employee")
    assert code(colleague.ws("DELETE", f"/documents/{body['id']}")) == (403, "not_allowed")
    assert owner.ws("DELETE", f"/documents/{body['id']}").status_code == 204
    assert owner.ws("GET", f"/documents/{body['id']}/content").status_code == 404


def test_document_limits(owner, admin_db):
    assert code(owner.upload(content=b"")) == (422, "empty_file")
    assert code(owner.upload(content=b"x" * (20 * 1024 * 1024 + 1))) == (413, "file_too_large")
    plan = f"s{owner.workspace[:8]}"
    admin_db.execute(
        "insert into app.plans (code, name, max_users, max_storage_mb) values (%s, 'Tiny', 9, 1)",
        (plan,),
    )
    admin_db.execute(
        "update app.subscriptions set plan_code = %s where tenant_id = %s", (plan, owner.workspace)
    )
    big = b"x" * 700_000
    assert owner.upload(content=big).status_code == 201
    assert code(owner.upload(content=big)) == (409, "storage_limit_reached")
    # The refused file must not be left behind in storage.
    stored = admin_db.execute(
        "select count(*) as n from storage.objects where name like %s", (f"{owner.workspace}/%",)
    ).fetchone()
    assert stored["n"] == 1


def test_nobody_approves_their_own_request(owner, join, admin_db):
    mine = owner.add("/approvals", title="Pay invoice")["id"]
    approve = {"decision": "approved", "note": "Fine"}
    assert code(owner.ws("POST", f"/approvals/{mine}/decision", json=approve)) == (
        403,
        "not_allowed",
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        admin_db.execute(
            "update app.approvals set status = 'approved', decided_by = requested_by,"
            " decided_at = now() where id = %s",
            (mine,),
        )
    admin, employee = join(owner, "administrator"), join(owner, "employee")
    assert code(employee.ws("POST", f"/approvals/{mine}/decision", json=approve)) == (
        403,
        "not_allowed",
    )
    assert admin.ws("GET", "/approvals", params={"for_me": True}).json()["total"] == 1
    decided = admin.ws("POST", f"/approvals/{mine}/decision", json=approve).json()
    assert (decided["status"], decided["decided_by_name"]) == ("approved", "Administrator Person")
    again = admin.ws("POST", f"/approvals/{mine}/decision", json={"decision": "rejected"})
    assert code(again) == (409, "already_decided")
    asked = employee.add("/approvals", title="Day off")["id"]
    assert code(admin.ws("POST", f"/approvals/{asked}/withdraw")) == (403, "not_allowed")
    assert employee.ws("POST", f"/approvals/{asked}/withdraw").json()["status"] == "withdrawn"


def test_only_one_of_two_simultaneous_decisions_counts(owner, join):
    asker, admin = join(owner, "employee"), join(owner, "administrator")
    path = f"/approvals/{asker.add('/approvals', title='Race')['id']}/decision"
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(owner.ws, "POST", path, json={"decision": "approved"})
        b = pool.submit(admin.ws, "POST", path, json={"decision": "rejected"})
    assert sorted([a.result().status_code, b.result().status_code]) == [200, 409]


def test_report_is_a_snapshot_of_real_records(owner):
    day = str((datetime.now(UTC) + timedelta(hours=3)).date())  # Nairobi
    department = owner.add("/departments", name="Sales")["id"]
    task = owner.add("/tasks", title="One", department_id=department)["id"]
    owner.ws("PUT", f"/tasks/{task}/status", json={"status": "done"})
    owner.add("/tasks", title="Two")
    report = owner.add("/reports", period_start=day, period_end=day)
    data = report["data"]
    assert (data["tasks_created"], data["tasks_completed"], data["messages_sent"]) == (2, 1, 0)
    assert data["departments"] == [
        {"name": "Sales", "tasks_created": 1, "tasks_completed": 1},
        {"name": "Whole company", "tasks_created": 1, "tasks_completed": 0},
    ]
    owner.add("/tasks", title="Three")
    assert owner.ws("GET", f"/reports/{report['id']}").json()["data"] == data
    backwards = {"period_start": "2026-02-01", "period_end": "2026-01-01"}
    assert owner.ws("POST", "/reports", json=backwards).status_code == 422


def test_integrations_are_not_claimed_to_work(owner):
    assert {i["status"] for i in owner.ws("GET", "/integrations").json()} == {"unavailable"}
