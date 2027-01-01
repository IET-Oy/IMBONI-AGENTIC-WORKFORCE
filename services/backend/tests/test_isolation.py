"""One company must never reach another company's data, at the API or in the database."""

import uuid
from datetime import date, timedelta

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

from tests.billing import PROFILE, new_plan, set_up_billing
from tests.conftest import PUBLISHABLE_KEY, SUPABASE_URL, png

# The engine's tests switch every workflow off first, also the one that fill() makes.
alone = pytest.mark.xdist_group("engine")


@pytest.fixture
def restricted(api_db_url):
    with psycopg.connect(api_db_url, row_factory=dict_row) as conn:
        yield conn


def set_context(conn, user="", tenant=""):
    conn.execute(
        "select set_config('app.user_id', %s, true), set_config('app.tenant_id', %s, true)",
        (user, tenant),
    )


def test_every_table_has_forced_rls_and_a_tenant_column(admin_db):
    tables = admin_db.execute(
        "select relname, relrowsecurity and relforcerowsecurity as protected,"
        " exists (select from pg_attribute a where a.attrelid = c.oid and a.attname = 'tenant_id'"
        "   and a.attnotnull) as tenant_owned"
        " from pg_class c where relnamespace = 'app'::regnamespace and relkind in ('r', 'p')"
    ).fetchall()
    assert [t["relname"] for t in tables if not t["protected"]] == []
    # A new table belongs here only if it is genuinely shared or is the tenant itself.
    assert {t["relname"] for t in tables if not t["tenant_owned"]} == {
        "billing_settings",
        "notification_kinds",
        "payment_events",
        "permissions",
        "plans",
        "platform_audit_log",
        "platform_settings",
        "platform_staff",
        "revenue_days",
        "service_errors",
        "service_instances",
        "service_minutes",
        "tenants",
        "users",
        "worker_jobs",
    }


def test_api_role_cannot_bypass_rls_or_reach_supabase_auth(admin_db, restricted):
    role = admin_db.execute(
        "select rolsuper, rolbypassrls, rolcreaterole from pg_roles where rolname = 'imboni_api'"
    ).fetchone()
    assert not any(role.values())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        restricted.execute("select * from auth.users")


# About a company, but for the platform's administrators only.
PLATFORM_ONLY = {"ai_usage_days", "billing_tax", "support_cases"}
TENANT_TABLES = """
    select relname from pg_class c where relnamespace = 'app'::regnamespace and relkind in ('r', 'p')
      and exists (select from pg_attribute a where a.attrelid = c.oid and a.attname = 'tenant_id')
"""


def fill(account, admin_db):
    """One record of every kind a company can own. Returns their ids by path parameter."""
    department = account.add("/departments", name="Field Work")["id"]
    role = account.add("/roles", name="Auditor", permissions=["audit.read"])["id"]
    channel = account.ws("GET", "/channels").json()[0]["id"]
    document = account.upload().json()["id"]
    other = account.add("/agents", display_name="Bo", hashtag="bo", job_title="Clerk")
    agent = account.add(
        "/agents",
        display_name="Ada",
        hashtag="ada",
        job_title="Secret analyst",
        document_ids=[document],
        collaborator_ids=[other["id"]],
    )
    pictured = account.picture(agent["id"]).json()
    path = f"/departments/{department}"
    saved = account.ws("GET", path).json()
    account.ws("PUT", path, json={**saved, "document_ids": [document]}).raise_for_status()
    ids = {
        "member_id": account.member_id(),
        "department_id": department,
        "role_id": role,
        "channel_id": channel,
        "invitation_id": account.add(
            "/invitations",
            email=f"x{uuid.uuid4().hex}@example.com",
            role_id=account.role_id("employee"),
        )["id"],
        "agent_id": agent["id"],
        "portrait_id": pictured["portrait_id"],
        "template_id": account.add(
            "/agent-templates", agent_id=agent["id"], name="Secret template"
        )["id"],
        "version": 1,
        "task_id": account.add("/tasks", title="Secret task")["id"],
        "approval_id": account.add("/approvals", title="Secret approval")["id"],
        "report_id": account.add("/reports", period_start="2026-01-01", period_end="2026-01-31")[
            "id"
        ],
        "document_id": document,
        "provider": "openai",
    }
    ids |= fill_governance(account, admin_db, ids)
    ids |= fill_ai(account, admin_db, ids)
    ids |= fill_workflow(account, admin_db, ids)
    ids |= fill_integration(account, admin_db, ids)
    ids |= fill_billing(account, admin_db)
    ids |= fill_records(account, admin_db, ids)
    account.add(
        f"/channels/{channel}/messages", body="Secret message for #ada", document_ids=[document]
    )
    admin_db.execute(
        "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by)"
        " values (%s, 'profile_test', 'anthropic', 'x', %s)",
        (account.workspace, account.id),
    )
    ids |= fill_schedule(account, admin_db, ids)
    admin_db.execute("select app.worker_record_usage()")
    return ids


