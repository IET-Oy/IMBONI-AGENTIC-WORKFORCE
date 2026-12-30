"""Platform administration manages accounts and billing, and cannot see company content."""

import subprocess
import sys

import psycopg
import pytest
from psycopg.rows import dict_row

from imboni import worker
from tests.conftest import role_url, two_step
from tests.test_workspace import code

CONTENT = [
    "agent_memories",
    "ai_budgets",
    "ai_connections",
    "ai_policies",
    "document_chunks",
    "drafts",
    "execution_checkpoint_writes",
    "execution_checkpoints",
    "execution_events",
    "executions",
    "notifications",
    "tool_calls",
    "agent_collaborators",
    "agent_documents",
    "agent_hashtags",
    "agent_portraits",
    "agent_templates",
    "agent_versions",
    "agents",
    "ai_requests",
    "approval_decisions",
    "approval_policies",
    "approvals",
    "audit_seals",
    "autonomy_rules",
    "kpi_results",
    "standing_approvals",
    "audit_log",
    "channels",
    "department_documents",
    "departments",
    "documents",
    "document_chunks",
    "document_versions",
    "integration_agents",
    "integration_connections",
    "integration_events",
    "integration_sign_ins",
    "knowledge_settings",
    "memory_documents",
    "message_documents",
    "invitations",
    "message_mentions",
    "messages",
    "reports",
    "tasks",
]
SUSPEND = {"status": "suspended", "reason": "Unpaid invoice"}


def routes(client):
    return [
        (method.upper(), path)
        for path, methods in client.app.openapi()["paths"].items()
        if path.startswith("/v1")
        for method in methods
    ]


def test_company_owners_have_no_platform_access(owner, platform_client):
    all_routes = routes(platform_client)
    assert len(all_routes) > 12
    ids = {"company_id": owner.workspace, "account_id": owner.id, "user_id": owner.id}
    ids["invoice_id"] = owner.id
    headers = {"Authorization": f"Bearer {owner.token}"}
    for method, path in all_routes:
        url = path.format(code="trial", **ids)
        assert platform_client.request(method, url).status_code == 401, path
        response = platform_client.request(method, url, headers=headers, json={})
        assert code(response) == (403, "not_platform_staff"), (method, path)


