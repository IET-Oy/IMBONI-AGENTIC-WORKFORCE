"""Every week all departments report, the Chief of Staff makes one executive report of it, and what
the CEO decides is followed into the next week.

The texts come from a script (tests/stand_in.py), not from a real AI service. These tests prove the
times, the sections, the evidence, the gaps, the decisions and the follow-up. They say nothing
about how well a real model writes.
"""

import re
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from imboni.modules.daily.executive import Executive, Proposal, priority, ranked, score
from imboni.modules.daily.executive import wrong_with_executive as wrong_with
from imboni.modules.daily.facts import Fact, Facts
from imboni.modules.daily.weeks import SECTIONS
from imboni.modules.daily.writing import WeeklyBody
from imboni.modules.daily.writing import wrong_with as wrong_with_department
from imboni.modules.workforce.default_agents import AGENTS
from tests.stand_in import executive, plan, reporting, result, weekly
from tests.test_daily_reports import finish, line, read, said
from tests.test_default_workforce import authorise, register_of, team  # noqa: F401 - a fixture
from tests.test_engine import use

pytestmark = pytest.mark.xdist_group("engine")

SETTINGS = "/weekly-reports/settings"
WEEKS = "/weekly-reports/weeks"


def ask(account):
    response = account.ws("POST", WEEKS)
    assert response.status_code == 201, response.text
    return response.json()


def week(account, round_id=None):
    response = account.ws("GET", f"{WEEKS}/{round_id}" if round_id else "/weekly-reports/newest")
    assert response.status_code == 200, response.text
    return response.json()


def decide(account, one, **body):
    path = f"/weekly-reports/recommendations/{one['id']}/decision"
    return account.ws("POST", path, json=body)


def chosen(account, one, **body):
    response = decide(account, one, **body)
    assert response.status_code == 200, response.text
    return response.json()


def writing(**by_name):
    """The usual script, with other words for some: a function of what was asked."""

    def script(asked):
        if asked.planning:
            return plan()
        name = re.match(r"You are (\w+)", asked.system)
        change = by_name.get(name[1]) if name else None
        for tool, write in (("report_week", weekly), ("report_executive", executive)):
            if change and tool in asked.tools and tool not in [n for n, _ in asked.results]:
                return use(tool, **write(asked, **change(asked)))
        return reporting(asked) or result("Simulated.")

    return script


@pytest.fixture(autouse=True)
def script(stand_in):
    stand_in.script = writing()


def a_week_ago(admin_db, account):
    """Every week of this company happened seven days earlier."""
    # By way of a far-off time, because no two weeks may have the same date, not even for a moment.
    for days in (-7007, 7000):
        admin_db.execute(
            "update app.report_rounds set report_date = report_date + %(days)s, early = false,"
            " opens_at = opens_at + %(days)s * interval '1 day',"
            " cutoff_at = cutoff_at + %(days)s * interval '1 day',"
            " closes_at = closes_at + %(days)s * interval '1 day',"
            " deliver_at = deliver_at + %(days)s * interval '1 day'"
            " where tenant_id = %(tenant)s and period = 'week'",
            {"days": days, "tenant": account.workspace},
        )
    admin_db.execute(
        "update app.report_recommendations set decided_at = decided_at - interval '6 days'"
        " where tenant_id = %s and decided_at is not null",
        (account.workspace,),
    )


# When --------------------------------------------------------------------------------------------


def due(admin_db, now, timezone="Europe/Helsinki", weekday=7, since=None):
    rows = admin_db.execute(
        "select sunday, opens_at, app.report_week_cutoff(sunday, %s, opens_at) as cutoff"
        " from app.report_week_due(%s, %s::smallint, '06:00', %s, %s)",
        (timezone, timezone, weekday, since or now - timedelta(days=30), now),
    )
    return [(r["sunday"], r["opens_at"].astimezone(UTC), r["cutoff"]) for r in rows]


def test_sunday_at_six_where_the_company_is(admin_db):
    # Sunday 13 June 2027. Helsinki is three hours ahead in summer.
    at = datetime(2027, 6, 13, 3, 0, tzinfo=UTC)
    assert due(admin_db, at)[0][:2] == (date(2027, 6, 13), at)
    assert due(admin_db, at - timedelta(minutes=1)) == []
    # After a stop it is still made on the following days, for the same Sunday.
    assert due(admin_db, at + timedelta(days=3))[0][:2] == (date(2027, 6, 13), at)
    # The clocks change in the night to 31 October. Six o'clock stays six o'clock.
    change = datetime(2027, 10, 31, 4, 0, tzinfo=UTC)
    assert due(admin_db, change)[0][:2] == (date(2027, 10, 31), change)
    # Nobody is asked afterwards for a week before the settings changed.
    assert due(admin_db, at, since=at + timedelta(minutes=1)) == []