def fill_schedule(account, admin_db, ids):
    """A day off, a schedule with a run, and a notification that goes out by email."""
    account.add("/holidays", days=[{"day": "2031-12-25", "name": "Secret day"}])
    schedule = account.add(
        "/schedules",
        name="Secret schedule",
        trigger={"kind": "time", "every": "day", "at": "09:00"},
        action={"kind": "agent_check"},
    )["id"]
    run = account.add(f"/schedules/{schedule}/runs")["id"]
    admin_db.execute("update app.schedule_runs set check_at = null where id = %s", (run,))
    choice = {"category": "tasks", "in_app": True, "email": "now"}
    account.ws("PUT", "/notifications/preferences", json={"choices": [choice]})
    admin_db.execute(
        "insert into app.notification_policies values (%s, 'reports', 'off', false)",
        (account.workspace,),
    )
    admin_db.execute(
        "insert into app.notification_emails (tenant_id, user_id, summary_of, status)"
        " values (%s, %s, '2026-01-01', 'failed')",
        (account.workspace, account.id),
    )
    return {"schedule_id": schedule, "schedule_run_id": run, "day": "2031-12-25"}


def fill_records(account, admin_db, ids):
    """A record, a document that an AI employee waits for, and a system that may be checked."""
    register = account.add(
        "/registers",
        name="Secret register",
        department_id=ids["department_id"],
        fields=[{"key": "price", "name": "Price", "kind": "number"}],
    )["id"]
    record = account.add(
        f"/registers/{register}/records", title="Secret record", values={"price": 5}
    )["id"]
    systems = account.add(
        "/governance/systems",
        name="Secret system",
        kind="server",
        scope="Read its logs",
        valid_until=str(date.today() + timedelta(days=5)),
        confirmed=True,
    )
    need = account.add(
        "/requirements",
        department_id=ids["department_id"],
        title="Secret policy",
        kind="standing",
        frequency="yearly",
    )
    request = admin_db.execute(
        "insert into app.information_requests (tenant_id, number, execution_id, task_id, agent_id,"
        " requirement_id, requested_from, title, due_on, last_asked_on) values (%s, 1, %s, %s, %s,"
        " %s, %s, 'Secret receipt', current_date, current_date) returning id",
        (
            account.workspace,
            ids["execution_id"],
            ids["task_id"],
            ids["agent_id"],
            need["id"],
            account.id,
        ),
    ).fetchone()["id"]
    admin_db.execute(
        "insert into app.information_events (tenant_id, request_id, kind) values (%s, %s, 'found')",
        (account.workspace, request),
    )
    return {
        "register_id": register,
        "record_id": record,
        "system_id": systems[0]["id"],
        "request_id": request,
        "requirement_id": need["id"],
    }


def fill_billing(account, admin_db):
    """An order with its invoice and payment page, and someone from support who asks to look."""
    set_up_billing(admin_db)
    code = new_plan(admin_db, price_month_cents=1000)
    account.ws("PUT", "/billing/profile", json={**PROFILE, "name": "Secret buyer"})
    order = {"plan_code": code, "interval": "month", "price_cents": 1000, "starts": "now"}
    invoice = account.add("/billing/orders", **order)["invoice"]["id"]
    admin_db.execute(
        "insert into app.payment_pages (invoice_id, tenant_id, url, reference, expires_at)"
        " values (%s, %s, 'https://pay.example', 'x', now())",
        (invoice, account.workspace),
    )
    admin_db.execute(
        "update app.subscriptions set plan_code = %s where tenant_id = %s",
        (code, account.workspace),
    )
    access = admin_db.execute(
        "insert into app.support_access (tenant_id, staff_id, staff_label, reason)"
        " values (%s, %s, 'Pia', 'Secret reason') returning id",
        (account.workspace, account.id),
    ).fetchone()["id"]
    return {"invoice_id": invoice, "access_id": access}


