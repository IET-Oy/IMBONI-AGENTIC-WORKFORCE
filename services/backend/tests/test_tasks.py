"""Projects, subtasks, order, files, comments, progress, approval and overdue tasks."""

import pytest

from tests.test_workspace import code


def detail(account, task):
    return account.ws("GET", f"/tasks/{task['id']}").json()


def status(account, task, to):
    return account.ws("PUT", f"/tasks/{task['id']}/status", json={"status": to})


def save(account, task, **changes):
    now = detail(account, task)
    keys = ("title", "description", "priority", "due_on", "department_id", "assignee_member_id")
    keys += ("assignee_agent_id", "project_id", "parent_task_id", "depends_on", "requires_approval")
    body = {k: now[k] for k in keys} | changes
    return account.ws("PUT", f"/tasks/{task['id']}", json=body)


def kinds(account):
    return [n["kind"] for n in account.ws("GET", "/notifications").json()["items"]]


def test_a_task_waits_for_the_tasks_before_it(owner):
    first = owner.add("/tasks", title="Write the offer")
    second = owner.add("/tasks", title="Send the offer", depends_on=[first["id"]])
    assert second["waiting_for"] == 1
    for to in ("in_progress", "done"):
        assert code(status(owner, second, to)) == (409, "task_waiting")
    assert [t["title"] for t in detail(owner, first)["needed_by"]] == ["Send the offer"]
    assert status(owner, first, "done").status_code == 200
    assert status(owner, second, "done").status_code == 200


def test_a_main_task_waits_for_its_subtasks_and_counts_them(owner):
    main = owner.add("/tasks", title="Open the shop")
    parts = [owner.add("/tasks", title=t, parent_task_id=main["id"]) for t in ("Rent", "Paint")]
    assert code(status(owner, main, "done")) == (409, "subtasks_open")
    status(owner, parts[0], "done")
    seen = detail(owner, main)
    assert (seen["progress"], seen["subtasks"], seen["open_subtasks"]) == (50, 2, 1)
    path = f"/tasks/{main['id']}/progress"
    assert code(owner.ws("PUT", path, json={"progress": 10})) == (409, "progress_counted")
    status(owner, parts[1], "cancelled")
    assert status(owner, main, "done").status_code == 200
    late = owner.ws("POST", "/tasks", json={"title": "Late", "parent_task_id": main["id"]})
    assert code(late) == (409, "parent_closed")


def test_tasks_can_not_wait_for_each_other_in_a_circle(owner):
    a = owner.add("/tasks", title="Task A")
    b = owner.add("/tasks", title="Task B", depends_on=[a["id"]])
    c = owner.add("/tasks", title="Task C", depends_on=[b["id"]])
    child = owner.add("/tasks", title="Part of A", parent_task_id=a["id"])
    loop = (422, "task_loop")
    assert code(save(owner, a, depends_on=[a["id"]])) == loop
    assert code(save(owner, a, depends_on=[c["id"]])) == loop
    assert code(save(owner, a, parent_task_id=child["id"])) == loop
    # A waits for its part, so the part can't wait for something that waits for A.
    assert code(save(owner, child, depends_on=[c["id"]])) == loop
    assert code(save(owner, child, depends_on=[a["id"]])) == loop
    # C waits for B, which waits for A: making C a part of A would close the circle.
    assert code(save(owner, c, parent_task_id=a["id"])) == loop
    assert save(owner, b, parent_task_id=None, depends_on=[]).status_code == 200
    assert save(owner, a, depends_on=[c["id"]]).status_code == 200


def test_work_that_needs_approval_is_decided_by_someone_else(owner, join):
    worker = join(owner, "employee")
    task = owner.add(
        "/tasks",
        title="Close the books",
        assignee_member_id=worker.member_id(),
        requires_approval=True,
    )
    assert kinds(worker) == ["task_assigned"]
    assert status(worker, task, "done").json()["status"] == "in_review"
    assert kinds(owner) == ["task_review"]
    approval = detail(owner, task)["approval_id"]
    path = f"/approvals/{approval}/decision"
    assert worker.ws("POST", path, json={"decision": "approved"}).status_code == 403
    no = {"decision": "rejected", "note": "A bill is missing"}
    assert owner.ws("POST", path, json=no).status_code == 200
    seen = detail(worker, task)
    assert (seen["status"], seen["completed_at"]) == ("in_progress", None)
    assert "A bill is missing" in str(seen["history"])

    status(worker, task, "done")
    again = detail(owner, task)["approval_id"]
    owner.ws("POST", f"/approvals/{again}/decision", json={"decision": "approved"})
    seen = detail(worker, task)
    assert (seen["status"], seen["progress"]) == ("done", 100)
    assert seen["history"][0]["details"] == {"from": "in_review", "to": "done"}
    assert kinds(worker).count("task_reviewed") == 2


def test_going_back_to_work_withdraws_the_review(owner):
    task = owner.add("/tasks", title="Close the books", requires_approval=True)
    status(owner, task, "done")
    approval = detail(owner, task)["approval_id"]
    own = owner.ws("POST", f"/approvals/{approval}/decision", json={"decision": "approved"})
    assert own.status_code == 403  # nobody approves their own work
    assert status(owner, task, "in_progress").json()["status"] == "in_progress"
    assert owner.ws("GET", "/approvals").json()["items"][0]["status"] == "withdrawn"
    assert detail(owner, task)["approval_id"] is None