def test_on_monday_the_whole_sunday_is_known(admin_db):
    monday = datetime(2027, 6, 14, 3, 0, tzinfo=UTC)
    ((sunday, opens, cutoff),) = due(admin_db, monday, weekday=1)
    assert (sunday, opens) == (date(2027, 6, 13), monday)
    assert cutoff == datetime(2027, 6, 13, 20, 59, 59, 999999, tzinfo=UTC)


def test_a_week_always_carries_its_sunday(owner, admin_db):
    with pytest.raises(psycopg.errors.CheckViolation):
        admin_db.execute(
            "insert into app.report_rounds (tenant_id, period, report_date, timezone,"
            " requested_for, opens_at, cutoff_at, closes_at, deliver_at) values (%s, 'week',"
            " '2027-06-12', 'UTC', %s, now(), now(), now() + interval '1h', now() + interval '2h')",
            (owner.workspace, owner.id),
        )


def test_each_company_sets_its_own_times(owner, join):
    found = owner.ws("GET", SETTINGS).json()
    times = ("report_time", "consolidate_time", "deliver_time")
    assert [found[t] for t in times] == ["06:00:00", "07:00:00", "08:00:00"]
    assert (found["enabled"], found["weekday"]) == (True, 7)
    assert date.fromisoformat(found["next_date"]).isoweekday() == 7
    body = {**found, "weekday": 1, "report_time": "07:30", "consolidate_time": "09:00"}
    assert owner.ws("PUT", SETTINGS, json=body).status_code == 422  # delivered before it is made
    body["deliver_time"] = "10:00"
    assert join(owner, "employee").ws("PUT", SETTINGS, json=body).status_code == 403
    saved = owner.ws("PUT", SETTINGS, json=body)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["weekday"], saved.json()["deliver_time"]) == (1, "10:00:00")
    assert owner.ws("PUT", SETTINGS, json={**body, "weekday": 6}).status_code == 422


def scheduled(admin_db, account, *minutes):
    """A week of the schedule: opened, consolidated and delivered this many minutes from now."""
    admin_db.execute(
        "insert into app.report_rounds (tenant_id, period, report_date, timezone, requested_for,"
        " opens_at, cutoff_at, closes_at, deliver_at) select %s, 'week', d, 'UTC', %s, x.at, x.at,"
        " now() + make_interval(mins => %s), now() + make_interval(mins => %s)"
        " from (select now() + make_interval(mins => %s) as at) x,"
        " lateral (select current_date + 7 - extract(isodow from current_date)::int as d) y",
        (account.workspace, account.id, minutes[1], minutes[2], minutes[0]),
    )


def at(admin_db, account, **minutes):
    for name, n in minutes.items():
        admin_db.execute(
            f"update app.report_rounds set {name} = now() + make_interval(mins => %s),"
            " check_at = now() where tenant_id = %s",
            (n, account.workspace),
        )


def test_the_schedule_is_kept_step_by_step(owner, team, engine, admin_db):  # noqa: F811
    scheduled(admin_db, owner, -1, 60, 120)
    engine()
    view = week(owner)
    # All have reported, but the Chief of Staff starts at seven.
    assert (view["submitted"], view["executive"]["status"]) == (16, "waiting")
    at(admin_db, owner, opens_at=-61, closes_at=-1)
    engine()
    view = week(owner)
    assert view["executive"]["status"] == "submitted"
    # It is ready, and goes out at eight.
    assert (view["delivered_at"], view["closed_at"]) == (None, None)
    assert owner.ws("GET", "/notifications").json()["items"] == []
    at(admin_db, owner, opens_at=-121, closes_at=-61, deliver_at=0)
    engine()
    view = week(owner)
    assert view["delivered_at"] and view["closed_at"] and view["executive"]["late"] is False
    (told,) = owner.ws("GET", "/notifications").json()["items"]
    assert told["kind"] == "weekly_report" and "16 of 16 departments" in told["title"]