def fill_governance(account, admin_db, ids):
    """Rules, a standing approval, an answered request and a KPI result."""
    place = {"department_id": ids["department_id"]}
    rules = account.ws(
        "PUT",
        "/governance/autonomy-rules",
        json={**place, "max_autonomy": "assisted", "note": "Secret rule"},
    ).json()
    account.ws(
        "PUT", "/governance/approval-policies/payment", json={"expires_hours": 5}
    ).raise_for_status()
    poster = account.add(
        "/agents",
        display_name="Cy",
        hashtag="cy",
        job_title="Clerk",
        tools=["messages.post"],
        autonomy="approved_autonomous",
    )
    standing = account.add(
        "/governance/standing-approvals",
        agent_id=poster["id"],
        tool="messages.post",
        note="Secret reason",
    )
    admin_db.execute(
        "insert into app.approval_decisions (tenant_id, approval_id, user_id, decision, note)"
        " values (%s, %s, %s, 'approved', 'Secret answer')",
        (account.workspace, ids["approval_id"], account.id),
    )
    department = account.add("/departments", name="Measured", kpis=[{"name": "Visits", "goal": 5}])
    account.add(
        "/performance/kpi-results",
        department_id=department["id"],
        kpi_id=department["kpis"][0]["id"],
        value=4,
        measured_on="2026-01-31",
        source="Secret source",
    )
    return {
        "rule_id": rules[0]["id"],
        "standing_id": standing[0]["id"],
        "action_type": "payment",
    }


def fill_ai(account, admin_db, ids):
    """AI work, as the engine would leave it."""
    account.ws("PUT", "/ai/providers/openai/key", json={"key": "sk-made-up-1234567890"})
    account.ws("PUT", f"/ai/budgets/agents/{ids['agent_id']}", json={"monthly_micros": 1})
    run, call, memory = (str(uuid.uuid4()) for _ in range(3))
    names = {"t": account.workspace, "u": account.id, "run": run, "call": call, "memory": memory}
    names |= {"agent": ids["agent_id"], "task": ids["task_id"], "document": ids["document_id"]}
    for statement in (
        "insert into app.executions (id, tenant_id, task_id, agent_id, root_id, requested_by,"
        " complexity, status, finished_at) values (%(run)s, %(t)s, %(task)s, %(agent)s, %(run)s,"
        " %(u)s, 'simple', 'succeeded', now())",
        "insert into app.execution_events (tenant_id, execution_id, kind, origin, message)"
        " values (%(t)s, %(run)s, 'note', 'model', 'Secret thought')",
        "insert into app.execution_checkpoints (tenant_id, execution_id, checkpoint_id, type,"
        " checkpoint, metadata_type, metadata) values (%(t)s, %(run)s, '1', 'x', '', 'x', '')",
        "insert into app.execution_checkpoint_writes (tenant_id, execution_id, checkpoint_id,"
        " graph_task_id, position, channel, type, value)"
        " values (%(t)s, %(run)s, '1', 'x', 0, 'x', 'x', '')",
        "insert into app.tool_calls (id, tenant_id, execution_id, call_ref, tool, arguments, risk,"
        " status) values (%(call)s, %(t)s, %(run)s, 'c1', 'tasks.read', '{}', 'low', 'succeeded')",
        "insert into app.drafts (tenant_id, execution_id, agent_id, kind, title, body)"
        " values (%(t)s, %(run)s, %(agent)s, 'report', 'Secret draft', 'x')",
        "insert into app.agent_memories (id, tenant_id, agent_id, content, status, written_by)"
        " values (%(memory)s, %(t)s, %(agent)s, 'Secret note', 'suggested', 'x')",
        "insert into app.agent_proposals (tenant_id, agent_id, brief, profile, model, simulated,"
        " created_by) values (%(t)s, %(agent)s, 'Secret brief', '{}', 'x', true, %(u)s)",
        "insert into app.notifications (tenant_id, user_id, kind, title, execution_id)"
        " values (%(t)s, %(u)s, 'run_succeeded', 'Secret title', %(run)s)",
        "insert into app.document_chunks (tenant_id, document_id, position, content)"
        " values (%(t)s, %(document)s, 1000, 'Secret text')",
    ):
        admin_db.execute(statement, names)
    return {"execution_id": run, "memory_id": memory} | fill_initiative(account, admin_db, names)


