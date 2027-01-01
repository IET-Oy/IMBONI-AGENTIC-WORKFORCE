"""Every weekday, each department's manager reports to the CEO, and the Chief of Staff sums up.

The texts come from a script (tests/stand_in.py), not from a real AI service. These tests prove who
is asked and when, that a report can only say what the records show, and what people can do with it.
They say nothing about how well a real model writes.
"""

import re
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from imboni.modules.daily.facts import Fact, Facts
from imboni.modules.daily.writing import ReportBody, numbers, wrong_with
from imboni.modules.workforce.default_agents import AGENTS
from tests.stand_in import daily, daily_briefing, plan, reporting, result
from tests.test_default_workforce import authorise, register_of, team  # noqa: F401 - a fixture
from tests.test_engine import look, use

pytestmark = pytest.mark.xdist_group("engine")

SETTINGS = "/daily-reports/settings"
NOW = "/daily-reports/day"


def ask(account):
    response = account.ws("POST", NOW)
    assert response.status_code == 201, response.text
    return response.json()


def day(account):
    response = account.ws("GET", NOW)
    assert response.status_code == 200, response.text
    return response.json()


def line(view, department, kind="department"):
    (found,) = [
        r for r in view["reports"] if r["department_name"] == department and r["kind"] == kind
    ]
    return found


def read(account, report):
    response = account.ws("GET", f"/daily-reports/{report['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def finish(account, agent, title="Close the books", **more):
    task = account.add("/tasks", title=title, assignee_agent_id=agent["id"], **more)
    account.ws("PUT", f"/tasks/{task['id']}/status", json={"status": "done"}).raise_for_status()
    return task


def writing(**by_name):
    """The usual script, but with other words for some: a function of what was asked."""

    def script(asked):
        if asked.planning:
            return plan()
        name = re.match(r"You are (\w+)", asked.system)
        change = by_name.get(name[1]) if name else None
        done = [n for n, _ in asked.results]
        if change and "report_submit" in asked.tools and "report_submit" not in done:
            return use("report_submit", **daily(asked, **change(asked)))
        return reporting(asked) or result("Simulated.")

    return script


@pytest.fixture(autouse=True)
def script(stand_in):
    """The usual answers, without the pause that browser tests need to show work going on."""
    stand_in.script = writing()


# When --------------------------------------------------------------------------------------------


def due(admin_db, now, timezone="Europe/Helsinki", at="17:00", days=(1, 2, 3, 4, 5), since=None):
    since = since or now - timedelta(days=30)
    rows = admin_db.execute(
        "select day, opens_at from app.report_days_due(%s, %s, %s::smallint[], %s, %s) order by 1",
        (timezone, at, list(days), since, now),
    )
    return [(r["day"], r["opens_at"].astimezone(UTC)) for r in rows]


def test_monday_to_friday_and_never_at_the_weekend(admin_db):
    # Monday 7 June 2027 is an ordinary week in Helsinki (UTC+3).
    for n in range(7):
        now = datetime(2027, 6, 7 + n, 14, 0, tzinfo=UTC)
        today = [d for d, _ in due(admin_db, now) if d == now.date()]
        assert bool(today) == (n < 5), now
    before = datetime(2027, 6, 8, 13, 59, tzinfo=UTC)
    assert before.date() not in [d for d, _ in due(admin_db, before)]
    # Even if someone asked for it.
    sunday = datetime(2027, 6, 13, 20, 0, tzinfo=UTC)
    assert sunday.date() not in [d for d, _ in due(admin_db, sunday, days=(6, 7))]


def test_the_time_is_the_companys_own(admin_db):
    summer, winter = datetime(2027, 6, 8, 23, tzinfo=UTC), datetime(2027, 12, 7, 23, tzinfo=UTC)
    assert due(admin_db, summer)[-1][1] == datetime(2027, 6, 8, 14, tzinfo=UTC)
    assert due(admin_db, winter)[-1][1] == datetime(2027, 12, 7, 15, tzinfo=UTC)
    # Friday evening in Los Angeles is Saturday in Helsinki.
    late = datetime(2027, 6, 12, 1, tzinfo=UTC)
    assert due(admin_db, late, "America/Los_Angeles")[-1][0] == date(2027, 6, 11)
    # A day before the settings changed isn't asked for afterwards.
    assert due(admin_db, late, since=late) == []


def test_the_database_keeps_the_weekend_free(owner, admin_db):
    for on in ("2027-06-12", "2027-06-13"):
        with pytest.raises(psycopg.errors.CheckViolation):
            admin_db.execute(
                "insert into app.report_rounds (tenant_id, report_date, timezone, requested_for,"
                " opens_at, closes_at) values (%s, %s, 'UTC', %s, now(), now() + interval '1h')",
                (owner.workspace, on, owner.id),
            )
    settings = owner.ws("GET", SETTINGS).json()
    for days in ([6], [1, 7], []):
        body = {**settings, "days": days}
        assert owner.ws("PUT", SETTINGS, json=body).status_code == 422


def test_each_company_sets_its_own_time(owner, join):
    settings = owner.ws("GET", SETTINGS).json()
    assert (settings["report_time"], settings["days"]) == ("17:00:00", [1, 2, 3, 4, 5])
    assert settings["recipient_name"] == "Olive Owner"
    assert date.fromisoformat(settings["next_date"]).isoweekday() <= 5
    employee, manager = join(owner, "employee"), join(owner, "administrator")
    body = {**settings, "report_time": "08:30", "days": [5, 1, 1]}
    assert employee.ws("PUT", SETTINGS, json=body).status_code == 403
    # The managers would work with this person's rights.
    weak = {**body, "recipient_member_id": employee.member_id()}
    refused = owner.ws("PUT", SETTINGS, json=weak)
    assert refused.json()["error"]["code"] == "recipient_rights"
    body["recipient_member_id"] = manager.member_id()
    saved = owner.ws("PUT", SETTINGS, json=body)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["report_time"], saved.json()["days"]) == ("08:30:00", [1, 5])
    log = owner.ws("GET", "/audit-log", params={"q": "Daily reports"}).json()["items"]
    assert "daily_settings.updated" in {e["action"] for e in log}