def test_comments_files_and_history(owner, join):
    worker, reader = join(owner, "employee"), join(owner, "read_only")
    task = owner.add("/tasks", title="Plan the fair", assignee_member_id=worker.member_id())
    comments = f"/tasks/{task['id']}/comments"
    first = worker.add(comments, body="Which hall?")["comments"][0]
    assert kinds(owner) == ["task_commented"]
    reply = owner.add(comments, body="Hall 3", reply_to_id=first["id"])["comments"]
    assert [(c["author_name"], c["is_mine"]) for c in reply] == [
        ("Employee Person", False),
        ("Olive Owner", True),
    ]
    assert reader.ws("POST", comments, json={"body": "Hello"}).status_code == 403
    other = owner.add("/tasks", title="Something else")
    wrong = {"body": "x", "reply_to_id": first["id"]}
    assert owner.ws("POST", f"/tasks/{other['id']}/comments", json=wrong).status_code == 422

    file = owner.upload("map.txt").json()["id"]
    files = f"/tasks/{task['id']}/documents"
    added = worker.add(files, document_id=file, kind="deliverable")
    assert [(d["name"], d["kind"]) for d in added["documents"]] == [("map.txt", "deliverable")]
    assert reader.ws("DELETE", f"{files}/{file}").status_code == 403
    assert worker.ws("DELETE", f"{files}/{file}").json()["documents"] == []
    actions = [h["action"] for h in detail(owner, task)["history"]]
    assert actions == [
        "task.document_removed",
        "task.deliverable_added",
        "task.commented",
        "task.commented",
        "task.created",
    ]


def test_progress_is_set_by_hand_while_the_task_is_open(owner):
    task = owner.add("/tasks", title="Plan the fair")
    path = f"/tasks/{task['id']}/progress"
    assert owner.ws("PUT", path, json={"progress": 40}).json()["progress"] == 40
    assert owner.ws("PUT", path, json={"progress": 101}).status_code == 422
    status(owner, task, "done")
    assert detail(owner, task)["progress"] == 100
    assert code(owner.ws("PUT", path, json={"progress": 40})) == (409, "task_closed")


def test_projects_count_their_tasks(owner, join):
    project = owner.add("/projects", name="New shop", due_on="2030-01-01")
    late = owner.add("/tasks", title="Rent", project_id=project["id"], due_on="2020-01-01")
    status(owner, owner.add("/tasks", title="Paint", project_id=project["id"]), "done")
    seen = owner.ws("GET", f"/projects/{project['id']}").json()
    assert (seen["tasks"], seen["tasks_done"], seen["tasks_overdue"]) == (2, 1, 1)
    listed = owner.ws("GET", "/tasks", params={"project_id": project["id"], "view": "active"})
    assert [t["id"] for t in listed.json()["items"]] == [late["id"]]
    assert code(owner.ws("POST", "/projects", json={"name": "new SHOP"})) == (409, "name_taken")
    path = f"/projects/{project['id']}"
    owner.ws("PUT", path, json={"name": "New shop", "status": "completed"}).raise_for_status()
    closed = owner.ws("POST", "/tasks", json={"title": "More", "project_id": project["id"]})
    assert code(closed) == (422, "invalid_reference")
    # Existing tasks of a closed project can still be edited.
    assert save(owner, late, title="Pay the rent").status_code == 200
    assert join(owner, "employee").ws("PUT", path, json={"name": "Mine"}).status_code == 403


def test_a_department_manager_only_runs_the_projects_of_that_department(owner, join):
    mine, other = (owner.add("/departments", name=n)["id"] for n in ("Shops", "Stores"))
    manager = join(owner, "department_manager", mine)
    manager.add("/projects", name="Our project", department_id=mine)
    for department in (other, None):
        body = {"name": "Not ours", "department_id": department}
        assert manager.ws("POST", "/projects", json=body).status_code == 403


# It changes tasks of every company, so it must not run next to the engine's own tests.
@pytest.mark.xdist_group("engine")
def test_overdue_tasks_are_raised_once_and_then_passed_on(owner, join, admin_db):
    department = owner.add("/departments", name="Shops")
    manager = join(owner, "department_manager", department["id"])
    saved = owner.ws("GET", f"/departments/{department['id']}").json()
    path = f"/departments/{department['id']}"
    body = {**saved, "manager_member_id": manager.member_id()}
    owner.ws("PUT", path, json=body).raise_for_status()
    worker = join(owner, "employee")
    task = owner.add(
        "/tasks",
        title="Count the stock",
        assignee_member_id=worker.member_id(),
        department_id=department["id"],
        due_on="2020-01-01",
    )
    before = admin_db.execute("select app.engine_overdue_tasks() as n").fetchone()["n"]
    assert before >= 1
    assert "task_overdue" in kinds(worker) and "task_escalated" not in kinds(manager)
    admin_db.execute("select app.engine_overdue_tasks()")
    admin_db.execute("select app.engine_overdue_tasks()")
    assert kinds(manager) == ["task_escalated"]
    assert kinds(worker).count("task_overdue") == 1
    assert detail(owner, task)["escalated_at"] is not None
    # A new date starts again.
    save(owner, task, due_on="2030-01-01")
    assert detail(owner, task)["escalated_at"] is None