def fill_integration(account, admin_db, ids):
    """A connected service, a file to be removed and a note drawn from a file."""
    made = str(uuid.uuid4())
    names = {"t": account.workspace, "u": account.id, "id": made, "agent": ids["agent_id"]}
    names |= {"memory": ids["memory_id"], "document": ids["document_id"]}
    names["hash"] = uuid.uuid4().bytes * 2
    for statement in (
        "insert into app.integration_connections (id, tenant_id, connector, name, status, account,"
        " secret_ciphertext, connected_by) values (%(id)s, %(t)s, 'gmail', 'Secret mailbox',"
        " 'authenticated', 'secret@example.com', 'x', %(u)s)",
        "insert into app.integration_agents (tenant_id, connection_id, agent_id)"
        " values (%(t)s, %(id)s, %(agent)s)",
        "insert into app.integration_events (tenant_id, connection_id, kind, succeeded, message,"
        " actor) values (%(t)s, %(id)s, 'tested', true, 'Secret event', 'x')",
        "insert into app.integration_sign_ins (state_hash, tenant_id, user_id, connector, name,"
        " secret_ciphertext, expires_at)"
        " values (%(hash)s, %(t)s, %(u)s, 'gmail', 'Secret', 'x', now() + interval '1 day')",
        # Not due, so that the engine in another test leaves it alone.
        "insert into app.file_removals (tenant_id, storage_key, try_at)"
        " values (%(t)s, 'x', now() + interval '1 day')",
        "insert into app.memory_documents (tenant_id, memory_id, document_id)"
        " values (%(t)s, %(memory)s, %(document)s)",
    ):
        admin_db.execute(statement, names)
    return {"integration_id": made, "connector": "gmail", "number": 1}


def fill_workflow(account, admin_db, ids):
    """Projects, a task with everything on it, and a workflow with a run."""
    project = account.add("/projects", name="Secret project")["id"]
    first = account.add("/tasks", title="Secret first task", project_id=project)["id"]
    second = account.add("/tasks", title="Secret second task", depends_on=[first])["id"]
    account.add(f"/tasks/{second}/comments", body="Secret comment")
    file = {"document_id": ids["document_id"], "kind": "attachment"}
    account.add(f"/tasks/{second}/documents", **file)
    connection = account.add("/connections", name="Secret hook", url="https://example.com/secret")
    workflow = account.add("/workflows", name="Secret workflow")
    path = f"/workflows/{workflow['id']}"
    version = account.ws("POST", f"{path}/versions", json={"revision": 1}).json()["versions"][0]
    active = account.ws("POST", f"{path}/activate", json={"version_id": version["id"]})
    assert active.status_code == 200, active.text
    run = account.add(f"{path}/runs")["id"]
    admin_db.execute(
        "insert into app.workflow_starts (tenant_id, workflow_id, kind, status, reason)"
        " values (%s, %s, 'event', 'skipped', 'Secret reason')",
        (account.workspace, workflow["id"]),
    )
    # The engine tests share one queue, and this run is not for them.
    admin_db.execute("update app.workflow_runs set check_at = null where id = %s", (run,))
    return {
        "project_id": project,
        "connection_id": connection["connection"]["id"],
        "workflow_id": workflow["id"],
        "workflow_run_id": run,
    }