def test_the_engine_opens_a_day_when_its_time_has_come(owner, team, engine, admin_db):  # noqa: F811
    """Yesterday's or an earlier working day's time has passed, so that day is due. Nobody wrote
    then, and nobody makes a report up afterwards."""
    admin_db.execute(
        "update app.daily_report_settings set counts_from = now() - interval '4 days'"
        " where tenant_id = %s",
        (owner.workspace,),
    )
    admin_db.execute(
        "update app.agents set created_at = now() - interval '9 days' where tenant_id = %s",
        (owner.workspace,),
    )
    engine()
    days = owner.ws("GET", "/daily-reports/days").json()["items"]
    assert days
    past = [d for d in days if d["closes_at"] < datetime.now(UTC).isoformat()]
    assert past
    for one in past:
        assert (one["expected"], one["missing"], one["submitted"]) == (16, 16, 0)
        assert one["closed_at"]
    path = f"{NOW}?on={past[0]['report_date']}"
    assert "stood still" in owner.ws("GET", path).json()["reports"][0]["problem"]
    count = len(days)
    engine()
    assert len(owner.ws("GET", "/daily-reports/days").json()["items"]) == count


# The whole day -----------------------------------------------------------------------------------


def test_all_sixteen_managers_report_and_the_ceo_reviews(owner, team, stand_in, engine):  # noqa: F811
    managers = {a.code for a in AGENTS if a.reports_to == "chief"}
    assert len(managers) == 16
    done = {code: finish(owner, team[code], f"Work of {code}") for code in managers}
    late = owner.add(
        "/tasks",
        title="Send the reminder",
        assignee_agent_id=team["finn"]["id"],
        due_on=str(date.today() - timedelta(days=3)),
    )
    view = ask(owner)
    assert date.fromisoformat(view["report_date"]).isoweekday() <= 5
    again = owner.ws("POST", NOW)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_asked")
    engine()

    view = day(owner)
    departments = [r for r in view["reports"] if r["kind"] == "department"]
    assert {r["agent_id"] for r in departments} == {team[c]["id"] for c in managers}
    assert {r["status"] for r in departments} == {"submitted"}, departments
    assert (view["expected"], view["submitted"], view["missing"]) == (16, 16, 0)
    assert view["closed_at"] and view["briefing_status"] == "submitted"
    assert view["briefing_by"] == "CHIEF" and view["briefing_simulated"] is True
    cited = view["briefing"]["decisions"] + view["briefing"]["risks"]
    assert cited and all(r in view["briefing_refs"] for one in cited for r in one["refs"])

    report = read(owner, line(view, "Finance & Accounting"))
    assert (report["agent_name"], report["simulated"]) == ("FINN", True)
    facts = {f["ref"]: f for f in report["facts"]["items"]}
    (achieved,) = report["body"]["achievements"]
    assert facts[achieved["refs"][0]]["id"] == done["finn"]["id"]
    assert (report["facts"]["counts"]["outstanding"], report["facts"]["overdue"]) == (1, 1)
    assert facts[report["body"]["problems"][0]["refs"][0]]["id"] == late["id"]
    # Only its own department.
    assert "Work of hera" not in str(report["facts"])
    # KPIs without a result are called missing, never filled in.
    labels = {f["status"] for f in report["facts"]["items"] if f["group"] == "kpis"}
    assert "missing" in labels

    kinds = [n for n in owner.ws("GET", "/notifications").json()["items"]]
    assert [n["kind"] for n in kinds] == ["daily_reports", "task_overdue"]
    assert "16 of 16" in kinds[0]["title"]
    # Reporting isn't the company's work: no task list or figure counts it.
    listed = {"page_size": 100, "view": "all"}
    tasks = owner.ws("GET", "/tasks", params=listed).json()["items"]
    assert len(tasks) == 17 and not [t for t in tasks if "report" in t["title"].lower()]

    seen = owner.ws("POST", f"/daily-reports/{report['id']}/read").json()
    assert seen["reviewed_by_name"] == "Olive Owner"
    trend = owner.ws("GET", "/daily-reports/trend").json()
    assert [(t["submitted"], t["completed"], t["overdue"]) for t in trend] == [(16, 16, 1)]
    history = owner.ws("GET", f"/daily-reports/of-department/{report['department_id']}").json()
    assert [h["id"] for h in history["items"]] == [report["id"]]