def test_the_engine_opens_the_week_and_makes_up_for_a_stop(owner, team, engine, admin_db):  # noqa: F811
    """Last Sunday's time has passed. The week is still made, with the same cut-off."""
    for change in (
        "update app.weekly_report_settings set counts_from = now() - interval '7 days'",
        "update app.agents set created_at = now() - interval '9 days'",
    ):
        admin_db.execute(f"{change} where tenant_id = %s", (owner.workspace,))
    engine()
    view = week(owner)
    assert (view["early"], view["submitted"]) == (False, 16)
    assert view["cutoff_at"] == view["opens_at"] < datetime.now(UTC).isoformat()
    assert view["closes_at"] > view["opens_at"]
    engine()
    assert owner.ws("GET", WEEKS).json()["total"] == 1


# The whole week ----------------------------------------------------------------------------------


def test_sixteen_departments_become_one_executive_report(owner, team, stand_in, engine):  # noqa: F811
    managers = {a.code for a in AGENTS if a.reports_to == "chief"}
    done = {code: finish(owner, team[code], f"Work of {code}") for code in managers}
    owner.ws("POST", "/objectives", json={"title": "Open in Kigali"}).raise_for_status()
    department = team["finn"]["department_id"]
    owner.add("/approvals", title="Pay the landlord", department_id=department)
    asked = ask(owner)
    assert date.fromisoformat(asked["report_date"]).isoweekday() == 7
    assert date.fromisoformat(asked["starts_on"]).isoweekday() == 1
    again = owner.ws("POST", WEEKS)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_asked")
    engine()

    view = week(owner)
    assert (view["expected"], view["submitted"], view["missing"]) == (16, 16, 0), view["reports"]
    assert view["closed_at"] and view["delivered_at"]
    report = view["executive"]
    assert (report["status"], report["agent_name"]) == ("submitted", "CHIEF")
    assert report["simulated"] is True
    # The fixed sections, in their order.
    assert [d["title"] for d in report["departments"]] == list(SECTIONS.values())
    assert {d["state"] for d in report["departments"]} == {"covered"}
    # Every line leads to a record.
    facts = {f["ref"]: f for f in report["facts"]}
    finance = report["departments"][0]
    cited = {facts[r]["id"] for p in finance["points"] for r in p["refs"]}
    assert done["finn"]["id"] in cited
    company = {f["label"]: f["detail"] for f in report["facts"] if f["group"] == "company"}
    assert company["Tasks completed: 16"] == "0 in the week before"
    assert [f["label"] for f in report["facts"] if f["group"] == "approvals"] == [
        "Pay the landlord"
    ]
    # The department's own page.
    own = read(owner, line(view, "Finance & Accounting"))
    assert (own["period"], own["status"], own["agent_name"]) == ("week", "submitted", "FINN")
    assert own["recommendations"] == []  # they went to the Chief of Staff
    history = f"/daily-reports/of-department/{own['department_id']}"
    assert owner.ws("GET", history).json()["total"] == 0
    assert owner.ws("GET", history, params={"period": "week"}).json()["total"] == 1
    # The Chief of Staff saw everything that the report has to cover, and no tool to do anything.
    (told,) = [r for r in stand_in.requests if "report_executive" in r.tools and not r.results][-1:]
    assert "Open in Kigali" in told.prompt and "The company in figures" in told.prompt
    assert not set(told.tools) & {"report_week", "messages_post", "tasks_create", "actions_propose"}
    # It isn't one of the daily reports.
    assert owner.ws("GET", "/daily-reports/day").json() is None
    assert owner.ws("GET", "/daily-reports/trend").json() == []


def test_an_early_week_says_where_it_stops_and_the_usual_one_follows(owner, team, engine, admin_db):  # noqa: F811
    view = ask(owner)
    end = datetime.combine(date.fromisoformat(view["report_date"]), datetime.max.time(), UTC)
    engine()
    view = week(owner)
    if datetime.now(UTC) < end - timedelta(hours=4):
        assert view["incomplete_week"] is True
        own = read(owner, line(view, "Operations"))
        assert any("belongs to the next weekly report" in gap for gap in own["facts"]["gaps"])
    if view["early"]:
        scheduled(admin_db, owner, -1, 60, 120)
        assert owner.ws("GET", WEEKS).json()["total"] == 2


