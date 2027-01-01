"""The CEO's reporting centre: what it counts, what is behind it and who may see it.

The reports in these tests come from a script (tests/stand_in.py), not from a real AI service."""

from datetime import date, timedelta

import pytest

from tests.test_daily_reports import finish, line, read
from tests.test_default_workforce import register_of, team  # noqa: F401 - a fixture
from tests.test_information_requests import expense
from tests.test_weekly_reports import (  # noqa: F401 - reported and script are fixtures
    a_week_ago,
    ask,
    chosen,
    reported,
    script,
    week,
)

pytestmark = pytest.mark.xdist_group("engine")

CENTRE = "/reporting-centre"


def get(account, path="", **params):
    response = account.ws("GET", f"{CENTRE}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def charts(account, **params):
    return {c["code"]: c for c in get(account, "/analytics", **params)["charts"]}


def totals(chart):
    return {s["code"]: s["total"] for s in chart["series"]}


def invoice(account, title, amount, **values):
    register = register_of(account, "invoices")
    values = {
        "direction": "To a customer",
        "other_party": "Harbour",
        "amount": amount,
        "currency": "EUR",
        "issued_on": str(date.today()),
        **values,
    }
    return account.add(f"/registers/{register['id']}/records", title=title, values=values)


def test_an_empty_company_shows_nothing_invented(owner):
    view = get(owner)
    assert (view["daily"], view["weekly"], view["missing"]) == (None, None, [])
    assert view["recommendations"]["waiting"] == 0 and view["risks"] == []
    found = get(owner, "/analytics")
    assert found["hidden"] == [] and found["currencies"] == []
    for chart in found["charts"]:
        assert set(totals(chart).values()) == {0} and chart["note"], chart["code"]
    money = next(c for c in found["charts"] if c["code"] == "finance")
    assert "No financial data yet" in money["note"]


def test_every_bar_is_the_number_of_its_records(owner, team, engine, admin_db):  # noqa: F811
    today, past = str(date.today()), str(date.today() - timedelta(days=3))
    ada, finn = team["ada"], team["finn"]
    finish(owner, ada, "In time", due_on=today)
    finish(owner, ada, "Too late", due_on=past)
    owner.add("/tasks", title="Still open", assignee_agent_id=finn["id"], due_on=past)
    gone = owner.add("/tasks", title="Given up", assignee_agent_id=finn["id"])
    owner.ws("PUT", f"/tasks/{gone['id']}/status", json={"status": "cancelled"}).raise_for_status()
    invoice(owner, "One", 100)
    invoice(owner, "Two", 50.5)
    invoice(owner, "A bill", 30, direction="From a supplier")
    expense(owner, currency="EUR", spent_on=today)
    ask(owner)
    engine()

    found = charts(owner, reports="week")
    assert totals(found["performance"]) == {"on_time": 1, "late": 1}
    assert totals(found["completion"]) == {"created": 4, "completed": 2}
    assert totals(found["outstanding"]) == {"in_time": 0, "overdue": 1}
    assert totals(found["finance"]) == {"invoiced": 150.5, "bills": 30, "expenses": 41.5}
    assert found["finance"]["unit"] == "EUR"
    assert totals(found["compliance"]) == {"on_time": 16, "late": 0, "missing": 0}
    assert totals(found["recommendations"])["made"] > 0
    assert totals(found["risks"])["high"] > 0
    checked = 0
    for code, chart in found.items():
        for series in chart["series"]:
            for point in chart["points"]:
                behind = get(
                    owner,
                    "/records",
                    chart=code,
                    series=series["code"],
                    day=point["day"],
                    reports="week",
                    page_size=100,
                )
                value = point["values"][series["code"]]
                counted = (
                    sum(r["amount"] for r in behind["items"])
                    if code == "finance"
                    else behind["total"]
                )
                assert counted == value, (code, series["code"], point["day"])
                checked += bool(value)
    assert checked > 10
    # The daily reports are counted apart, and there are none.
    assert set(totals(charts(owner)["compliance"]).values()) == {0}
    late = get(owner, "/records", chart="performance", series="late")
    (task,) = late["items"]
    assert (task["type"], task["title"], task["who"]) == ("task", "Too late", ada["display_name"])
    assert get(owner, "/records", chart="completion", q="too LATE")["total"] == 2


def test_by_department_period_and_currency(owner, team, admin_db):  # noqa: F811
    finish(owner, team["ada"], "Files")
    finish(owner, team["finn"], "Books")
    place = team["finn"]["department_id"]
    assert totals(charts(owner, department_id=place)["completion"])["completed"] == 1
    admin_db.execute(
        "update app.tasks set completed_at = completed_at - interval '60 days'"
        " where tenant_id = %s and title = 'Books'",
        (owner.workspace,),
    )
    today = date.today()
    recent = {"since": str(today - timedelta(days=9)), "until": str(today)}
    found = get(owner, "/analytics", **recent)
    done = next(c for c in found["charts"] if c["code"] == "completion")
    assert (found["points_are"], len(done["points"])) == ("days", 10)
    assert totals(done)["completed"] == 1
    assert get(owner, "/analytics")["points_are"] == "weeks"
    assert totals(charts(owner)["completion"])["completed"] == 2

    invoice(owner, "Euros", 10)
    invoice(owner, "More euros", 10)
    invoice(owner, "Shillings", 5000, currency="kes")
    invoice(owner, "No amount", None)
    money = get(owner, "/analytics")
    assert money["currencies"] == ["EUR", "KES"]
    chart = next(c for c in money["charts"] if c["code"] == "finance")
    assert totals(chart)["invoiced"] == 20 and "1 entry has no" in chart["note"]
    assert totals(charts(owner, currency="KES")["finance"])["invoiced"] == 5000

    for wrong in (
        {"since": str(today)},
        {"since": str(today), "until": str(today - timedelta(days=1))},
        {"since": str(today - timedelta(days=400)), "until": str(today)},
    ):
        assert owner.ws("GET", f"{CENTRE}/analytics", params=wrong).status_code == 422
    nothing = {"chart": "risks", "series": "invoiced"}
    assert owner.ws("GET", f"{CENTRE}/records", params=nothing).status_code == 422


def test_the_ceo_follows_a_decision_through_the_weeks(owner, team, engine, admin_db, reported):  # noqa: F811
    first, second = reported["recommendations"]
    view = get(owner)
    assert view["recommendations"]["weekly_waiting"] == 2
    assert [r["id"] for r in view["recommendations"]["weekly"]] == [first["id"], second["id"]]
    assert view["weekly"]["submitted"] == 16 and view["decided"] == []
    assert len(view["departments"]) >= 16
    row = next(d for d in view["departments"] if d["name"] == "Administration")
    assert row["weekly"]["status"] == "submitted" and row["daily"] is None

    def listed(**params):
        return owner.ws("GET", "/weekly-reports/recommendations", params=params).json()

    assert [r["id"] for r in listed(priority="high")["items"]] == [first["id"]]
    assert listed(q="urgent STEP")["total"] == 1
    assert listed(department_id=second["department_id"])["items"][0]["id"] == second["id"]
    assert listed(page_size=1, page=2)["items"][0]["id"] == second["id"]
    assert listed(recommendation_id=second["id"])["total"] == 1

    yes = chosen(owner, first, decision="approved", work="project", project_name="Faster")
    chosen(owner, second, decision="rejected", note="Too dear")
    assert (listed(show="waiting")["total"], listed(show="working")["total"]) == (0, 1)
    assert listed(show="ended")["items"][0]["id"] == second["id"]
    view = get(owner)
    assert view["recommendations"]["weekly_waiting"] == 0
    assert view["decided_states"] == {"working": 1, "rejected": 1}
    a_week_ago(admin_db, owner)
    ask(owner)
    engine()

    project = owner.ws("GET", f"/projects/{yes['project_id']}").json()
    body = {k: project[k] for k in ("name", "description", "department_id", "due_on")}
    path = f"/projects/{project['id']}"
    owner.ws("PUT", path, json={**body, "status": "completed"}).raise_for_status()
    found = totals(charts(owner, reports="week")["recommendations"])
    assert (found["decided"], found["done"]) == (2, 1)
    (done,) = get(owner, "/records", chart="recommendations", series="done")["items"]
    assert (done["id"], done["type"]) == (first["id"], "recommendation")
    assert next(d for d in get(owner)["decided"] if d["id"] == first["id"])["state"] == "done"
    # Opened again: it isn't carried out after all.
    owner.ws("PUT", path, json={**body, "status": "active"}).raise_for_status()
    assert totals(charts(owner)["recommendations"])["done"] == 0


def test_two_weeks_next_to_each_other(owner, team, engine, admin_db):  # noqa: F811
    ask(owner)
    engine()
    before = week(owner)
    a_week_ago(admin_db, owner)
    ada = owner.ws("GET", f"/agents/{team['ada']['id']}").json()
    finish(owner, ada, "Files", due_on=str(date.today()))
    body = {**ada, "display_name": "ADELE"}
    owner.ws("PUT", f"/agents/{ada['id']}", json=body).raise_for_status()
    ask(owner)
    engine()
    now = week(owner)
    mine, old = line(now, "Administration"), line(before, "Administration")
    found = get(owner, f"/archive/{mine['id']}/comparison")
    assert (found["now"]["id"], found["before"]["id"]) == (mine["id"], old["id"])
    done = next(f for f in found["figures"] if f["name"] == "Tasks completed")
    assert (done["now"], done["before"], done["better"]) == (1, 0, "higher")
    # A KPI stays the same one when its AI employee gets another name.
    names = [k["name"] for k in found["kpis"]]
    (kept,) = [k for k in found["kpis"] if k["name"] == "ADELE: Work delivered on time"]
    assert not [n for n in names if n.startswith("ADA:")]
    assert (kept["now"], kept["unit"], kept["state_now"]) == (100, "%", "on_target")
    assert (kept["before"], kept["state_before"]) == (None, "no_data")
    assert any(t["title"] == "In one line" for t in found["texts"])
    # The first one has nothing before it.
    alone = get(owner, f"/archive/{old['id']}/comparison")
    assert alone["before"] is None and alone["figures"][0]["before"] is None
    # Only reports of the same kind belong next to each other.
    other = line(now, "Finance & Accounting")["id"]
    path = f"{CENTRE}/archive/{mine['id']}/comparison"
    assert owner.ws("GET", path, params={"with_id": other}).status_code == 404
    executives = get(owner, "/archive", kind="briefing")["items"]
    assert [e["round_id"] for e in executives] == [now["id"], before["id"]]
    both = get(owner, f"/archive/{executives[0]['id']}/comparison", with_id=executives[1]["id"])
    company = {f["name"]: (f["now"], f["before"]) for f in both["figures"]}
    assert company["Tasks completed"] == (1, 0)


def test_the_archive_keeps_who_wrote_it(owner, team, engine):  # noqa: F811
    ada = owner.ws("GET", f"/agents/{team['ada']['id']}").json()
    finish(owner, ada, "Archive the letters")
    round_ = ask(owner)
    engine()
    report = line(week(owner), "Administration")
    body = {**ada, "display_name": "ADELE", "hashtag": "adele", "job_title": "Office lead"}
    owner.ws("PUT", f"/agents/{ada['id']}", json=body).raise_for_status()

    (kept,) = get(owner, "/archive", agent_id=ada["id"])["items"]
    assert (kept["agent_name"], kept["agent_version"]) == (report["agent_name"], ada["version"])
    assert (kept["period"], kept["round_id"]) == ("week", round_["id"])
    assert date.fromisoformat(kept["starts_on"]).isoweekday() == 1
    links = get(owner, f"/archive/{kept['id']}/connections")
    author = links["author"]
    assert (author["name"], author["name_now"]) == (ada["display_name"], "ADELE")
    assert author["current_version"] == author["version"] + 1
    assert author["profile"]["job_title"] == ada["job_title"]
    assert author["profile"]["system_instructions"] == ada["system_instructions"]
    assert author["model"] and [t["title"] for t in links["tasks"]] == ["Archive the letters"]

    # Words of the report, in any order, but not the names of its fields.
    assert get(owner, "/archive", q="letters ARCHIVE")["total"] >= 1
    assert get(owner, "/archive", q="severity")["total"] == 0
    assert get(owner, "/archive", q="100%_")["total"] == 0
    assert get(owner, "/archive", status="missing")["total"] == 0
    assert get(owner, "/archive", period="day")["total"] == 0
    assert get(owner, "/archive", kind="department", period="week")["total"] == 16
    later = str(date.today() + timedelta(days=30))
    assert get(owner, "/archive", since=later)["total"] == 0


def test_what_is_missing_is_named(owner, team, engine, admin_db):  # noqa: F811
    path = f"/agents/{team['finn']['id']}/status"
    owner.ws("PUT", path, json={"status": "inactive"}).raise_for_status()
    ask(owner)
    engine()
    view = get(owner)
    assert view["missing_total"] == 1
    (gone,) = view["missing"]
    assert gone["department_name"] == "Finance & Accounting" and gone["problem"]
    assert totals(charts(owner, reports="week")["compliance"])["missing"] == 1
    nothing = get(owner, f"/archive/{gone['id']}/connections")
    assert (nothing["tasks"], nothing["messages"]) == ([], [])


def test_everyone_sees_only_what_their_role_allows(owner, team, join, engine, admin_db):  # noqa: F811
    finish(owner, team["ada"], "Files")
    finish(owner, team["finn"], "Books")
    ask(owner)
    engine()
    view = week(owner)
    # Employees see the work, as on the other pages, but no reports.
    employee = join(owner, "employee")
    seen = get(employee)
    assert (seen["weekly"], seen["risks"], get(employee, "/archive")["total"]) == (None, [], 0)
    found = charts(employee, reports="week")
    for code in ("compliance", "risks", "kpis", "recommendations"):
        assert set(totals(found[code]).values()) == {0}, code
    place = team["finn"]["department_id"]
    manager = join(owner, "department_manager", place)
    seen = get(manager)
    assert [d["name"] for d in seen["departments"]] == ["Finance & Accounting"]
    assert seen["department_id"] == place and seen["recommendations"]["weekly"] == []
    assert totals(charts(manager)["completion"])["completed"] == 1
    other = {"department_id": team["ada"]["department_id"]}
    assert manager.ws("GET", f"{CENTRE}/analytics", params=other).status_code == 403
    records = {**other, "chart": "completion"}
    assert manager.ws("GET", f"{CENTRE}/records", params=records).status_code == 403
    assert {r["department_id"] for r in get(manager, "/archive")["items"]} == {place}
    foreign = line(view, "Administration")["id"]
    for part in ("connections", "comparison"):
        path = f"{CENTRE}/archive/{foreign}/{part}"
        assert manager.ws("GET", path).status_code == 404

    # Limited to a department, but without one: nothing at all, rather than everything.
    admin_db.execute(
        "update app.memberships set department_id = null where user_id = %s", (manager.id,)
    )
    assert get(manager)["departments"] == [] and get(manager, "/archive")["total"] == 0
    for chart in get(manager, "/analytics")["charts"]:
        assert set(totals(chart).values()) == {0}, chart["code"]
    assert get(manager, "/records", chart="completion")["total"] == 0

    # A role that reads reports and nothing else.
    owner.add("/roles", name="Reader", permissions=["reports.read", "executions.read"])
    reader = join(owner, "Reader")
    seen = get(reader)
    assert seen["approvals"] is None and seen["departments"][0]["completed"] is None
    hidden = get(reader, "/analytics")["hidden"]
    assert "Outstanding tasks" in hidden and "Money in the finance records" in hidden
    for chart in ("completion", "finance"):
        params = {"chart": chart}
        assert reader.ws("GET", f"{CENTRE}/records", params=params).status_code == 403
    links = get(reader, f"/archive/{foreign}/connections")
    assert links["author"]["profile"] is None and links["tasks"] == []
    assert links["not_shown"] >= 1


def test_another_companys_figures_stay_there(owner, team, sign_up, engine):  # noqa: F811
    finish(owner, team["ada"], "Files")
    invoice(owner, "One", 100)
    ask(owner)
    engine()
    outsider = sign_up()
    outsider.create_workspace("Other")
    assert get(outsider, "/archive")["total"] == 0
    for chart in get(outsider, "/analytics")["charts"]:
        assert set(totals(chart).values()) == {0}, chart["code"]
    params = {"department_id": team["ada"]["department_id"]}
    assert outsider.ws("GET", f"{CENTRE}/analytics", params=params).status_code == 404
    report = line(week(owner), "Administration")
    assert read(owner, report)["id"] == report["id"]
    assert outsider.ws("GET", f"{CENTRE}/archive/{report['id']}/connections").status_code == 404