def test_a_submitted_report_never_changes(owner, team, engine, admin_db):  # noqa: F811
    ask(owner)
    engine()
    report = line(day(owner), "Operations")
    for change in ("body = '{}'", "problem = 'x'", "status = 'missing', body = null"):
        with pytest.raises(psycopg.errors.RestrictViolation):
            admin_db.execute(
                f"update app.daily_reports set {change} where id = %s", (report["id"],)
            )


# Evidence ----------------------------------------------------------------------------------------


def facts_of_a_day():
    facts = Facts(
        since=datetime(2027, 6, 7, tzinfo=UTC),
        until=datetime(2027, 6, 8, tzinfo=UTC),
        timezone="UTC",
    )
    facts.items = [
        Fact(
            ref="C1", group="completed", type="task", id="1", label="Pay 1,200.50 euros", done=True
        ),
        Fact(ref="O1", group="outstanding", type="task", id="2", label="Order 7 chairs"),
        Fact(
            ref="E1", group="work", type="run", id="3", label="Won 9 clients", status="unverified"
        ),
        Fact(ref="K1", group="kpis", type="agent", id="4", label="Sales", status="outdated"),
    ]
    facts.counts = {"completed": 1, "outstanding": 1}
    return facts


def written(**more):
    empty = (
        "activities achievements opportunities performance problems risks missing_information"
        " security decisions priorities recommendations"
    ).split()
    return ReportBody(
        **{"headline": "Quiet day", "summary": "Little.", **dict.fromkeys(empty, []), **more}
    )


def said(words, *refs, label="verified"):
    return {"text": words, "label": label, "refs": list(refs)}


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"achievements": [said("Won a prize")]}, "nothing that is finished"),
        ({"achievements": [said("Ordered chairs", "O1")]}, "nothing that is finished"),
        ({"activities": [said("Paid", "C9")]}, "doesn't exist"),
        ({"activities": [said("Paid 1300 euros", "C1")]}, "1300"),
        ({"opportunities": [said("There is a new market")]}, "cites nothing"),
        ({"performance": [said("Sales are good", "K1")]}, "K1 is outdated"),
        ({"opportunities": [said("We won clients", "E1")]}, "E1 is unverified"),
        ({"summary": "We earned 5000 euros."}, "5000"),
        ({"security": [said("All safe", "C1")]}, "no security facts"),
        ({"recommendations": [{"text": "Buy", "why": "x", "refs": ["Z1"]}]}, "doesn't exist"),
    ],
)
def test_what_the_facts_do_not_show_is_refused(more, why):
    problems = wrong_with(written(**more), facts_of_a_day(), {})
    assert problems and why in " ".join(problems)