def test_nothing_is_lost_between_two_weeks(owner, team, engine, admin_db):  # noqa: F811
    """Work of Sunday afternoon, after the cut-off, is in the next week's report."""
    ask(owner)
    engine()
    a_week_ago(admin_db, owner)
    task = finish(owner, team["orion"], "Repair the belt on Sunday")
    admin_db.execute(
        "update app.tasks set completed_at = (select cutoff_at + interval '1 minute'"
        " from app.report_rounds where tenant_id = %(t)s) where id = %(id)s",
        {"t": owner.workspace, "id": task["id"]},
    )
    first = week(owner)["id"]
    # The last one stopped on its Sunday, as the one of the schedule does.
    admin_db.execute(
        "update app.report_rounds set cutoff_at = (report_date + time '06:00') at time zone"
        " timezone where id = %s",
        (first,),
    )
    admin_db.execute(
        "update app.tasks set completed_at = (select cutoff_at + interval '1 minute'"
        " from app.report_rounds where id = %s) where id = %s",
        (first, task["id"]),
    )
    ask(owner)
    engine()
    own = read(owner, line(week(owner), "Operations"))
    assert task["id"] in {f["id"] for f in own["facts"]["items"] if f["group"] == "completed"}


def test_nexus_brings_in_what_cyra_did(owner, team, engine):  # noqa: F811
    authorise(owner)
    register = register_of(owner, "security")
    owner.add(
        f"/registers/{register['id']}/records",
        title="Old mail server",
        values={"harm": "High", "status": "Confirmed", "system": "Mail"},
    )
    ask(owner)
    engine()
    view = week(owner)
    internal = read(owner, line(view, "IT & Technology", "internal"))
    assert (internal["agent_name"], internal["status"]) == ("CYRA", "submitted")
    own = read(owner, line(view, "IT & Technology"))
    assert {"Y1", "S1", "F1"} <= {r for one in own["body"]["security"] for r in one["refs"]}


# Missing reports ---------------------------------------------------------------------------------


def test_missing_reports_stay_gaps_with_what_they_mean(owner, team, stand_in, engine):  # noqa: F811
    owner.ws("PUT", f"/agents/{team['hera']['id']}/status", json={"status": "inactive"})
    bad = {"achievements": [said("Won it all", "C99")]}
    stand_in.script = writing(MAYA=lambda asked: bad)
    ask(owner)
    engine()
    view = week(owner)
    assert (view["submitted"], view["missing"]) == (14, 2)
    sections = {d["title"]: d for d in view["executive"]["departments"]}
    people = sections["HR and personnel"]
    assert (people["state"], people["problem"]) == ("not_covered", "HERA isn't active.")
    assert people["implication"] and people["summary"] == "" and people["points"] == []
    assert sections["Marketing and communications"]["state"] == "not_covered"
    assert "incomplete" in str(view["executive"]["issues"])
    told = owner.ws("GET", "/notifications").json()["items"][0]["title"]
    assert "14 of 16 departments" in told

    # One that still comes is shown as later. The executive report itself never changes.
    stand_in.script = writing()
    late = line(view, "Marketing & Communications")
    owner.ws("POST", f"/daily-reports/{late['id']}/again").raise_for_status()
    engine()
    sections = {d["title"]: d for d in week(owner)["executive"]["departments"]}
    later = sections["Marketing and communications"]
    assert (later["state"], later["came_later"], later["summary"]) == ("not_covered", True, "")


def test_a_department_that_is_closed_or_new(owner, team, engine):  # noqa: F811
    path = f"/departments/{team['grant']['department_id']}"
    closed = {**owner.ws("GET", path).json(), "status": "inactive"}
    owner.ws("PUT", path, json=closed).raise_for_status()
    owner.add("/departments", name="Archive")
    ask(owner)
    engine()
    sections = {d["title"]: d["state"] for d in week(owner)["executive"]["departments"]}
    assert sections["Grants and funding"] == "none"
    assert list(sections)[-1] == "Archive" and sections["Archive"] == "not_covered"