def fill_initiative(account, admin_db, names):
    """An initiative of the Chief of Staff, as the coordinator would leave it."""
    objective = account.ws("POST", "/objectives", json={"title": "Secret objective"}).json()[0]
    keys = ("initiative", "item", "earlier", "second", "issue", "executive_report")
    keys += ("round", "daily_report", "recommendation")
    names = {**names, **{key: str(uuid.uuid4()) for key in keys}}
    for statement in (
        "insert into app.tasks (id, tenant_id, title, created_by)"
        " values (%(second)s, %(t)s, 'Secret part', %(u)s)",
        "insert into app.initiatives (id, tenant_id, title, requested_by, chief_agent_id,"
        " lead_task_id, budget_micros, check_at) values (%(initiative)s, %(t)s,"
        " 'Secret initiative', %(u)s, %(agent)s, %(task)s, 1000, null)",
        "insert into app.initiative_documents values (%(t)s, %(initiative)s, %(document)s)",
        "insert into app.work_items (id, tenant_id, initiative_id, task_id, key, position, round)"
        " values (%(earlier)s, %(t)s, %(initiative)s, %(task)s, 'a', 1, 1),"
        " (%(item)s, %(t)s, %(initiative)s, %(second)s, 'b', 2, 1)",
        "insert into app.work_item_dependencies values (%(t)s, %(item)s, %(earlier)s)",
        "insert into app.work_item_documents values (%(t)s, %(item)s, %(document)s)",
        "insert into app.collaboration_messages (tenant_id, initiative_id, parent_task_id,"
        " task_id, kind, requested_by, sender_agent_id, recipient_user_id, instruction)"
        " values (%(t)s, %(initiative)s, %(task)s, %(task)s, 'reply', %(u)s, %(agent)s, %(u)s,"
        " 'Secret message')",
        "insert into app.initiative_issues (id, tenant_id, initiative_id, kind, title)"
        " values (%(issue)s, %(t)s, %(initiative)s, 'risk', 'Secret issue')",
        "insert into app.executive_reports (id, tenant_id, initiative_id, execution_id, version,"
        """ body, facts) values (%(executive_report)s, %(t)s, %(initiative)s, %(run)s, 1,
        '{"headline": "Secret report", "summary": "x", "findings": [{"item_key": "a",
        "finding": "x"}], "decisions": [], "next_steps": []}',
        '{"items": [], "delivered": 0, "skipped": 0, "late": 0, "open_issues": 0,
        "cost_micros": 0}')""",
        "insert into app.report_rounds (id, tenant_id, report_date, timezone, requested_for,"
        " opens_at, closes_at, check_at) values (%(round)s, %(t)s, '2026-01-05', 'UTC', %(u)s,"
        " now(), now() + interval '1 hour', null)",
        "insert into app.daily_reports (id, tenant_id, round_id, kind, department_id,"
        " department_name, agent_id, agent_name, status, problem) select %(daily_report)s, %(t)s,"
        " %(round)s, 'department', d.id, d.name, %(agent)s, 'Secret agent', 'missing',"
        " 'Secret reason' from app.departments d where d.tenant_id = %(t)s limit 1",
        "insert into app.report_recommendations (id, tenant_id, report_id, position, body)"
        " values (%(recommendation)s, %(t)s, %(daily_report)s, 1, 'Secret recommendation')",
        "insert into app.recommendation_updates (tenant_id, recommendation_id, report_id, state,"
        " body) values (%(t)s, %(recommendation)s, %(daily_report)s, 'done', 'Secret outcome')",
    ):
        admin_db.execute(statement, names)
    return {
        "objective_id": objective["id"],
        **{f"{key}_id": names[key] for key in ("initiative", "issue", "executive_report")},
        "daily_report_id": names["daily_report"],
        "recommendation_id": names["recommendation"],
        "report_round_id": names["round"],
    }


@alone
def test_database_shows_only_the_current_tenant_in_every_table(
    owner, sign_up, restricted, admin_db
):
    other = sign_up()
    other.create_workspace("Other")
    fill(owner, admin_db)
    fill(other, admin_db)
    tables = [row["relname"] for row in admin_db.execute(TENANT_TABLES)]
    assert len(tables) > 15
    for table in PLATFORM_ONLY:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), restricted.transaction():
            restricted.execute(f"select * from app.{table}")
    for table in set(tables) - PLATFORM_ONLY:
        set_context(restricted)
        assert restricted.execute(f"select * from app.{table}").fetchall() == [], table
        set_context(restricted, owner.id, owner.workspace)
        rows = restricted.execute(f"select * from app.{table}").fetchall()
        assert rows, f"add a {table} record to fill()"
        assert {str(r["tenant_id"]) for r in rows} == {owner.workspace}, table
    for table, mine in (("tenants", owner.workspace), ("users", owner.id)):
        rows = restricted.execute(f"select id from app.{table}").fetchall()
        assert [str(r["id"]) for r in rows] == [mine]