def test_what_the_facts_show_is_accepted():
    body = written(
        activities=[said("Paid 1200.5 euros", "C1")],
        priorities=[said("Order 7 chairs", "O1")],
        performance=[said("Sales figures are old", "K1", label="outdated")],
        opportunities=[said("About 40 more clients", label="estimated")],
        risks=[{**said("The price is 80 euros", "p-1"), "severity": "low"}],
        summary="1 task was finished.",
    )
    assert wrong_with(body, facts_of_a_day(), {"p-1": "It costs 80 euros."}) == []
    assert numbers("1,200.50 and 1.200 and 07") == {"1200.5", "1.2", "7"}


def test_an_invented_achievement_never_reaches_the_ceo(owner, team, stand_in, engine):  # noqa: F811
    """The model claims work that isn't there. The tool refuses it until it stops."""
    tries = []

    def boast(asked):
        tries.append(asked)
        if len([1 for n, _ in asked.results if n == "report_submit"]):
            return {}
        return {"achievements": [said("Closed 12 deals worth 900000 euros", "C1")]}

    usual = writing(ATLAS=boast)

    def script(asked):
        if "report_submit" in asked.tools and re.match(r"You are ATLAS", asked.system):
            refused = [text for name, text in asked.results if name == "report_submit"]
            if refused and "Submitted" not in refused[-1]:
                return use("report_submit", **daily(asked))
        return usual(asked)

    stand_in.script = script
    ask(owner)
    engine()
    report = read(owner, line(day(owner), "Sales & Business Development"))
    assert report["status"] == "submitted" and tries
    assert "900000" not in str(report["body"])
    calls = look(owner, {"id": report["execution_id"]})["tool_calls"]
    assert [c["status"] for c in calls if c["tool"] == "report.submit"] == ["failed", "succeeded"]


def test_reporting_never_acts(owner, team, stand_in, engine):  # noqa: F811
    ask(owner)
    engine()
    offered = {t for r in stand_in.requests if "report_submit" in r.tools for t in r.tools}
    assert "report_brief" not in offered
    assert not offered & {"messages_post", "actions_propose", "tasks_create", "work_delegate"}
    assert not offered & {"records_save", "documents_request"}
    briefers = [r for r in stand_in.requests if "report_brief" in r.tools]
    # The Chief of Staff can't write a department's report.
    assert briefers and all("report_submit" not in r.tools for r in briefers)
    assert all("CHIEF" in r.system for r in briefers)


# NEXUS and CYRA ----------------------------------------------------------------------------------


def test_nexus_includes_what_cyra_reported(owner, team, stand_in, engine):  # noqa: F811
    authorise(owner)
    register = register_of(owner, "security")
    owner.add(
        f"/registers/{register['id']}/records",
        title="Old mail server",
        values={"harm": "High", "status": "Confirmed", "system": "Mail"},
    )
    owner.add(
        "/approvals", title="Restart the mail server", department_id=register["department_id"]
    )
    ask(owner)
    engine()
    view = day(owner)
    internal = read(owner, line(view, "IT & Technology", "internal"))
    assert (internal["agent_name"], internal["status"]) == ("CYRA", "submitted")
    report = read(owner, line(view, "IT & Technology"))
    assert report["agent_name"] == "NEXUS"
    counts = report["facts"]["counts"]
    assert (counts["systems"], counts["findings"], counts["internal"]) == (1, 1, 1)
    assert counts["approvals"] == 1
    refs = {r for one in report["body"]["security"] for r in one["refs"]}
    assert {"Y1", "S1", "F1"} <= refs
    # An internal report has no recommendations for the CEO, and isn't counted as a department's.
    assert internal["recommendations"] == [] and view["expected"] == 16


def test_nexus_must_not_leave_security_out(owner, team, stand_in, engine):  # noqa: F811
    stand_in.script = writing(NEXUS=lambda asked: {"security": []})
    ask(owner)
    engine()
    report = line(day(owner), "IT & Technology")
    assert report["status"] == "missing"


def test_nexus_says_when_cyra_did_not_report(owner, team, stand_in, engine):  # noqa: F811
    broken = {"achievements": [said("Everything is safe", "C99")]}
    stand_in.script = writing(CYRA=lambda asked: broken)
    ask(owner)
    engine()
    view = day(owner)
    assert line(view, "IT & Technology", "internal")["status"] == "missing"
    report = read(owner, line(view, "IT & Technology"))
    assert report["status"] == "submitted"
    assert "no internal report of CYRA" in " ".join(report["facts"]["gaps"])