def test_an_executive_report_that_hides_a_gap_is_refused(owner, team, stand_in, engine):  # noqa: F811
    owner.ws("PUT", f"/agents/{team['hera']['id']}/status", json={"status": "inactive"})
    stand_in.script = writing(CHIEF=lambda asked: {"not_covered": []})
    ask(owner)
    engine()
    view = week(owner)
    report = view["executive"]
    assert (report["status"], report["summary"], view["delivered_at"]) == ("missing", "", None)
    told = owner.ws("GET", "/notifications").json()["items"][0]["title"]
    assert "itself is missing" in told
    assert owner.ws("GET", "/weekly-reports/recommendations").json()["total"] == 0

    # Asked again, the Chief of Staff does it properly.
    stand_in.script = writing()
    assert report["can_ask_again"] is True
    again = owner.ws("POST", f"{WEEKS}/{view['id']}/again")
    assert again.status_code == 200, again.text
    engine()
    view = week(owner)
    assert view["executive"]["status"] == "submitted" and view["delivered_at"]
    assert owner.ws("POST", f"{WEEKS}/{view['id']}/again").status_code == 409


def test_it_never_changes_afterwards(owner, team, engine, admin_db):  # noqa: F811
    ask(owner)
    engine()
    with pytest.raises(psycopg.errors.RestrictViolation):
        admin_db.execute(
            "update app.daily_reports set body = '{}' where id = %s",
            (week(owner)["executive"]["report_id"],),
        )


# Evidence and order ------------------------------------------------------------------------------


def facts_of_a_week():
    facts = Facts(
        since=datetime(2027, 6, 7, tzinfo=UTC),
        until=datetime(2027, 6, 13, tzinfo=UTC),
        timezone="UTC",
    )

    def fact(ref, group, label, status="verified"):
        return Fact(ref=ref, group=group, type="x", id=ref, label=label, status=status)

    facts.items = [
        fact("T1", "reports", "Finance", "unverified"),
        fact("T1.C1", "evidence", "Paid 1200 euros"),
        fact("T2", "reports", "Sales", "unverified"),
        fact("T2.O1", "evidence", "Call 7 customers"),
        fact("N1", "absent", "People", "missing"),
        fact("J1", "objectives", "Grow"),
    ]
    return facts


def proposal(**more):
    return {
        "action": "Pay earlier",
        "reason": "It cost 1200 euros",
        "refs": ["T1.C1"],
        "assumptions": [],
        "department": "T1",
        "urgency": "low",
        "financial": "low",
        "operational": "low",
        "objectives": "none",
        "benefit": "Fewer reminders",
        "due_in_days": 7,
        "needs_approval": True,
        **more,
    }


def report(**more):
    body = {
        "headline": "A week",
        "summary": "Little happened.",
        "performance": [],
        "departments": [
            {"report": "T1", "summary": "Paid.", "points": [said("Paid 1200 euros", "T1.C1")]},
            {"report": "T2", "summary": "Quiet.", "points": []},
        ],
        "not_covered": [{"department": "N1", "implication": "Nobody knows who left."}],
        "issues": [{**said("One report is missing", "N1", label="missing"), "severity": "low"}],
        "decisions": [],
        "inconsistencies": [],
        "recommendations": [proposal()],
    }
    return Executive(**{**body, **more})


PARTS = report().model_dump()["departments"]


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"departments": PARTS[:1]}, "T2 isn't covered"),
        ({"departments": [*PARTS, {**PARTS[0], "report": "N1"}]}, "N1 didn't submit"),
        ({"not_covered": []}, "N1"),
        ({"issues": []}, "incomplete coverage"),
        ({"performance": [said("Good", "T9")]}, "doesn't exist"),
        ({"performance": [said("Finance did well", "T1")]}, "T1 is unverified"),
        ({"performance": [said("Paid 1300 euros", "T1.C1")]}, "1300"),
        ({"departments": [{**PARTS[0], "summary": "Paid 9000."}, PARTS[1]]}, "9000"),
        (
            {"departments": [PARTS[0], {**PARTS[1], "points": [said("Paid", "T1.C1")]}]},
            "only that report's evidence",
        ),
        ({"recommendations": [proposal(reason="It saves 5000 euros")]}, "5000"),
        ({"recommendations": [proposal(refs=["J1"], reason="Grow")]}, "nothing that speaks"),
        ({"recommendations": [proposal(department="J1")]}, "isn't a department"),
        (
            {"recommendations": [proposal(financial="high", needs_approval=False)]},
            "needs approval",
        ),
    ],
)
def test_what_the_reports_do_not_hold_is_refused(more, why):
    problems = wrong_with(report(**more), facts_of_a_week())
    assert problems and why in " ".join(problems)


def test_what_they_hold_is_accepted():
    assert wrong_with(report(), facts_of_a_week()) == []
    guess = proposal(assumptions=["It could save 5000 euros a year"])
    assert wrong_with(report(recommendations=[guess]), facts_of_a_week()) == []
    with pytest.raises(ValueError, match="refs"):
        Proposal(**proposal(refs=[]))


