from concurrent.futures import ThreadPoolExecutor

import pytest


def code(response):
    return response.status_code, response.json()["error"]["code"]


def invite(account, email, role="employee"):
    # Read the roles as the owner would see them, even when the caller may not invite.
    body = {"email": email, "role_id": account.role_id(role)}
    return account.ws("POST", "/invitations", json=body)


def token_of(response):
    return response.json()["accept_url"].split("token=")[1]


# Workspace -----------------------------------------------------------------


def test_new_workspace_starts_with_owner_trial_and_audit_record(owner):
    body = owner.ws("GET").json()
    assert (body["country"], body["currency"], body["timezone"]) == ("KE", "KES", "Africa/Nairobi")
    assert body["my_role"] == "Company Owner/CEO"
    assert body["subscription"]["status"] == "trialing"
    assert body["subscription"]["seats_used"] == 1
    assert [e["action"] for e in owner.ws("GET", "/audit-log").json()["items"]] == [
        "requirement.defaults_added",
        "register.defaults_added",
        "department.defaults_added",
        "workspace.created",
    ]


@pytest.mark.parametrize(
    "bad", [{"timezone": "Mars/Base"}, {"country": "Kenya"}, {"currency": "kes"}, {"name": " "}]
)
def test_rejects_invalid_workspace_details(sign_up, bad):
    body = {"name": "Acme", "country": "KE", "currency": "KES", "timezone": "UTC", **bad}
    assert sign_up().call("POST", "/v1/workspaces", json=body).status_code == 422


def test_settings_update_is_saved_and_audited(owner):
    body = {
        **owner.ws("GET").json(),
        "name": "Acme Gulf",
        "working_days": [7, 1, 2, 3, 4],
        "work_start": "22:00",
        "work_end": "06:00",
    }
    assert owner.ws("PUT", json=body).status_code == 200
    saved = owner.ws("GET").json()
    assert (saved["name"], saved["working_days"], saved["work_start"]) == (
        "Acme Gulf",
        [1, 2, 3, 4, 7],
        "22:00:00",
    )
    entry = owner.ws("GET", "/audit-log", params={"action": "workspace.updated"}).json()["items"][0]
    assert entry["details"]["name"] == {"from": "Acme", "to": "Acme Gulf"}
    assert "timezone" not in entry["details"]
    owner.ws("PUT", json=body)
    assert (
        owner.ws("GET", "/audit-log", params={"action": "workspace.updated"}).json()["total"] == 1
    )


def test_suspended_workspace_is_read_only(owner, admin_db):
    admin_db.execute(
        "update app.tenants set status = 'suspended' where id = %s", (owner.workspace,)
    )
    assert owner.ws("GET").status_code == 200
    assert code(invite(owner, "c@example.com")) == (403, "workspace_inactive")


# Roles ---------------------------------------------------------------------


@pytest.mark.parametrize("role", ["department_manager", "supervisor", "employee", "read_only"])
def test_ordinary_roles_cannot_administer(owner, join, role):
    person = join(owner, role)
    settings = person.ws("GET").json()
    assert person.ws("GET", "/members").status_code == 200
    for response in (
        person.ws("PUT", json=settings),
        person.ws("GET", "/invitations"),
        invite(person, "d@example.com"),
        person.ws("GET", "/audit-log"),
        person.ws(
            "PATCH", f"/members/{person.member_id()}", json={"role_id": owner.role_id("owner")}
        ),
        person.ws("DELETE", f"/members/{owner.member_id()}"),
    ):
        assert code(response) == (403, "not_allowed")


def test_admin_cannot_touch_or_create_owners(owner, join):
    admin = join(owner, "administrator")
    owner_id, admin_id = owner.member_id(), admin.member_id()
    assert code(
        admin.ws("PATCH", f"/members/{admin_id}", json={"role_id": owner.role_id("owner")})
    ) == (
        403,
        "not_allowed",
    )
    assert code(admin.ws("PATCH", f"/members/{owner_id}", json={"status": "suspended"})) == (
        403,
        "not_allowed",
    )
    assert code(admin.ws("DELETE", f"/members/{owner_id}")) == (403, "not_allowed")
    assert invite(owner, "e@example.com", "owner").status_code == 422