# Missing and late --------------------------------------------------------------------------------


def test_a_missing_report_shows_and_nobody_writes_it_instead(owner, team, stand_in, engine):  # noqa: F811
    owner.ws("PUT", f"/agents/{team['hera']['id']}/status", json={"status": "inactive"})
    bad = {"achievements": [said("Won it all", "C99")]}
    stand_in.script = writing(MAYA=lambda asked: bad)
    ask(owner)
    engine()
    view = day(owner)
    assert (view["submitted"], view["missing"], view["late"]) == (14, 2, 0)
    hera, maya = line(view, "Human Resources"), line(view, "Marketing & Communications")
    assert (hera["status"], hera["problem"]) == ("missing", "HERA isn't active.")
    assert maya["status"] == "missing" and maya["problem"]
    assert read(owner, maya)["body"] is None
    told = owner.ws("GET", "/notifications").json()["items"][0]["title"]
    assert "14 of 16" in told and "Human Resources" in told and "Marketing" in told
    briefed = next(r for r in stand_in.requests if "report_brief" in r.tools)
    assert "The report of Human Resources is missing" in briefed.prompt
    log = owner.ws("GET", "/audit-log", params={"q": "Human Resources"}).json()["items"]
    assert "daily_report.missing" in {e["action"] for e in log}

    # Asked again, it can still come. It is marked as late once the time is over.
    stand_in.script = writing()
    refused = owner.ws("POST", f"/daily-reports/{hera['id']}/again")
    assert refused.status_code == 422  # HERA still isn't active
    again = owner.ws("POST", f"/daily-reports/{maya['id']}/again")
    assert again.status_code == 200, again.text
    engine()
    assert line(day(owner), "Marketing & Communications")["status"] == "submitted"


def test_a_report_after_the_deadline_is_late(owner, team, engine, admin_db):  # noqa: F811
    ask(owner)
    admin_db.execute(
        "update app.report_rounds set opens_at = now() - interval '2 hours',"
        " closes_at = now() - interval '1 hour' where tenant_id = %s",
        (owner.workspace,),
    )
    engine()
    view = day(owner)
    assert view["missing"] == 16 and view["briefing_status"] == "missing"
    finn = line(view, "Finance & Accounting")
    owner.ws("POST", f"/daily-reports/{finn['id']}/again").raise_for_status()
    engine()
    view = day(owner)
    assert (view["submitted"], view["late"], view["missing"]) == (1, 1, 15)


def test_without_ai_every_report_is_missing_with_the_reason(owner, team, engine):  # noqa: F811
    ask(owner)
    policy = owner.ws("GET", "/ai/policy").json()
    owner.ws("PUT", "/ai/policy", json={**policy, "paused": True}).raise_for_status()
    engine()
    view = day(owner)
    problems = {r["problem"] for r in view["reports"]}
    assert view["missing"] == 16 and all("paused" in p for p in problems), problems


def test_a_department_without_a_manager_is_missing(owner, team, engine):  # noqa: F811
    owner.add("/departments", name="Archive")
    ask(owner)
    engine()
    row = line(day(owner), "Archive")
    assert (row["status"], row["agent_id"]) == ("missing", None)
    assert "No AI employee leads" in row["problem"]


# The Chief of Staff ------------------------------------------------------------------------------


def test_the_chief_notices_what_does_not_fit(owner, team, stand_in, engine):  # noqa: F811
    owner.add(
        "/tasks",
        title="Send the reminder",
        assignee_agent_id=team["finn"]["id"],
        due_on=str(date.today() - timedelta(days=5)),
    )
    task = finish(owner, team["orion"], "Repair the belt")
    stand_in.script = writing(FINN=lambda asked: {"problems": []})
    ask(owner)
    engine()
    finance = line(day(owner), "Finance & Accounting")
    assert any("overdue" in said for said in finance["inconsistencies"]), finance
    briefed = next(r for r in stand_in.requests if "report_brief" in r.tools)
    assert "Finance & Accounting: 1 task is overdue" in briefed.prompt
    owner.ws("PUT", f"/tasks/{task['id']}/status", json={"status": "open"}).raise_for_status()
    operations = line(day(owner), "Operations")
    assert any("open again now: Repair the belt" in s for s in operations["inconsistencies"])