def test_recommendations_are_ranked_by_what_depends_on_them():
    def made(name, *ratings):
        names = ("urgency", "financial", "operational", "objectives")
        return Proposal(**proposal(action=name, **dict(zip(names, ratings, strict=True))))

    small = made("small", "low", "none", "low", "none")
    goal = made("goal", "medium", "low", "low", "high")
    money = made("money", "medium", "high", "low", "low")
    fire = made("fire", "high", "low", "high", "none")
    assert [p.action for p in ranked([small, goal, money, fire])] == [
        "fire",
        "money",
        "goal",
        "small",
    ]
    assert (score(fire), score(small)) == (10, 3)
    assert [priority(p) for p in (fire, goal, small)] == ["high", "high", "low"]


def test_an_earlier_decision_can_not_be_passed_over():
    facts = Facts(
        since=datetime(2027, 6, 7, tzinfo=UTC), until=datetime(2027, 6, 13, tzinfo=UTC), timezone=""
    )
    facts.items = [Fact(ref="U1", group="followups", type="x", id="1", label="Pay earlier")]
    empty = (
        "activities achievements opportunities performance problems risks missing_information"
        " security decisions priorities recommendations"
    ).split()
    body = {"headline": "Quiet", "summary": "Little.", **dict.fromkeys(empty, [])}
    assert "U1" in " ".join(wrong_with_department(WeeklyBody(**body), facts, {}))
    body["follow_up"] = [said("It was paid", "U1")]
    assert wrong_with_department(WeeklyBody(**body), facts, {}) == []
    body["follow_up"].append(said("And more", label="estimated"))
    assert "only for" in " ".join(wrong_with_department(WeeklyBody(**body), facts, {}))


# The CEO -----------------------------------------------------------------------------------------


@pytest.fixture
def reported(owner, team, engine):  # noqa: F811
    ask(owner)
    engine()
    return week(owner)


def test_recommendations_have_all_they_need(reported):
    first, second = reported["recommendations"]
    assert (first["priority"], first["position"], first["score"]) == ("high", 1, 10)
    assert second["priority"] == "low"
    assert first["department_name"] == "Administration" and first["agent_name"] == "ADA"
    assert first["benefit"] and first["assumptions"] and first["refs"] and first["needs_approval"]
    due = date.fromisoformat(reported["report_date"]) + timedelta(days=14)
    assert (first["suggested_due"], first["state"]) == (str(due), "waiting")


def test_decisions_are_followed_into_the_next_week(  # noqa: PLR0915
    owner,
    team,  # noqa: F811
    stand_in,
    engine,
    admin_db,
    reported,
):
    first, second = reported["recommendations"]
    soon = str(date.today() + timedelta(days=20))
    yes = chosen(
        owner, first, decision="approved", work="project", project_name="Faster", due_on=soon
    )
    assert (yes["status"], yes["state"], yes["due_on"]) == ("approved", "working", soon)
    project = owner.ws("GET", f"/projects/{yes['project_id']}").json()
    assert (project["name"], project["due_on"], project["tasks"]) == ("Faster", soon, 1)
    task = owner.ws("GET", f"/tasks/{yes['task_id']}").json()
    assert task["assignee_agent_id"] == team["ada"]["id"]
    # A yes isn't a permission: nothing ran.
    assert owner.ws("GET", "/executions", params={"task_id": task["id"]}).json()["total"] == 0
    assert decide(owner, first, decision="rejected").json()["error"]["code"] == "already_decided"

    # The second one needs a closer look first. That starts at once.
    assert decide(owner, second, decision="analysis").status_code == 422  # about what?
    asked = chosen(owner, second, decision="analysis", note="What does it cost?", start=True)
    assert asked["state"] == "analysis" and asked["analysis_done"] is False
    engine()
    assert "What does it cost?" in "".join(r.prompt for r in stand_in.requests)
    tracked = owner.ws("GET", "/weekly-reports/recommendations").json()
    assert tracked["total"] == 2
    assert {t["analysis_done"] for t in tracked["items"] if t["id"] == second["id"]} == {True}
    chosen(owner, second, decision="rejected", note="Too dear")

    # The next week: both departments say what became of it.
    a_week_ago(admin_db, owner)
    ask(owner)
    engine()
    view = week(owner)
    told = {u["recommendation_id"]: u for u in view["updates"]}
    assert set(told) == {first["id"], second["id"]}
    assert (told[first["id"]]["state"], told[second["id"]]["state"]) == ("working", "rejected")
    assert "Simulated follow-up" in told[first["id"]]["text"]
    own = read(owner, line(view, "Administration"))
    (fact,) = [f for f in own["facts"]["items"] if f["group"] == "followups"]
    assert "Faster: 0 of 1 tasks done" in fact["detail"] and soon in fact["detail"]
    seen = owner.ws("GET", "/weekly-reports/recommendations", params={"show": "all"}).json()
    mine = next(t for t in seen["items"] if t["id"] == first["id"])
    assert [u["state"] for u in mine["updates"]] == ["working"]

    # Done, reported once more, and then it is over.
    body = {k: project[k] for k in ("name", "description", "department_id", "due_on")}
    path = f"/projects/{project['id']}"
    owner.ws("PUT", path, json={**body, "status": "completed"}).raise_for_status()
    a_week_ago(admin_db, owner)
    ask(owner)
    engine()
    told = {u["recommendation_id"]: u["state"] for u in week(owner)["updates"]}
    assert told == {first["id"]: "done"}
    a_week_ago(admin_db, owner)
    ask(owner)
    engine()
    assert week(owner)["updates"] == []