def test_database_refuses_writes_to_another_tenant(owner, sign_up, restricted):
    other = sign_up()
    other.create_workspace("Other")
    set_context(restricted, owner.id, owner.workspace)
    target = (other.workspace,)
    assert (
        restricted.execute("update app.tenants set name = 'Taken' where id = %s", target).rowcount
        == 0
    )
    assert (
        restricted.execute("delete from app.memberships where tenant_id = %s", target).rowcount == 0
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        restricted.execute(
            "insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type)"
            " values (%s, 'user', %s, 'x', 'forged', 'x')",
            (other.workspace, owner.id),
        )


@pytest.mark.parametrize(
    "statement",
    [
        "update app.audit_log set action = 'x'",
        "delete from app.audit_log",
        "insert into app.memberships (tenant_id, user_id, role_id) values (%(t)s, %(u)s, gen_random_uuid())",
    ],
)
def test_audit_log_is_append_only_and_memberships_cannot_be_forged(statement, owner, restricted):
    set_context(restricted, owner.id, owner.workspace)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        restricted.execute(statement, {"t": owner.workspace, "u": owner.id})


def company_routes(client):
    paths = client.app.openapi()["paths"]
    return [
        (method.upper(), path)
        for path, methods in paths.items()
        if path.startswith("/v1/workspaces/{workspace_id}")
        for method in methods
    ]


@alone
def test_every_company_route_hides_another_companys_workspace(client, owner, sign_up, admin_db):
    ids = fill(owner, admin_db)
    outsider = sign_up()
    outsider.create_workspace("Other")
    routes = company_routes(client)
    assert len(routes) > 40
    for method, path in routes:
        url = path.format(workspace_id=owner.workspace, **ids)
        response = outsider.call(method, url, json={} if method != "GET" else None)
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "workspace_not_found",
        ), (method, path)
        # The same answer as for a company that does not exist, so existence does not leak.
        missing = outsider.call(method, path.format(workspace_id=uuid.uuid4(), **ids))
        assert missing.json() == response.json()
    assert outsider.ws("GET", "/members", params={"q": owner.email}).json()["total"] == 0