def test_a_briefing_can_only_cite_real_reports(owner, team, stand_in, engine):  # noqa: F811
    usual = writing()

    def script(asked):
        if "report_brief" in asked.tools and not asked.planning:
            made_up = [{"text": "Legal agrees", "refs": ["T99"]}]
            return use("report_brief", **daily_briefing(asked, decisions=made_up))
        return usual(asked)

    stand_in.script = script
    ask(owner)
    engine()
    view = day(owner)
    assert view["submitted"] == 16
    assert (view["briefing_status"], view["briefing"]) == ("missing", None)
    assert view["briefing_problem"]


# The CEO -----------------------------------------------------------------------------------------


def test_questions_go_to_the_one_who_reported(owner, team, stand_in, engine):  # noqa: F811
    ask(owner)
    engine()
    report = read(owner, line(day(owner), "Finance & Accounting"))
    before = report["body"]
    stand_in.requests.clear()
    stand_in.script = lambda asked: plan() if asked.planning else result("Because of the audit.")
    # Not by starting it anew: that would be another report.
    path = f"/tasks/{report['task_id']}"
    assert owner.ws("POST", f"{path}/executions", json={}).json()["error"]["code"] == "daily_report"
    asked = owner.ws("POST", f"{path}/ask", json={"message": "Why is this late?"})
    assert asked.status_code == 201, asked.text
    engine()
    told = stand_in.requests[-1]
    assert "The report you submitted for" in told.prompt and "Simulated report" in told.prompt
    assert "FINN" in told.system and "report_submit" not in told.tools
    comments = owner.ws("GET", path).json()["comments"]
    assert "Because of the audit." in str(comments)
    assert read(owner, report)["body"] == before


def test_recommendations_are_decided_and_can_become_work(owner, team, join, engine):  # noqa: F811
    ask(owner)
    engine()
    view = day(owner)
    finance = read(owner, line(view, "Finance & Accounting"))
    (first,) = finance["recommendations"]
    path = f"/daily-reports/recommendations/{first['id']}/decision"
    administrator = join(owner, "administrator")
    yes = {"decision": "approved", "make_task": True, "note": "Start in June"}
    # Others may read it, but only the person it was written for or an owner decides.
    assert read(administrator, finance)["can_decide"] is False
    assert administrator.ws("POST", path, json=yes).status_code == 403
    decided = owner.ws("POST", path, json=yes)
    assert decided.status_code == 200, decided.text
    (after,) = decided.json()["recommendations"]
    assert (after["status"], after["decided_by_name"]) == ("approved", "Olive Owner")
    task = owner.ws("GET", f"/tasks/{after['task_id']}").json()
    assert (task["title"], task["status"]) == ("Simulated recommendation", "open")
    assert task["assignee_agent_id"] == team["finn"]["id"]
    # A yes is not a permission: nothing ran.
    assert owner.ws("GET", "/executions", params={"task_id": task["id"]}).json()["total"] == 0
    assert owner.ws("POST", path, json=yes).json()["error"]["code"] == "already_decided"
    sales = read(owner, line(view, "Sales & Business Development"))
    no = f"/daily-reports/recommendations/{sales['recommendations'][0]['id']}/decision"
    assert owner.ws("POST", no, json={"decision": "rejected", "make_task": True}).status_code == 422
    rejected = owner.ws("POST", no, json={"decision": "rejected", "note": "Too dear"}).json()
    assert rejected["recommendations"][0]["status"] == "rejected"


def test_who_sees_the_reports(owner, team, join, engine):  # noqa: F811
    assert date.fromisoformat(owner.ws("GET", SETTINGS).json()["ask_for"]).isoweekday() <= 5
    assert join(owner, "administrator").ws("GET", SETTINGS).json()["ask_for"] is None
    ask(owner)
    assert owner.ws("GET", SETTINGS).json()["ask_for"] is None
    engine()
    view = day(owner)
    finance, sales = line(view, "Finance & Accounting"), line(view, "Sales & Business Development")
    employee = join(owner, "employee")
    assert day(employee) is None
    assert employee.ws("GET", f"/daily-reports/{finance['id']}").status_code == 404
    assert employee.ws("POST", NOW).status_code == 403
    manager = join(owner, "department_manager", finance["department_id"])
    assert [r["id"] for r in day(manager)["reports"]] == [finance["id"]]
    assert day(manager)["briefing"] is None
    assert manager.ws("GET", f"/daily-reports/{sales['id']}").status_code == 404
    other = f"/daily-reports/of-department/{sales['department_id']}"
    assert manager.ws("GET", other).json()["total"] == 0