def test_assigning_deadlines_and_closing(owner, team, reported):  # noqa: F811
    first, second = reported["recommendations"]
    sales = team["atlas"]["department_id"]
    path = f"/weekly-reports/recommendations/{first['id']}"
    late = str(date.today() - timedelta(days=1))
    moved = owner.ws("PUT", path, json={"department_id": sales, "due_on": None})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["agent_name"], moved.json()["state"]) == ("ATLAS", "waiting")
    made = chosen(owner, first, decision="approved", work="task")
    task = owner.ws("GET", f"/tasks/{made['task_id']}").json()
    assert (task["department_id"], task["assignee_agent_id"]) == (sales, team["atlas"]["id"])
    # The deadline is that of the work, wherever it is changed.
    body = {"department_id": sales, "due_on": late}
    assert owner.ws("PUT", path, json=body).json()["state"] == "overdue"
    assert owner.ws("GET", f"/tasks/{task['id']}").json()["due_on"] == late
    other = {**body, "department_id": team["finn"]["department_id"]}
    assert owner.ws("PUT", path, json=other).json()["error"]["code"] == "work_started"
    finish_path = f"{path}/finish"
    done = {"note": "All paid"}
    assert owner.ws("POST", finish_path, json=done).json()["error"]["code"] == "work_started"
    owner.ws("PUT", f"/tasks/{task['id']}/status", json={"status": "done"}).raise_for_status()
    listed = {"show": "all"}
    seen = owner.ws("GET", "/weekly-reports/recommendations", params=listed).json()["items"]
    assert next(t for t in seen if t["id"] == first["id"])["state"] == "done"

    # Agreed without a task: a person closes it.
    assert chosen(owner, second, decision="approved")["state"] == "agreed"
    path = f"/weekly-reports/recommendations/{second['id']}/finish"
    closed = owner.ws("POST", path, json=done).json()
    assert (closed["state"], closed["finished_note"]) == ("done", "All paid")
    assert owner.ws("POST", path, json=done).status_code == 409


def test_only_the_ceo_decides_and_departments_see_their_own(owner, team, join, reported):  # noqa: F811
    first = reported["recommendations"][0]
    administrator = join(owner, "administrator")
    assert week(administrator)["recommendations"][0]["can_decide"] is False
    assert decide(administrator, first, decision="approved").status_code == 403
    employee = join(owner, "employee")
    assert week(employee) is None
    assert employee.ws("GET", f"{WEEKS}/{reported['id']}").status_code == 404
    assert employee.ws("POST", WEEKS).status_code == 403
    manager = join(owner, "department_manager", team["finn"]["department_id"])
    seen = week(manager)
    assert [r["department_name"] for r in seen["reports"]] == ["Finance & Accounting"]
    assert (seen["executive"], seen["recommendations"]) == (None, [])
    assert decide(manager, first, decision="approved").status_code == 404
    # The page of the daily reports can't be used to get around this one.
    path = f"/daily-reports/recommendations/{first['id']}/decision"
    assert owner.ws("POST", path, json={"decision": "approved"}).status_code == 404