@alone
def test_every_record_route_rejects_another_companys_ids(client, owner, sign_up, admin_db):
    """The outsider uses their own workspace in the URL with someone else's record ids."""
    ids = fill(owner, admin_db)
    outsider = sign_up()
    outsider.create_workspace("Other")
    bodies = {
        "/members/{member_id}": {"status": "suspended"},
        "/departments/{department_id}": {"name": "Taken", "updated_at": "2026-01-01T00:00:00Z"},
        "/roles/{role_id}": {"name": "Taken", "permissions": []},
        "/agents/{agent_id}": {
            "display_name": "T",
            "hashtag": "taken",
            "job_title": "Taken",
            "version": 1,
        },
        "/agents/{agent_id}/status": {"status": "archived"},
        "/daily-reports/recommendations/{recommendation_id}/decision": {"decision": "approved"},
        "/weekly-reports/recommendations/{recommendation_id}/decision": {"decision": "approved"},
        "/weekly-reports/recommendations/{recommendation_id}/finish": {"note": "Done"},
        "/weekly-reports/recommendations/{recommendation_id}": {
            "department_id": str(uuid.uuid4()),
            "due_on": None,
        },
        "/tasks/{task_id}": {"title": "Taken"},
        "/tasks/{task_id}/status": {"status": "done"},
        "/channels/{channel_id}": {"description": "Taken", "is_archived": True},
        "/channels/{channel_id}/messages": {"body": "Taken"},
        "/approvals/{approval_id}/decision": {"decision": "approved"},
        "/approvals/{approval_id}/carried-out": {"note": "Taken"},
        "/documents/{document_id}": {"name": "Taken", "category": "other"},
        "/documents/{document_id}/access": {"ai_shared": True},
        "/agents/{agent_id}/memories/{memory_id}/expiry": {"expires_on": None},
        "/integrations/{integration_id}": {"name": "Taken", "enabled": True, "audience": "mine"},
        "/ai/budgets/departments/{department_id}": {"monthly_micros": 1},
        "/ai/budgets/agents/{agent_id}": {"monthly_micros": 1},
        "/tasks/{task_id}/executions": {},
        "/agents/{agent_id}/memories": {"content": "Taken"},
        "/objectives/{objective_id}": {"title": "Taken"},
        "/initiatives/{initiative_id}/messages": {"body": "Taken"},
        "/initiatives/{initiative_id}/plan/confirm": {"version": 0},
        "/initiatives/{initiative_id}/limits": {"budget_micros": 1000, "due_on": None},
        "/initiatives/{initiative_id}/reports/{executive_report_id}/review": {
            "decision": "accepted"
        },
        "/tasks/{task_id}/ask": {"message": "Taken"},
        "/agents/{agent_id}/conversations": {"message": "Taken"},
        "/information-requests/{request_id}/answer": {"note": "Taken"},
        "/information-requests/{request_id}/review": {"decision": "verify"},
        "/information-requests/{request_id}/cancel": {"note": "Taken"},
        "/information-requests/{request_id}/reassign": {
            "member_id": ids["member_id"],
            "due_on": str(date.today()),
        },
        "/requirements/{requirement_id}": {
            "department_id": ids["department_id"],
            "title": "Taken",
            "kind": "standing",
            "frequency": "yearly",
        },
        "/registers/{register_id}": {
            "name": "Taken",
            "department_id": ids["department_id"],
            "fields": [{"key": "a", "name": "A"}],
        },
        "/registers/{register_id}/records": {"title": "Taken"},
        "/registers/{register_id}/records/{record_id}": {"title": "Taken", "version": 1},
        "/tasks/{task_id}/progress": {"progress": 50},
        "/tasks/{task_id}/comments": {"body": "Taken"},
        "/tasks/{task_id}/documents": {"document_id": ids["document_id"], "kind": "attachment"},
        "/projects/{project_id}": {"name": "Taken"},
        "/workflows/{workflow_id}": {"name": "Taken", "graph": {}, "revision": 1},
        "/workflows/{workflow_id}/versions": {"revision": 1},
        "/workflows/{workflow_id}/activate": {"version_id": ids["workflow_id"]},
        "/workflows/{workflow_id}/status": {"status": "inactive"},
        "/workflows/{workflow_id}/runs": {},
        "/connections/{connection_id}": {"name": "Taken"},
        "/support-access/{access_id}": {"decision": "approve"},
        "/schedules/{schedule_id}": {
            "name": "Taken",
            "trigger": {"kind": "time", "every": "day", "at": "09:00"},
            "action": {"kind": "agent_check"},
        },
        "/schedules/{schedule_id}/status": {"status": "paused"},
        "/issues/{issue_id}/resolve": {"action": "note", "note": "Taken"},
    }
    prefix = "/v1/workspaces/{workspace_id}"
    checked = 0
    uploads = ("/portrait", "{document_id}/versions")
    for method, path in company_routes(client):
        tail = path.removeprefix(prefix)
        # A provider is the same for every company, so its routes carry no record of one.
        if "{" not in tail.replace("{provider}", "").replace("{connector}", "").replace(
            "{action_type}", ""
        ):
            continue
        body = None if method in ("GET", "DELETE") else bodies.get(tail)
        sent = {"files": {"file": ("a.png", png())}} if tail.endswith(uploads) else {}
        if method in ("GET", "DELETE") or not sent:
            sent = {"json": body}
        response = outsider.ws(method, tail.format(**ids), **sent)
        assert response.status_code == 404, (method, tail, response.text)
        assert "Secret" not in response.text
        checked += 1
    assert checked > 18