@pytest.mark.parametrize("table", CONTENT)
def test_platform_role_cannot_read_company_content(table, staff):
    with psycopg.connect(role_url("imboni_platform")) as conn:
        conn.execute("select set_config('app.user_id', %s, true)", (staff.id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"select * from app.{table}")


def test_platform_role_sees_nothing_without_a_staff_member(owner):
    with psycopg.connect(role_url("imboni_platform")) as conn:
        for user in ("", owner.id):
            conn.execute("select set_config('app.user_id', %s, true)", (user,))
            for table in ("tenants", "users", "subscriptions", "platform_staff"):
                assert conn.execute(f"select * from app.{table}").fetchall() == []


def test_staff_get_no_company_access_from_their_role(owner, staff, client):
    headers = {"Authorization": f"Bearer {staff.token}"}
    response = client.get(f"/v1/workspaces/{owner.workspace}", headers=headers)
    assert code(response) == (404, "workspace_not_found")


def test_company_api_cannot_reach_platform_tables(owner, api_db_url):
    for statement in (
        "select * from app.platform_staff",
        "select * from app.platform_audit_log",
        "select app.grant_platform_administrator('x')",
        "insert into app.platform_staff (user_id) values (app.current_user_id())",
        "select app.platform_order(app.current_tenant_id(), 'trial', 'month')",
        "select app.platform_record_payment(gen_random_uuid(), 'x')",
        "select app.settle_invoice(gen_random_uuid(), 'card', 'x')",
        "select app.worker_bill(app.current_tenant_id())",
        "update app.invoices set status = 'paid'",
        "update app.billing_settings set tax_percent = 0",
        "insert into app.billing_tax (tenant_id, percent) values (app.current_tenant_id(), 0)",
        "select * from app.payment_events",
        "update app.subscriptions set plan_code = 'trial'",
    ):
        with psycopg.connect(api_db_url) as conn:
            conn.execute(
                "select set_config('app.user_id', %s, true), set_config('app.tenant_id', %s, true)",
                (owner.id, owner.workspace),
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_suspending_and_reactivating_a_company(owner, staff):
    path = f"/v1/companies/{owner.workspace}"
    assert staff.call("PUT", f"{path}/status", json=SUSPEND).json()["status"] == "suspended"
    assert code(owner.ws("POST", "/tasks", json={"title": "Blocked"})) == (
        403,
        "workspace_inactive",
    )
    entry = owner.ws("GET", "/audit-log").json()["items"][0]
    assert (entry["actor_label"], entry["details"]["reason"]) == (
        "Imboni platform",
        "Unpaid invoice",
    )
    back = {"status": "active", "reason": "Paid"}
    assert staff.call("PUT", f"{path}/status", json=back).json()["status"] == "active"
    assert owner.ws("POST", "/tasks", json={"title": "Works"}).status_code == 201
    log = staff.call("GET", "/v1/audit", params={"q": "company.suspended"}).json()
    assert log["total"] >= 1


def test_company_cannot_lift_its_own_suspension(owner, staff, api_db_url):
    staff.call("PUT", f"/v1/companies/{owner.workspace}/status", json=SUSPEND)
    with psycopg.connect(api_db_url) as conn:
        conn.execute(
            "select set_config('app.user_id', %s, true), set_config('app.tenant_id', %s, true)",
            (owner.id, owner.workspace),
        )
        assert conn.execute("update app.tenants set status = 'active'").rowcount == 0


def test_suspended_account_is_locked_out_everywhere(owner, staff):
    path = f"/v1/accounts/{owner.id}/status"
    assert staff.call("PUT", path, json=SUSPEND).json()["status"] == "suspended"
    assert code(owner.call("GET", "/v1/me")) == (403, "account_inactive")
    assert code(owner.ws("GET")) == (403, "account_inactive")
    body = {"name": "New", "country": "KE", "currency": "KES", "timezone": "UTC"}
    assert code(owner.call("POST", "/v1/workspaces", json=body)) == (403, "account_inactive")
    staff.call("PUT", path, json={"status": "active", "reason": "Resolved"})
    assert owner.ws("GET").status_code == 200


def test_plans_and_subscriptions(owner, staff):
    plan = {
        "code": f"p{owner.workspace[:8]}",
        "name": "Growth",
        "max_users": 50,
        "max_agents": 40,
        "max_storage_mb": 2000,
        "trial_days": 0,
    }
    assert staff.call("POST", "/v1/plans", json=plan).status_code == 201
    assert code(staff.call("POST", "/v1/plans", json=plan)) == (409, "code_taken")
    change = {"plan_code": plan["code"], "status": "active", "trial_ends_at": None}
    path = f"/v1/companies/{owner.workspace}/subscription"
    assert staff.call("PUT", path, json=change).json()["plan_name"] == "Growth"
    subscription = owner.ws("GET").json()["subscription"]
    assert (subscription["seats_limit"], subscription["agents_limit"]) == (50, 40)
    retired = {**plan, "is_active": False}
    assert staff.call("PUT", f"/v1/plans/{plan['code']}", json=retired).status_code == 200
    assert staff.call("PUT", path, json=change).status_code == 200  # keeping it is allowed
    trial = next(p for p in staff.call("GET", "/v1/plans").json() if p["code"] == "trial")
    assert code(staff.call("PUT", "/v1/plans/trial", json={**trial, "is_active": False})) == (
        409,
        "plan_required",
    )


def test_staff_management(staff, owner):
    added = staff.call("POST", "/v1/staff", json={"email": owner.email.upper()})
    assert added.status_code == 201
    second = type(owner)(staff.client, owner.id, owner.email, two_step(owner.token))
    assert second.call("GET", "/v1/session").json()["email"] == owner.email
    off = {"is_active": False}
    assert code(staff.call("PUT", f"/v1/staff/{staff.id}", json=off)) == (409, "own_account")
    assert staff.call("PUT", f"/v1/staff/{owner.id}", json=off).status_code == 200
    assert code(second.call("GET", "/v1/session")) == (403, "not_platform_staff")


@pytest.mark.serial
def test_closing_registrations(staff, sign_up):
    person = sign_up()
    body = {"name": "New", "country": "KE", "currency": "KES", "timezone": "UTC"}
    try:
        staff.call("PUT", "/v1/settings", json={"registrations_open": False, "ai_paused": False})
        assert code(person.call("POST", "/v1/workspaces", json=body)) == (
            403,
            "registrations_closed",
        )
    finally:
        staff.call("PUT", "/v1/settings", json={"registrations_open": True, "ai_paused": False})
    assert person.call("POST", "/v1/workspaces", json=body).status_code == 201


def test_worker_expires_invitations_and_records_usage(owner, staff, admin_db):
    invited = owner.add("/invitations", email="w@example.com", role_id=owner.role_id("employee"))
    admin_db.execute(
        "update app.invitations set expires_at = now() where id = %s", (invited["id"],)
    )
    owner.upload(content=b"12345")
    assert worker.run_once(role_url("imboni_worker"))
    assert worker.run_once(role_url("imboni_worker"))  # repeating it changes nothing
    row = admin_db.execute(
        "select status from app.invitations where id = %s", (invited["id"],)
    ).fetchone()
    assert row["status"] == "expired"
    usage = {u["metric"]: u["quantity"] for u in owner.ws("GET", "/usage").json()}
    now = {k: usage[k] for k in ("active_users", "ai_employees", "storage_bytes", "integrations")}
    assert now == {"active_users": 1, "ai_employees": 0, "storage_bytes": 5, "integrations": 0}
    jobs = {j["name"]: j for j in staff.call("GET", "/v1/overview").json()["jobs"]}
    assert set(jobs) >= set(worker.JOBS)
    assert all(jobs[name]["last_success_at"] for name in worker.JOBS)


def test_worker_role_can_only_call_its_functions():
    for statement in (
        "select * from app.tenants",
        "select * from app.usage_records",
        "select app.create_workspace('a', 'KE', 'KES', 'UTC')",
        "select app.is_platform_staff()",
    ):
        with (
            psycopg.connect(role_url("imboni_worker"), row_factory=dict_row) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute(statement)


def test_worker_runs_as_a_process():
    result = subprocess.run(
        [sys.executable, "-m", "imboni.worker", "--once"],
        env={"WORKER_DATABASE_URL": role_url("imboni_worker"), "PATH": "/usr/bin"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.serial
def test_staff_can_stop_all_ai_work_and_set_ai_limits(owner, staff, admin_db):
    settings = staff.call("GET", "/v1/settings").json()
    try:
        saved = staff.call("PUT", "/v1/settings", json={**settings, "ai_paused": True})
        assert saved.json()["ai_paused"] is True
        assert owner.ws("GET", "/ai/policy").json()["platform_paused"] is True
        with psycopg.connect(role_url("imboni_worker"), row_factory=dict_row) as conn:
            assert conn.execute("select * from app.engine_claim(60)").fetchall() == []
    finally:
        staff.call("PUT", "/v1/settings", json=settings).raise_for_status()
    actions = [e["action"] for e in staff.call("GET", "/v1/audit").json()["items"]]
    assert actions[:2] == ["ai.resumed", "ai.paused"]


def test_the_database_asks_once_who_is_staff(admin_db):
    """Asked for every row instead, the platform's pages get slower with each customer."""
    rows = admin_db.execute(
        "select tablename, policyname, concat(qual, ' ', with_check) as rule"
        " from pg_policies"
        " where concat(qual, with_check) like '%is_platform_staff()%'"
    ).fetchall()
    assert rows
    for row in rows:
        asked = row["rule"].count("is_platform_staff()")
        assert row["rule"].upper().count("SELECT APP.IS_PLATFORM_STAFF()") == asked, row
