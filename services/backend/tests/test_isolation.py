"""One company must never reach another company's data, at the API or in the database."""

import uuid

import psycopg
import pytest
from psycopg.rows import dict_row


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
    assert {t["relname"] for t in tables if not t["tenant_owned"]} == {"plans", "tenants", "users"}


def test_api_role_cannot_bypass_rls_or_reach_supabase_auth(admin_db, restricted):
    role = admin_db.execute(
        "select rolsuper, rolbypassrls, rolcreaterole from pg_roles where rolname = 'imboni_api'"
    ).fetchone()
    assert not any(role.values())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        restricted.execute("select * from auth.users")


@pytest.mark.parametrize(
    "table", ["users", "tenants", "memberships", "invitations", "subscriptions", "audit_log"]
)
def test_database_shows_only_the_current_tenant(table, owner, sign_up, restricted):
    other = sign_up()
    other.create_workspace("Other")
    for account in (owner, other):
        account.ws(
            "POST",
            "/invitations",
            json={"email": f"x{uuid.uuid4().hex}@example.com", "role": "member"},
        )

    set_context(restricted)
    assert restricted.execute(f"select * from app.{table}").fetchall() == []

    set_context(restricted, owner.id, owner.workspace)
    rows = restricted.execute(f"select * from app.{table}").fetchall()
    assert rows
    if table == "users":
        assert {str(r["id"]) for r in rows} == {owner.id}
    else:
        key = "id" if table == "tenants" else "tenant_id"
        assert {str(r[key]) for r in rows} == {owner.workspace}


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
        "insert into app.memberships (tenant_id, user_id, role) values (%(t)s, %(u)s, 'owner')",
    ],
)
def test_audit_log_is_append_only_and_memberships_cannot_be_forged(statement, owner, restricted):
    set_context(restricted, owner.id, owner.workspace)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        restricted.execute(statement, {"t": owner.workspace, "u": owner.id})


def test_api_hides_another_companys_workspace(owner, sign_up):
    outsider = sign_up()
    outsider.create_workspace("Other")
    member = owner.member_id()
    settings = {k: v for k, v in owner.ws("GET").json().items()}
    attempts = [
        ("GET", "", {}),
        ("PUT", "", {"json": settings}),
        ("GET", "/members", {}),
        ("PATCH", f"/members/{member}", {"json": {"role": "viewer"}}),
        ("DELETE", f"/members/{member}", {}),
        ("GET", "/invitations", {}),
        ("POST", "/invitations", {"json": {"email": "a@example.com", "role": "admin"}}),
        ("GET", "/audit-log", {}),
    ]
    for method, path, kwargs in attempts:
        response = outsider.ws(method, path, of=owner.workspace, **kwargs)
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "workspace_not_found",
        ), path
    # Same answer for a workspace that does not exist, so existence does not leak.
    assert (
        outsider.ws("GET", of=str(uuid.uuid4())).json()
        == outsider.ws("GET", of=owner.workspace).json()
    )
    assert outsider.ws("GET", "/members", params={"q": owner.email}).json()["total"] == 0


def test_api_rejects_another_companys_record_ids_inside_own_workspace(owner, sign_up):
    outsider = sign_up()
    outsider.create_workspace("Other")
    invitation = owner.ws(
        "POST", "/invitations", json={"email": "b@example.com", "role": "member"}
    ).json()
    assert (
        outsider.ws("PATCH", f"/members/{owner.member_id()}", json={"role": "viewer"}).status_code
        == 404
    )
    assert outsider.ws("DELETE", f"/members/{owner.member_id()}").status_code == 404
    assert outsider.ws("POST", f"/invitations/{invitation['id']}/revoke").status_code == 404


def test_context_does_not_leak_between_requests(owner, sign_up):
    stranger = sign_up()
    for _ in range(12):
        assert owner.ws("GET", "/members").status_code == 200
        assert stranger.call("GET", "/v1/me").json()["workspaces"] == []
