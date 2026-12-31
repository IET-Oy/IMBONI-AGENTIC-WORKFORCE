"""Records that departments keep, for people."""

from tests.test_workspace import code

FIELDS = [
    {"key": "price", "name": "Price", "kind": "number", "required": True},
    {"key": "due", "name": "Due", "kind": "date"},
    {"key": "state", "name": "State", "kind": "choice", "options": ["Open", "Paid"]},
]


def place(owner, name="Finance & Accounting"):
    found = owner.ws("GET", "/departments").json()
    return next(d["id"] for d in found if d["name"] == name)


def keep(owner, **more):
    body = {"name": "Bills", "department_id": place(owner), "fields": FIELDS, **more}
    return owner.add("/registers", **body)


def save(account, register, title="Rent", **values):
    path = f"/registers/{register['id']}/records"
    return account.ws("POST", path, json={"title": title, "values": {"price": 5, **values}})


def test_a_new_company_has_empty_records_for_every_department(owner):
    registers = owner.ws("GET", "/registers").json()
    assert len({r["department_id"] for r in registers}) == 16
    assert sum(r["records"] for r in registers) == 0
    # Those about people, money, contracts and security are not for the whole company.
    private = {r["name"] for r in registers if r["visibility"] == "department"}
    assert {"Employee records", "Invoices and bills", "Contracts", "Security findings"} <= private
    assert owner.ws("POST", "/registers/defaults").json() == {"added": 0}
    gone = next(r for r in registers if r["name"] == "Stock")
    assert owner.ws("DELETE", f"/registers/{gone['id']}").status_code == 204
    assert owner.ws("POST", "/registers/defaults").json() == {"added": 1}


def test_values_are_checked(owner):
    register = keep(owner)
    path = f"/registers/{register['id']}/records"
    saved = save(owner, register, due="2027-01-31", state="Open").json()
    assert saved["values"] == {"price": 5, "due": "2027-01-31", "state": "Open"}
    for wrong in (
        {"price": "five"},
        {"price": "nan"},
        {"price": None},
        {"due": "31.1.2027"},
        {"state": "Lost"},
        {"other": "x"},
    ):
        assert code(save(owner, register, **wrong)) == (422, "invalid_value"), wrong
    one = f"{path}/{saved['id']}"
    changed = {"title": "Rent, May", "values": {"state": "Paid", "due": None}, "version": 1}
    after = owner.ws("PUT", one, json=changed).json()
    assert (after["values"], after["version"]) == ({"price": 5, "state": "Paid"}, 2)
    # Someone else had the old version open.
    assert code(owner.ws("PUT", one, json=changed)) == (409, "changed_meanwhile")
    assert owner.ws("GET", path, params={"q": "paid"}).json()["total"] == 1
    assert owner.ws("GET", path, params={"q": "100%"}).json()["total"] == 0
    # The log says what changed, never the values.
    log = owner.ws("GET", "/audit-log", params={"action": "record.updated"}).json()["items"][0]
    assert log["details"] == {"changed": ["Due", "Name", "State"]}
    assert owner.ws("DELETE", one).status_code == 204
    assert owner.ws("GET", path).json()["total"] == 0


def test_the_list_itself_can_change(owner):
    register = keep(owner)
    path = f"/registers/{register['id']}"
    save(owner, register, state="Open").raise_for_status()
    body = {**register, "name": "Costs", "fields": [{**FIELDS[0], "name": "Cost"}]}
    changed = owner.ws("PUT", path, json=body)
    assert changed.json()["fields"][0]["name"] == "Cost"
    # A field that was taken away goes from a record with its next change.
    record = owner.ws("GET", f"{path}/records").json()["items"][0]
    again = {"title": "Rent", "values": {"price": 6}, "version": record["version"]}
    done = owner.ws("PUT", f"{path}/records/{record['id']}", json=again).json()
    assert done["values"] == {"price": 6}
    other_kind = {**body, "fields": [{**FIELDS[0], "kind": "text"}]}
    assert code(owner.ws("PUT", path, json=other_kind)) == (422, "field_kind")
    assert code(owner.ws("DELETE", path)) == (409, "not_empty")
    again = {"name": "costs", "department_id": register["department_id"], "fields": FIELDS}
    assert code(owner.ws("POST", "/registers", json=again)) == (409, "name_taken")
    twice = {**again, "name": "Twice", "fields": [FIELDS[0], FIELDS[0]]}
    assert owner.ws("POST", "/registers", json=twice).status_code == 422


def test_who_sees_and_changes_records(owner, join):
    finance, hr = place(owner), place(owner, "Human Resources")
    private, shared = keep(owner), keep(owner, name="Shared", visibility="company")
    record = save(owner, private).json()
    accountant = join(owner, "employee", finance)
    manager = join(owner, "department_manager", finance)
    outsider = join(owner, "employee", hr)
    boss = join(owner, "department_manager", hr)
    reader = join(owner, "read_only", finance)
    administrator = join(owner, "administrator")
    path = f"/registers/{private['id']}"

    def names(account):
        return {r["name"] for r in account.ws("GET", "/registers").json()} & {"Bills", "Shared"}

    for account in (accountant, manager, reader, administrator):
        assert names(account) == {"Bills", "Shared"}
        assert account.ws("GET", f"{path}/records").json()["total"] == 1
    for account in (outsider, boss):
        assert names(account) == {"Shared"}
        assert code(account.ws("GET", f"{path}/records")) == (404, "register_not_found")
        assert code(save(account, private)) == (404, "register_not_found")
        one = f"{path}/records/{record['id']}"
        change = {"title": "Taken", "version": 1}
        assert account.ws("PUT", one, json=change).status_code == 404
    assert save(accountant, private).status_code == 201
    assert code(save(reader, private)) == (403, "not_allowed")
    # A department's manager looks after its own lists only.
    assert code(save(boss, shared)) == (403, "not_allowed")
    assert code(boss.ws("DELETE", f"/registers/{shared['id']}")) == (403, "not_allowed")
    assert code(accountant.ws("DELETE", f"/registers/{shared['id']}")) == (403, "not_allowed")
    foreign = {"name": "Mine", "department_id": finance, "fields": FIELDS}
    assert code(boss.ws("POST", "/registers", json=foreign)) == (403, "not_allowed")
    assert manager.ws("DELETE", f"/registers/{shared['id']}").status_code == 204