def test_last_owner_cannot_leave_until_ownership_is_shared(owner, join):
    admin = join(owner, "administrator")
    mine = owner.member_id()
    for response in (
        owner.ws("DELETE", f"/members/{mine}"),
        owner.ws("PATCH", f"/members/{mine}", json={"role_id": owner.role_id("employee")}),
        owner.ws("PATCH", f"/members/{mine}", json={"status": "suspended"}),
    ):
        assert code(response) == (409, "last_owner")
    # Nothing from the refused attempts may be recorded as if it had happened.
    assert owner.ws("GET", "/audit-log", params={"action": "member.left"}).json()["total"] == 0
    assert (
        owner.ws(
            "PATCH", f"/members/{admin.member_id()}", json={"role_id": owner.role_id("owner")}
        ).status_code
        == 200
    )
    assert owner.ws("DELETE", f"/members/{mine}").status_code == 204
    assert owner.ws("GET").status_code == 404


def test_two_owners_cannot_remove_each_other_at_once(owner, join):
    second = join(owner, "administrator")
    first_id, second_id = owner.member_id(), second.member_id()
    owner.ws("PATCH", f"/members/{second_id}", json={"role_id": owner.role_id("owner")})
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(owner.ws, "DELETE", f"/members/{second_id}")
        b = pool.submit(second.ws, "DELETE", f"/members/{first_id}")
    assert sorted([a.result().status_code, b.result().status_code]) == [204, 404]


def test_suspension_takes_effect_immediately(owner, join):
    person = join(owner, "department_manager")
    path = f"/members/{person.member_id()}"
    assert owner.ws("PATCH", path, json={"status": "suspended"}).json()["status"] == "suspended"
    assert person.ws("GET").status_code == 404
    assert person.call("GET", "/v1/me").json()["workspaces"] == []
    owner.ws("PATCH", path, json={"status": "active"})
    assert person.ws("GET").status_code == 200


def test_owner_can_deactivate_the_company(owner, join):
    admin = join(owner, "administrator")
    assert code(admin.ws("POST", "/deactivate", json={"company_name": "Acme"})) == (
        403,
        "not_allowed",
    )
    assert code(owner.ws("POST", "/deactivate", json={"company_name": "acme"})) == (
        422,
        "name_mismatch",
    )
    assert owner.ws("POST", "/deactivate", json={"company_name": "Acme"}).status_code == 204
    assert owner.ws("GET").json()["status"] == "cancelled"
    assert code(invite(owner, "h@example.com")) == (403, "workspace_inactive")


def test_closing_an_account_ends_access_but_never_strands_a_company(owner, join):
    assert code(owner.call("POST", "/v1/me/deactivate")) == (409, "last_owner")
    assert owner.ws("GET").status_code == 200
    person = join(owner, "employee")
    member = person.member_id()
    assert person.call("POST", "/v1/me/deactivate").status_code == 204
    assert code(person.call("GET", "/v1/me")) == (403, "account_inactive")
    assert code(person.ws("GET")) == (403, "account_inactive")
    assert code(owner.ws("PATCH", f"/members/{member}", json={"status": "active"})) == (
        409,
        "account_inactive",
    )


def test_member_can_leave(owner, join):
    person = join(owner, "read_only")
    assert person.ws("DELETE", f"/members/{person.member_id()}").status_code == 204
    entry = owner.ws("GET", "/audit-log", params={"action": "member.left"}).json()["items"][0]
    assert entry["actor_label"] == "Read Only Person"


# Invitations ---------------------------------------------------------------