@alone
def test_records_cannot_be_linked_to_another_company(owner, sign_up, admin_db):
    ids = fill(owner, admin_db)
    outsider = sign_up()
    outsider.create_workspace("Other")
    foreign = {"department_id": ids["department_id"]}
    agent = {"display_name": "A", "hashtag": "abc", "job_title": "Analyst"}
    invitation = {"email": "z@example.com", "role_id": outsider.role_id("employee")}
    attempts = [
        ("POST", "/tasks", {"title": "Task", **foreign}),
        ("POST", "/tasks", {"title": "Task", "assignee_member_id": ids["member_id"]}),
        ("POST", "/approvals", {"title": "Ask", **foreign}),
        ("POST", "/agents", {**agent, **foreign}),
        ("POST", "/agents", {**agent, "manager_agent_id": ids["agent_id"]}),
        ("POST", "/agents", {**agent, "manager_member_id": ids["member_id"]}),
        ("POST", "/agents", {**agent, "collaborator_ids": [ids["agent_id"]]}),
        ("POST", "/agents", {**agent, "document_ids": [ids["document_id"]]}),
        ("POST", "/agents", {**agent, "template_id": ids["template_id"]}),
        ("POST", "/tasks", {"title": "Task", "assignee_agent_id": ids["agent_id"]}),
        ("POST", "/tasks", {"title": "Task", "project_id": ids["project_id"]}),
        ("POST", "/tasks", {"title": "Task", "parent_task_id": ids["task_id"]}),
        ("POST", "/tasks", {"title": "Task", "depends_on": [ids["task_id"]]}),
        ("POST", "/projects", {"name": "Project", **foreign}),
        ("POST", "/workflows", {"name": "Workflow", **foreign}),
        ("POST", "/registers", {"name": "List", "fields": [{"key": "a", "name": "A"}], **foreign}),
        ("POST", "/departments", {"name": "Ops", "parent_id": ids["department_id"]}),
        ("POST", "/departments", {"name": "Ops", "document_ids": [ids["document_id"]]}),
        ("POST", "/departments", {"name": "Ops", "manager_member_id": ids["member_id"]}),
        ("POST", "/invitations", {**invitation, **foreign}),
        ("PATCH", f"/members/{outsider.member_id()}", foreign),
        ("POST", "/approvals", {"title": "Ask", "revises_id": ids["approval_id"]}),
    ]
    for method, path, body in attempts:
        response = outsider.ws(method, path, json=body)
        assert (response.status_code, response.json()["error"]["code"]) == (
            422,
            "invalid_reference",
        ), (path, response.text)
    assert outsider.upload(**foreign).status_code == 422
    stolen = outsider.ws("POST", "/invitations", json={**invitation, "role_id": ids["role_id"]})
    assert stolen.status_code == 404
    rule = {**foreign, "max_autonomy": "advisory"}
    assert outsider.ws("PUT", "/governance/autonomy-rules", json=rule).status_code == 404
    for scope in (foreign, {"agent_id": ids["agent_id"]}):
        assert outsider.ws("GET", "/performance", params=scope).status_code == 404
        records = {**scope, "measure": "tasks_completed"}
        assert outsider.ws("GET", "/performance/records", params=records).status_code == 404
    for path in ("/tasks", "/documents", "/agents", "/members"):
        listed = outsider.ws("GET", path, params={"department_id": ids["department_id"]})
        assert listed.json()["total"] == 0


def test_browsers_cannot_reach_files_or_tables_directly(owner, admin_db):
    document = owner.upload(content=b"private").json()["id"]
    user = {"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {owner.token}"}
    stored = admin_db.execute(
        "select storage_key from app.document_versions where document_id = %s", (document,)
    ).fetchone()
    key = f"documents/{stored['storage_key']}"
    assert owner.workspace in key
    agent = owner.add("/agents", display_name="Ada", hashtag="ada", job_title="Analyst")
    portrait = owner.picture(agent["id"]).json()["portrait_id"]
    picture = f"portraits/{owner.workspace}/{portrait}"
    for path in (f"authenticated/{key}", f"public/{key}", key, f"public/{picture}", picture):
        response = httpx.get(f"{SUPABASE_URL}/storage/v1/object/{path}", headers=user)
        assert response.status_code in (400, 403, 404)
        assert b"private" != response.content
    tables = httpx.get(f"{SUPABASE_URL}/rest/v1/tasks", headers={**user, "Accept-Profile": "app"})
    assert tables.status_code >= 400


def test_context_does_not_leak_between_requests(owner, sign_up):
    stranger = sign_up()
    for _ in range(12):
        assert owner.ws("GET", "/members").status_code == 200
        assert stranger.call("GET", "/v1/me").json()["workspaces"] == []
