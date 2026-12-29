"""Configurable roles, and the rule that nobody can hand out authority they lack."""

import pytest

from imboni.core.permissions import Permission
from tests.test_workspace import code


def custom(account, name, *permissions, **extra):
    return account.ws(
        "POST", "/roles", json={"name": name, "permissions": list(permissions), **extra}
    )


def test_code_and_database_agree_on_permissions(admin_db, owner):
    rows = admin_db.execute("select code from app.permissions").fetchall()
    assert {r["code"] for r in rows} == {p.value for p in Permission}
    assert {p["code"] for p in owner.ws("GET", "/permissions").json()} == {
        p.value for p in Permission
    }


def test_company_starts_with_the_default_roles(owner):
    roles = owner.ws("GET", "/roles").json()
    assert [r["name"] for r in roles] == [
        "Company Owner/CEO",
        "Company Administrator",
        "Department Manager",
        "Supervisor",
        "Employee",
        "Read-only user",
    ]
    by_name = {r["name"]: r for r in roles}
    assert set(by_name["Company Owner/CEO"]["permissions"]) == {p.value for p in Permission}
    reads = by_name["Read-only user"]["permissions"]
    assert reads and all(p.endswith(".read") for p in reads)
    assert by_name["Department Manager"]["department_scoped"]


def test_custom_role_grants_exactly_what_it_says(owner, join):
    assert custom(owner, "Bookkeeper", "tasks.read", "tasks.create").status_code == 201
    person = join(owner, "Bookkeeper")
    assert person.ws("GET").json()["my_permissions"] == ["tasks.create", "tasks.read"]
    assert person.ws("POST", "/tasks", json={"title": "Count"}).status_code == 201
    for method, path in (("GET", "/members"), ("GET", "/agents"), ("GET", "/audit-log")):
        assert code(person.ws(method, path)) == (403, "not_allowed")


def test_changing_a_role_applies_at_once(owner, join):
    person = join(owner, "employee")
    assert person.ws("GET", "/documents").status_code == 200
    role = next(r for r in owner.ws("GET", "/roles").json() if r["name"] == "Employee")
    body = {**role, "permissions": ["tasks.read"]}
    assert owner.ws("PUT", f"/roles/{role['id']}", json=body).status_code == 200
    assert code(person.ws("GET", "/documents")) == (403, "not_allowed")
    entry = owner.ws("GET", "/audit-log", params={"action": "role.updated"}).json()["items"][0]
    assert "documents.read" in entry["details"]["removed"]
    assert entry["details"]["added"] == []


def test_nobody_can_give_or_touch_authority_they_lack(owner, join):
    hr_powers = ["members.read", "members.manage", "roles.manage", "tasks.read"]
    custom(owner, "HR", *hr_powers)
    hr = join(owner, "HR")
    me, boss = hr.member_id(), owner.member_id()
    assert code(custom(hr, "Sneaky", "audit.read")) == (403, "not_allowed")
    assert custom(hr, "Helper", "tasks.read").status_code == 201
    own_role = hr.role_id("HR")
    attempts = [
        ("PUT", f"/roles/{own_role}", {"name": "HR", "permissions": [*hr_powers, "audit.read"]}),
        ("PUT", f"/roles/{hr.role_id('read_only')}", {"name": "X1", "permissions": []}),
        ("PATCH", f"/members/{me}", {"role_id": hr.role_id("administrator")}),
        ("PATCH", f"/members/{me}", {"role_id": hr.role_id("owner")}),
        ("PATCH", f"/members/{boss}", {"status": "suspended"}),
        ("POST", "/invitations", {"email": "p@example.com", "role_id": hr.role_id("employee")}),
    ]
    for method, path, body in attempts:
        assert code(hr.ws(method, path, json=body)) == (403, "not_allowed"), (path, body)
    assert hr.ws("GET").json()["my_permissions"] == sorted(hr_powers)


def test_owner_role_is_fixed_and_used_roles_stay(owner, join):
    owner_role = owner.role_id("owner")
    body = {"name": "Boss", "permissions": []}
    assert code(owner.ws("PUT", f"/roles/{owner_role}", json=body)) == (403, "not_allowed")
    assert code(owner.ws("DELETE", f"/roles/{owner_role}")) == (409, "default_role")
    used = custom(owner, "Used", "tasks.read").json()["id"]
    unused = custom(owner, "Unused", "tasks.read").json()["id"]
    join(owner, "Used")
    assert code(owner.ws("DELETE", f"/roles/{used}")) == (409, "role_in_use")
    assert owner.ws("DELETE", f"/roles/{unused}").status_code == 204
    assert code(custom(owner, "uSED", "tasks.read")) == (409, "name_taken")


@pytest.mark.parametrize("permission", ["members.manage", "audit.read", "agents.manage"])
def test_department_role_cannot_hold_company_wide_power(owner, permission):
    response = custom(owner, "Wide", permission, department_scoped=True)
    assert code(response) == (422, "invalid_request")


def test_department_manager_only_manages_their_department(owner, join):
    sales = owner.add("/departments", name="Field Sales")["id"]
    legal = owner.add("/departments", name="Courts")["id"]
    manager = join(owner, "department_manager", sales)
    for department, status in ((sales, 200), (legal, 403), (None, 403)):
        task = owner.add("/tasks", title="Task", department_id=department)["id"]
        done = manager.ws("PUT", f"/tasks/{task}/status", json={"status": "done"})
        assert done.status_code == status
        ask = owner.add("/approvals", title="Ask", department_id=department)["id"]
        assert manager.ws("GET", f"/approvals/{ask}").json()["can_decide"] is (status == 200)
        decided = manager.ws("POST", f"/approvals/{ask}/decision", json={"decision": "approved"})
        assert decided.status_code == status
        form = {"department_id": department} if department else {}
        document = owner.upload(**form).json()["id"]
        deleted = manager.ws("DELETE", f"/documents/{document}")
        assert deleted.status_code == (204 if status == 200 else 403)


def test_department_manager_without_a_department_manages_nothing(owner, join):
    manager = join(owner, "department_manager")
    task = owner.add("/tasks", title="Task")["id"]
    response = manager.ws("PUT", f"/tasks/{task}/status", json={"status": "done"})
    assert code(response) == (403, "not_allowed")