def test_invitation_works_once_and_only_for_the_invited_person(owner, sign_up):
    invited, thief = sign_up("Ina Invited"), sign_up()
    response = invite(owner, invited.email.upper(), "supervisor")
    assert response.json()["email_delivery"] == "unavailable"
    body = {"json": {"token": token_of(response)}}
    for path in ("/v1/invitations/preview", "/v1/invitations/accept"):
        assert code(thief.call("POST", path, **body)) == (404, "invitation_invalid")
    assert (
        invited.call("POST", "/v1/invitations/preview", **body).json()["workspace_name"] == "Acme"
    )
    assert invited.call("POST", "/v1/invitations/accept", **body).status_code == 200
    assert code(invited.call("POST", "/v1/invitations/accept", **body)) == (
        404,
        "invitation_invalid",
    )
    assert code(invite(owner, invited.email)) == (409, "already_member")


def test_token_is_not_stored_or_listed(owner, admin_db):
    token = token_of(invite(owner, "f@example.com"))
    assert token not in owner.ws("GET", "/invitations").text
    assert token not in owner.ws("GET", "/audit-log").text
    row = admin_db.execute(
        "select * from app.invitations where tenant_id = %s", (owner.workspace,)
    ).fetchone()
    assert token not in str(row)


def test_revoked_and_expired_invitations_fail(owner, sign_up, admin_db):
    revoked, expired = sign_up(), sign_up()
    first, second = invite(owner, revoked.email), invite(owner, expired.email)
    assert owner.ws("POST", f"/invitations/{first.json()['id']}/revoke").status_code == 204
    assert code(owner.ws("POST", f"/invitations/{first.json()['id']}/revoke")) == (
        409,
        "invitation_closed",
    )
    admin_db.execute(
        "update app.invitations set expires_at = now() where id = %s", (second.json()["id"],)
    )
    for person, response in ((revoked, first), (expired, second)):
        attempt = person.call("POST", "/v1/invitations/accept", json={"token": token_of(response)})
        assert code(attempt) == (404, "invitation_invalid")
    assert owner.ws("GET", "/invitations", params={"status": "expired"}).json()["total"] == 1
    assert invite(owner, expired.email).status_code == 201


def test_duplicate_pending_invitation_is_refused(owner):
    invite(owner, "g@example.com")
    assert code(invite(owner, "G@example.com")) == (409, "already_invited")


def test_user_limit_holds_under_concurrent_invitations(owner):
    limit = owner.ws("GET").json()["subscription"]["seats_limit"]
    role = owner.role_id("employee")

    def attempt(n):
        body = {"email": f"seat{n}@example.com", "role_id": role}
        return owner.ws("POST", "/invitations", json=body).status_code

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(limit + 4)))
    assert results.count(201) == limit - 1
    assert results.count(409) == 5
    assert code(invite(owner, "late@example.com")) == (409, "user_limit_reached")


# Lists ---------------------------------------------------------------------


def test_member_search_filter_sort_and_paging(owner, join):
    join(owner, "read_only")
    join(owner, "administrator")

    def names(**p):
        items = owner.ws("GET", "/members", params=p).json()["items"]
        return [m["full_name"] for m in items]

    assert names(sort="role") == ["Administrator Person", "Olive Owner", "Read Only Person"]
    assert names(sort="-name") == ["Read Only Person", "Olive Owner", "Administrator Person"]
    assert names(q="olive") == ["Olive Owner"]
    assert names(q="%") == []
    assert names(role_id=owner.role_id("read_only")) == ["Read Only Person"]
    page = owner.ws("GET", "/members", params={"page": 2, "page_size": 2, "sort": "role"}).json()
    assert (page["total"], [m["full_name"] for m in page["items"]]) == (3, ["Read Only Person"])


def test_audit_log_filters_by_date(owner):
    entry = owner.ws("GET", "/audit-log").json()["items"][0]

    def total(**p):
        return owner.ws("GET", "/audit-log", params=p).json()["total"]

    assert total(since=entry["created_at"]) == 4
    assert total(until=entry["created_at"]) == 0
    assert total(q="olive") == 4


def test_profile_name_can_be_changed(owner):
    assert (
        owner.call("PATCH", "/v1/me", json={"full_name": " New Name "}).json()["full_name"]
        == "New Name"
    )
    assert owner.call("PATCH", "/v1/me", json={"full_name": " "}).status_code == 422


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
