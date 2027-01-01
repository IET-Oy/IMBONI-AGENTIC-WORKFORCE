"""One calendar, one record of everything that runs by itself, and news that reaches people.

The engine, the database and the encryption are real. AI answers and email services are stand-ins
(tests/stand_in.py, tests/outside.py), so nothing here shows that a real service delivers."""

import asyncio
import base64
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from imboni.modules.delivery import service as delivery
from imboni.modules.execution import rounds, schedules
from imboni.modules.execution.schedules import last_whole
from imboni.modules.integrations.connectors import CONNECTORS
from imboni.modules.tenancy.calendar import Calendar, Timing, next_due
from tests.conftest import make_engine
from tests.stand_in import Say
from tests.stand_in import plan as script_plan
from tests.test_daily_reports import writing
from tests.test_default_workforce import team  # noqa: F401 - a fixture
from tests.test_engine import hire
from tests.test_information_requests import employ, expense, later, now, only
from tests.test_integrations import change, sign_in, test
from tests.test_workspace import code

pytestmark = pytest.mark.xdist_group("engine")
WEEK = (1, 2, 3, 4, 5)
DAILY = {"kind": "time", "every": "day", "at": "09:00", "day_off": "run"}


def plan(**more):
    return {
        "name": "Look at the agents",
        "trigger": DAILY,
        "action": {"kind": "agent_check"},
        **more,
    }


def task(**more):
    return {"kind": "task", "title": "Count the stock", **more}


def make(account, **more):
    return account.add("/schedules", **plan(**more))


def read(account, schedule):
    return account.ws("GET", f"/schedules/{schedule['id']}").json()


def runs(account, schedule=None, **params):
    if schedule:
        params["schedule_id"] = schedule["id"]
    params["page_size"] = 100
    return account.ws("GET", "/schedule-runs", params=params).json()["items"]


def detail(account, run):
    return account.ws("GET", f"/schedule-runs/{run['id']}").json()


def built_in(account, kind):
    items = account.ws("GET", "/schedules").json()["items"]
    return next(s for s in items if s["kind"] == kind)


def due(admin_db, schedule, **ago):
    """Its time came this long ago."""
    admin_db.execute(
        "update app.schedules set next_at = date_trunc('second', now()) - %s, check_at = now()"
        " where id = %s",
        (timedelta(**ago), schedule["id"]),
    )


def hurry(admin_db, schedule):
    """The wait before the next try is over."""
    admin_db.execute(
        "update app.schedule_runs set check_at = now() where schedule_id = %s"
        " and finished_at is null",
        (schedule["id"],),
    )


def status(account, schedule, to):
    return account.ws("PUT", f"/schedules/{schedule['id']}/status", json={"status": to})


def notices(account, kind):
    items = account.ws("GET", "/notifications?most=100").json()["items"]
    return [n for n in items if n["kind"] == kind]


@pytest.fixture(autouse=True)
def script(stand_in):
    stand_in.script = writing()


# The calendar --------------------------------------------------------------------------------


def when(after, days=None, zone="Europe/Helsinki", **timing):
    found = next_due(
        Timing(**{"every": "day", "at": "09:00", **timing}),
        datetime.fromisoformat(after),
        days or Calendar(zone, WEEK),
    )
    return found.astimezone(UTC).strftime("%Y-%m-%d %H:%M")


def test_nine_oclock_stays_nine_oclock_when_the_clocks_change():
    assert when("2027-03-27T12:00:00+00:00") == "2027-03-28 06:00"
    assert when("2027-03-26T12:00:00+00:00") == "2027-03-27 07:00"
    # Half past three doesn't exist on 28 March, and happens twice on 31 October.
    assert when("2027-03-27T12:00:00+00:00", at="03:30") == "2027-03-28 01:30"
    first = when("2027-10-30T12:00:00+00:00", at="03:30")
    assert first == "2027-10-31 00:30"
    assert when("2027-10-31T00:30:00+00:00", at="03:30") == "2027-11-01 01:30"


def test_days_off():
    days = Calendar("Europe/Helsinki", WEEK, {date(2027, 12, 6)})  # a Monday
    friday = "2027-12-03T12:00:00+00:00"
    assert when(friday, days) == "2027-12-04 07:00"
    assert when(friday, days, day_off="skip") == "2027-12-07 07:00"
    assert when(friday, days, every="week", weekdays=[1], day_off="next") == "2027-12-07 07:00"
    assert when(friday, days, every="week", weekdays=[1], day_off="skip") == "2027-12-13 07:00"


def test_months_quarters_and_every_few_days():
    assert when("2027-02-11T12:00:00+00:00", every="quarter", day_of_month=10) == "2027-04-10 06:00"
    assert when("2027-02-11T12:00:00+00:00", every="month", day_of_month=10) == "2027-03-10 07:00"
    found = when(
        "2027-02-11T12:00:00+00:00", every="days", every_days=10, starts_on=date(2027, 2, 1)
    )
    assert found == "2027-02-21 07:00"


def test_the_last_whole_period():
    day = date(2027, 1, 6)
    assert last_whole("day", day) == (date(2027, 1, 5), date(2027, 1, 5))
    assert last_whole("week", day) == (date(2026, 12, 28), date(2027, 1, 3))
    assert last_whole("month", day) == (date(2026, 12, 1), date(2026, 12, 31))
    assert last_whole("quarter", date(2027, 5, 31)) == (date(2027, 1, 1), date(2027, 3, 31))


def test_each_company_keeps_its_own_days_off(owner, join, sign_up):
    found = owner.ws("GET", "/public-holidays", params={"country": "FI", "year": 2027}).json()
    assert found["known"]
    independence = next(d for d in found["days"] if d["day"] == "2027-12-06")
    owner.add("/holidays", days=[independence])
    assert [d["day"] for d in owner.ws("GET", "/holidays").json()] == ["2027-12-06"]
    again = owner.ws("POST", "/holidays", json={"days": [independence]})
    assert code(again) == (409, "already_off")
    left = owner.ws("GET", "/public-holidays", params={"country": "FI", "year": 2027}).json()
    assert "2027-12-06" not in [d["day"] for d in left["days"]]
    assert not owner.ws("GET", "/public-holidays", params={"country": "XX", "year": 2027}).json()[
        "known"
    ]
    other = sign_up()
    other.create_workspace("Other")
    assert other.ws("GET", "/holidays").json() == []
    employee = join(owner, "employee")
    assert employee.ws("DELETE", "/holidays/2027-12-06").status_code == 403
    assert owner.ws("DELETE", "/holidays/2027-12-06").json() == []


def test_a_holiday_moves_what_was_planned(owner, engine, admin_db):
    made = make(owner, trigger={**DAILY, "day_off": "skip"})
    before = datetime.fromisoformat(read(owner, made)["next_at"])
    owner.add("/holidays", days=[{"day": str((before + timedelta(hours=3)).date()), "name": "Off"}])
    engine()
    assert datetime.fromisoformat(read(owner, made)["next_at"]) > before
    assert runs(owner, made) == []


# What people set up -----------------------------------------------------------------------------


def test_a_schedule_runs_once_for_each_moment(owner, engine, admin_db):
    made = make(owner)
    assert made["next_at"]
    due(admin_db, made, minutes=1)
    engine()
    engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["started_by"], run["timezone"]) == (
        "succeeded",
        "schedule",
        "Africa/Nairobi",
    )
    assert run["due_at"] < run["started_at"] <= run["finished_at"]
    assert [entry["status"] for entry in detail(owner, run)["log"]] == [
        "waiting",
        "running",
        "succeeded",
    ]
    assert datetime.fromisoformat(read(owner, made)["next_at"]) > datetime.now(UTC)
    # The same moment again, as if the engine had stopped before it saved the next one.
    at = datetime.fromisoformat(run["due_at"])
    admin_db.execute(
        "update app.schedules set next_at = %s, check_at = now() where id = %s", (at, made["id"])
    )
    engine()
    assert len(runs(owner, made)) == 1


def test_an_ai_employee_does_scheduled_work(owner, engine, admin_db):
    agent = hire(owner, "Ada")
    made = make(owner, name="Stock", action=task(assignee_agent_id=agent["id"], due_in_days=2))
    due(admin_db, made, minutes=1)
    engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["agent_name"]) == ("succeeded", "Ada")
    work = owner.ws("GET", f"/executions/{run['execution_id']}").json()
    assert work["task_id"] == run["task_id"]
    assert owner.ws("GET", f"/tasks/{run['task_id']}").json()["due_on"]
    (news,) = notices(owner, "run_succeeded")
    assert (news["schedule_run_id"], run["delivery"]["told"]) == (run["id"], 1)


def test_work_that_failed_goes_on_and_is_not_made_again(owner, stand_in, engine, admin_db):
    agent = hire(owner, "Ada")
    made = make(owner, action=task(assignee_agent_id=agent["id"]), max_retries=1)
    due(admin_db, made, minutes=1)
    good = stand_in.script
    stand_in.script = lambda asked: script_plan() if asked.planning else Say(status=500)
    engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["retries"]) == ("retrying", 1), run
    assert run["error"]
    assert run["next_try_at"]
    stand_in.script = good
    hurry(admin_db, made)
    engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["retries"], run["error"]) == ("succeeded", 1, "")
    made_tasks = admin_db.execute(
        "select count(*) as n from app.tasks where tenant_id = %s", (owner.workspace,)
    ).fetchone()
    assert made_tasks["n"] == 1


def test_a_crash_leaves_nothing_half_done(owner, join, engine, admin_db, stand_in, monkeypatch):
    """The engine breaks after it made the task and before it wrote that down."""
    person = join(owner, "employee")
    made = make(owner, action=task(assignee_member_id=person.member_id_of(owner)), max_retries=2)
    due(admin_db, made, minutes=1)
    real = schedules._Run._done

    async def breaks(self, text):
        raise RuntimeError("power cut")

    monkeypatch.setattr(schedules._Run, "_done", breaks)
    with pytest.raises(RuntimeError):
        engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["retries"]) == ("retrying", 1)
    assert "RuntimeError" in run["error"]
    assert owner.ws("GET", "/tasks").json()["total"] == 0
    assert notices(person, "task_assigned") == []
    monkeypatch.setattr(schedules._Run, "_done", real)
    hurry(admin_db, made)
    engine()
    (run,) = runs(owner, made)
    assert run["status"] == "succeeded"
    assert owner.ws("GET", "/tasks").json()["total"] == 1
    assert len(notices(person, "task_assigned")) == 1
    assert run["delivery"]["told"] == 1


def test_it_gives_up_and_says_so(owner, engine, admin_db, monkeypatch):
    made = make(owner, max_retries=0)
    due(admin_db, made, minutes=1)

    async def breaks(self, ctx):
        raise RuntimeError("no")

    monkeypatch.setattr(schedules._Run, "_check_agents", breaks)
    with pytest.raises(RuntimeError):
        engine()
    assert runs(owner, made)[0]["status"] == "failed"
    assert [n["title"] for n in notices(owner, "schedule_failed")] == ["Failed: Look at the agents"]


@pytest.mark.parametrize(("if_missed", "last"), [("run", "succeeded"), ("skip", "missed")])
def test_moments_that_were_missed_are_written_down(owner, engine, admin_db, if_missed, last):
    made = make(owner, trigger={**DAILY, "every": "hour", "at": "00:00"}, if_missed=if_missed)
    now = datetime.now(UTC)
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
    if now.minute < 16:
        start -= timedelta(hours=1)
    admin_db.execute(
        "update app.schedules set next_at = %s, check_at = now() where id = %s",
        (start, made["id"]),
    )
    engine()
    found = [r["status"] for r in runs(owner, made)]
    if now.minute < 16:
        last = "succeeded"  # it came less than a quarter of an hour late
    assert found[0] == last
    assert set(found[1:]) == {"missed"}
    assert 3 <= len(found) <= 6  # one more if the hour strikes just now


def test_two_at_once_are_never_started(owner, engine, admin_db):
    made = make(owner)
    owner.add(f"/schedules/{made['id']}/runs")
    response = owner.ws("POST", f"/schedules/{made['id']}/runs")
    assert code(response) == (409, "going_on")
    admin_db.execute(
        "update app.schedule_runs set check_at = now() + interval '1 hour' where schedule_id = %s",
        (made["id"],),
    )
    due(admin_db, made, minutes=1)
    engine()
    assert sorted(r["status"] for r in runs(owner, made)) == ["skipped", "waiting"]


def test_pause_resume_edit_and_deactivate(owner, engine, admin_db):
    made = make(owner)
    paused = status(owner, made, "paused").json()
    assert (paused["status"], paused["next_at"]) == ("paused", None)
    due(admin_db, made, minutes=1)
    engine()
    assert runs(owner, made) == []
    assert status(owner, made, "active").json()["next_at"]
    edited = owner.ws("PUT", f"/schedules/{made['id']}", json=plan(name="Another name")).json()
    assert (edited["version"], edited["name"]) == (2, "Another name")
    assert [(v["number"], v["name"]) for v in edited["versions"]] == [
        (2, "Another name"),
        (1, "Look at the agents"),
    ]
    due(admin_db, made, minutes=1)
    engine()
    assert runs(owner, made)[0]["version"] == 2
    assert status(owner, made, "inactive").json()["status"] == "inactive"
    assert owner.ws("POST", f"/schedules/{made['id']}/runs").status_code == 409
    actions = [e["action"] for e in owner.ws("GET", "/audit-log").json()["items"]]
    for done in ("created", "updated", "paused", "resumed", "deactivated"):
        assert f"schedule.{done}" in actions


def test_an_event_makes_a_task_but_never_a_chain(owner, engine, admin_db):
    made = make(
        owner,
        trigger={"kind": "event", "event": "task.created"},
        action=task(title="Look at the new task", assignee_member_id=owner.member_id()),
    )
    assert made["next_at"] is None
    owner.add("/tasks", title="Something new")
    engine()
    engine()
    (run,) = runs(owner, made)
    assert (run["status"], run["started_by"]) == ("succeeded", "event")
    titles = [t["title"] for t in owner.ws("GET", "/tasks").json()["items"]]
    assert sorted(titles) == ["Look at the new task", "Something new"]
    text = owner.ws("GET", f"/tasks/{run['task_id']}").json()["description"]
    assert "title: Something new" in text


def test_a_report_is_made_and_the_chosen_people_hear(owner, join, engine, admin_db):
    person = join(owner, "administrator")
    made = make(
        owner,
        name="Last month",
        action={"kind": "report", "period": "month"},
        tell=[person.member_id()],
    )
    due(admin_db, made, minutes=1)
    engine()
    (run,) = runs(owner, made)
    assert run["status"] == "succeeded"
    assert owner.ws("GET", f"/reports/{run['report_id']}").status_code == 200
    (news,) = notices(person, "custom_report")
    assert news["report_id"] == run["report_id"]
    assert news["schedule_run_id"] == run["id"]
    assert notices(owner, "custom_report") == []


def test_who_lost_the_right_no_longer_has_it_done(owner, join, engine, admin_db):
    person = join(owner, "administrator")
    made = make(person)
    due(admin_db, made, minutes=1)
    path = f"/members/{person.member_id()}"
    owner.ws("PATCH", path, json={"role_id": owner.role_id("employee")}).raise_for_status()
    engine()
    now = read(owner, made)
    assert now["status"] == "paused"
    assert "may no longer" in now["pause_reason"]
    assert runs(owner, made)[0]["status"] == "failed"


def test_who_may_see_and_make_schedules(owner, join):
    made = make(owner)
    employee = join(owner, "employee")
    assert employee.ws("POST", "/schedules", json=plan()).status_code == 403
    assert employee.ws("PUT", f"/schedules/{made['id']}", json=plan()).status_code == 403
    assert status(employee, made, "paused").status_code == 403


@pytest.mark.parametrize(
    "wrong",
    [
        {"trigger": {**DAILY, "every": "week"}},
        {"trigger": {**DAILY, "every": "days"}},
        {"trigger": {**DAILY, "every": "hour", "day_off": "next"}},
        {"trigger": {**DAILY, "at": "25:00"}},
        {"trigger": {"kind": "event", "event": "task.created"}},
        {"action": {"kind": "task", "title": "For nobody"}},
        {"max_retries": 99},
    ],
)
def test_a_schedule_that_makes_no_sense_is_refused(owner, wrong):
    assert owner.ws("POST", "/schedules", json=plan(**wrong)).status_code == 422


# What was there already ----------------------------------------------------------------------------


def test_built_in_schedules_follow_their_settings(owner):
    for kind in ("daily_reports", "weekly_reports", "information"):
        assert built_in(owner, kind)["status"] == "active", kind
    daily = built_in(owner, "daily_reports")
    assert not daily["can_edit"]
    response = owner.ws("PUT", f"/schedules/{daily['id']}", json=plan())
    assert code(response) == (409, "built_in")
    path = "/daily-reports/settings"
    settings = owner.ws("GET", path).json()
    body = {k: settings[k] for k in ("enabled", "report_time", "days", "grace_minutes")}
    body |= {"recipient_member_id": settings["recipient_member_id"]}
    owner.ws("PUT", path, json={**body, "report_time": "15:30"}).raise_for_status()
    after = read(owner, daily)
    assert (after["version"], "15:30" in after["when"]) == (daily["version"] + 1, True)
    assert after["versions"][0]["created_by_name"] == "Olive Owner"
    owner.ws("PUT", path, json={**body, "report_time": "15:30", "enabled": False})
    assert read(owner, daily)["status"] == "inactive"


def open_days(account, admin_db, days=3):
    admin_db.execute(
        "update app.daily_report_settings set counts_from = now() - %s * interval '1 day',"
        " days = '{1,2,3,4,5}' where tenant_id = %s",
        (days, account.workspace),
    )
    admin_db.execute(
        "update app.agents set created_at = now() - interval '30 days' where tenant_id = %s",
        (account.workspace,),
    )


def test_daily_reports_are_on_the_record_and_days_off_are_free(owner, team, engine, admin_db):  # noqa: F811
    open_days(owner, admin_db)
    engine()
    daily = built_in(owner, "daily_reports")
    found = [r for r in runs(owner, daily) if r["finished_at"]]
    assert found
    assert {r["status"] for r in found} == {"succeeded"}
    assert all("of 16 departments reported" in r["result"] for r in found)
    assert len({r["report_date"] for r in found}) == len(found)
    for run in found:
        assert date.fromisoformat(run["report_date"]).isoweekday() <= 5
        assert run["delivery"]["told"] == 1
    days = [r["report_date"] for r in runs(owner, daily)]
    # Another company with the same settings, for which those days are holidays.
    admin_db.execute("delete from app.company_holidays where tenant_id = %s", (owner.workspace,))
    assert len(days) == len(owner.ws("GET", "/daily-reports/days").json()["items"])


def test_no_daily_report_on_a_holiday(owner, team, engine, admin_db):  # noqa: F811
    today = date.today()
    off = [{"day": str(today - timedelta(days=n)), "name": "Off"} for n in range(-1, 5)]
    owner.add("/holidays", days=off)
    open_days(owner, admin_db)
    engine()
    assert owner.ws("GET", "/daily-reports/days").json()["items"] == []
    next_at = owner.ws("GET", "/daily-reports/settings").json()["next_at"]
    assert datetime.fromisoformat(next_at).date() > today + timedelta(days=1)


def test_a_report_day_that_breaks_is_tried_again(owner, team, engine, admin_db, monkeypatch):  # noqa: F811
    open_days(owner, admin_db)
    real = rounds._Round.move_on

    async def breaks(self):
        raise RuntimeError("no")

    monkeypatch.setattr(rounds._Round, "move_on", breaks)
    with pytest.raises(RuntimeError):
        engine()
    daily = built_in(owner, "daily_reports")
    broken = [r for r in runs(owner, daily) if r["status"] == "retrying"]
    assert [r["retries"] for r in broken] == [1]
    monkeypatch.setattr(rounds._Round, "move_on", real)
    admin_db.execute(
        "update app.report_rounds set check_at = now() where tenant_id = %s and closed_at is null",
        (owner.workspace,),
    )
    engine()
    after = next(r for r in runs(owner, daily) if r["id"] == broken[0]["id"])
    assert (after["status"], after["retries"], after["error"]) == ("succeeded", 1, "")


def test_the_week_is_on_the_record(owner, team, engine, admin_db):  # noqa: F811
    admin_db.execute(
        "update app.weekly_report_settings set counts_from = now() - interval '7 days'"
        " where tenant_id = %s",
        (owner.workspace,),
    )
    admin_db.execute(
        "update app.agents set created_at = now() - interval '30 days' where tenant_id = %s",
        (owner.workspace,),
    )
    engine()
    weekly = built_in(owner, "weekly_reports")
    (run,) = runs(owner, weekly)
    assert run["report_period"] == "week"
    assert date.fromisoformat(run["report_date"]).isoweekday() == 7
    assert weekly["when"].startswith("Every Sunday at 06:00")


def test_reports_that_can_no_longer_be_made_are_missed(owner, team, admin_db):  # noqa: F811
    open_days(owner, admin_db, days=15)
    admin_db.execute("select app.engine_note_missed(true)")
    admin_db.execute("select app.engine_note_missed(true)")
    daily = built_in(owner, "daily_reports")
    found = runs(owner, daily)
    assert found
    assert {r["status"] for r in found} == {"missed"}
    assert len({r["due_at"] for r in found}) == len(found)
    assert owner.ws("GET", "/schedules").json()["numbers"]["missed"] == len(found)


def test_document_reminders_are_sent_once(owner, stand_in, engine, admin_db):
    stand_in.looks = True
    employ(owner, "FINN")
    only(admin_db, owner, "expense_receipt")
    expense(owner)
    now(owner)
    engine()
    information = built_in(owner, "information")
    done = [r for r in runs(owner, information) if r["status"] == "succeeded"]
    assert sum(r["delivery"]["told"] for r in done) == len(notices(owner, "information_needed"))
    assert len(notices(owner, "information_needed")) == 1
    later(admin_db, owner, 4)
    engine()
    engine()
    reminded = notices(owner, "information_reminder") + notices(owner, "information_escalated")
    assert reminded
    count = len(reminded)
    engine()
    again = notices(owner, "information_reminder") + notices(owner, "information_escalated")
    assert len(again) == count
    assert all(n["schedule_run_id"] for n in again)


# News -------------------------------------------------------------------------------------------------


def resend(account, sender="news@acme.example", key="good-key"):
    body = {"name": "Mail", "values": {"sender": sender, "key": key}}
    return account.ws("POST", "/integrations/connectors/resend/key", json=body)


def switch_on(account, connection, **more):
    settings = account.ws("GET", "/notifications/settings").json()
    body = {k: settings[k] for k in ("daily_at", "policies")}
    body |= {"email_enabled": True, "connection_id": connection["id"]}
    return account.ws("PUT", "/notifications/settings", json=body | more)


def mailed(stand_in, path="/emails"):
    return [a for a in stand_in.outside.asked if a[2] == path]


def choose(account, category, email="now", in_app=True):
    choice = {"category": category, "email": email, "in_app": in_app}
    response = account.ws("PUT", "/notifications/preferences", json={"choices": [choice]})
    assert response.status_code == 200, response.text
    return next(c for c in response.json()["choices"] if c["category"] == category)


@pytest.fixture
def mail(owner, stand_in):
    made = resend(owner)
    assert made.status_code == 201, made.text
    assert test(owner, made.json())["working"]
    assert switch_on(owner, made.json()).status_code == 200
    stand_in.outside.asked.clear()
    return made.json()


def give_task(owner, person, title="Call the bank"):
    return owner.add("/tasks", title=title, assignee_member_id=person.member_id_of(owner))


def emails(account):
    return account.ws("GET", "/notifications/emails").json()["items"]


def test_email_only_after_a_real_test(owner, stand_in):
    made = resend(owner).json()
    assert made["status"] == "authenticated"
    response = switch_on(owner, made)
    assert code(response) == (409, "not_tested")
    said = test(owner, made)
    assert owner.email in said["message"]
    assert said["integration"]["simulated"]
    settings = switch_on(owner, made).json()
    assert (settings["email_enabled"], settings["simulated"]) == (True, True)
    assert resend(owner, key="bad").status_code == 422
    assert resend(owner, sender="a@b.example\r\nBcc: x@y.example").status_code == 422


def test_nothing_is_emailed_unless_someone_chose_it(owner, join, mail, engine, stand_in):
    person = join(owner, "employee")
    give_task(owner, person)
    engine()
    assert mailed(stand_in) == []
    choose(person, "tasks")
    give_task(owner, person, "Pay\r\nBcc: x@y.example")
    engine()
    ((_, _, _, _, headers, body),) = mailed(stand_in)
    assert body["to"] == [person.email]
    assert "\n" not in body["subject"]
    assert headers["idempotency-key"]
    (sent,) = emails(owner)
    assert (sent["status"], sent["category"], sent["simulated"]) == ("sent", "tasks", True)
    assert "title" not in sent
    assert person.ws("GET", "/notifications/emails").status_code == 403


def test_what_was_read_first_is_not_emailed(owner, join, mail, engine, stand_in):
    person = join(owner, "employee")
    choose(person, "tasks")
    give_task(owner, person)
    person.ws("POST", "/notifications/read")
    engine()
    assert mailed(stand_in) == []
    assert emails(owner)[0]["status"] == "skipped"


def test_only_by_email_stays_out_of_the_app(owner, join, mail, engine, stand_in):
    person = join(owner, "employee")
    choose(person, "tasks", in_app=False)
    give_task(owner, person)
    found = person.ws("GET", "/notifications").json()
    assert (found["unread"], found["items"]) == (0, [])
    engine()
    assert len(mailed(stand_in)) == 1


def test_a_rule_of_the_company_cannot_be_switched_off(owner, join, mail, engine, stand_in):
    person = join(owner, "employee")
    rule = {"category": "tasks", "email": "now", "required": True}
    switch_on(owner, mail, policies=[rule]).raise_for_status()
    choice = choose(person, "tasks", email="off", in_app=False)
    assert (choice["locked"], choice["email"], choice["in_app"]) == (True, "now", True)
    give_task(owner, person)
    engine()
    assert len(mailed(stand_in)) == 1
    assert len(notices(person, "task_assigned")) == 1


def test_a_daily_summary_is_one_email(owner, join, mail, engine, stand_in, admin_db):
    person = join(owner, "employee")
    choose(person, "tasks", email="daily")
    for title in ("First", "Second"):
        give_task(owner, person, title)
    engine()
    assert mailed(stand_in) == []
    admin_db.execute(
        "update app.notification_emails set check_at = now() where user_id = %s", (person.id,)
    )
    engine()
    ((*_, body),) = mailed(stand_in)
    assert "First" in body["text"]
    assert "Second" in body["text"]
    engine()
    assert len(mailed(stand_in)) == 1


def test_a_service_that_is_away_is_asked_again_with_the_same_key(
    owner, join, mail, engine, stand_in, admin_db
):
    person = join(owner, "employee")
    choose(person, "tasks")
    give_task(owner, person)
    stand_in.outside.broken["api.resend.com"] = 503
    engine()
    (waiting,) = emails(owner)
    assert (waiting["status"], waiting["attempts"]) == ("waiting", 1)
    assert waiting["error"]
    del stand_in.outside.broken["api.resend.com"]
    admin_db.execute(
        "update app.notification_emails set check_at = now() where id = %s", (waiting["id"],)
    )
    engine()
    assert emails(owner)[0]["status"] == "sent"
    first, second = mailed(stand_in)
    assert first[4]["idempotency-key"] == second[4]["idempotency-key"]


def test_gmail_is_never_asked_twice_if_it_may_have_sent(owner, join, engine, stand_in, admin_db):
    made = sign_in(owner, "gmail_send", "Google")
    assert test(owner, made)["working"]
    switch_on(owner, made).raise_for_status()
    person = join(owner, "employee")
    choose(person, "tasks")
    give_task(owner, person)
    stand_in.outside.broken["gmail.googleapis.com"] = 503
    engine()
    assert emails(owner)[0]["status"] == "unknown"
    del stand_in.outside.broken["gmail.googleapis.com"]
    give_task(owner, person, "Éclair für Zoë")
    engine()
    raw = base64.urlsafe_b64decode(
        mailed(stand_in, "/gmail/v1/users/me/messages/send")[-1][5]["raw"]
    )
    assert f"To: {person.email}".encode() in raw
    # The engine stopped while it was sending.
    give_task(owner, person, "Third")
    admin_db.execute(
        "update app.notification_emails set status = 'sending' where status = 'waiting'"
        " and tenant_id = %s",
        (owner.workspace,),
    )
    count = len(mailed(stand_in, "/gmail/v1/users/me/messages/send"))
    engine()
    assert emails(owner)[0]["status"] == "unknown"
    assert len(mailed(stand_in, "/gmail/v1/users/me/messages/send")) == count


def test_who_left_gets_nothing(owner, join, mail, engine, stand_in):
    person = join(owner, "employee")
    choose(person, "tasks")
    give_task(owner, person)
    path = f"/members/{person.member_id_of(owner)}"
    owner.ws("PATCH", path, json={"status": "suspended"}).raise_for_status()
    engine()
    assert mailed(stand_in) == []
    assert emails(owner)[0]["status"] == "skipped"


def test_nobody_elses_mailbox_can_be_chosen(owner, join, stand_in):
    made = resend(owner).json()
    test(owner, made)
    other = join(owner, "administrator")
    assert switch_on(other, made).status_code == 403
    change(owner, made, audience="company").raise_for_status()
    assert switch_on(other, made).status_code == 200


def test_an_ai_employee_cannot_send_with_it(owner, mail, stand_in, engine):
    agent = hire(owner, "Ada")
    change(owner, mail, agent_ids=[agent["id"]], audience="company").raise_for_status()
    assert all(not c.actions for c in CONNECTORS.values() if c.send)


def test_people_hear_about_approvals(owner, join):
    asks = join(owner, "employee")
    made = asks.add("/approvals", title="Buy a printer")
    (news,) = notices(owner, "approval_needed")
    assert news["approval_id"] == made["id"]
    path = f"/approvals/{made['id']}/decision"
    decided = owner.ws("POST", path, json={"decision": "approved"})
    assert decided.status_code == 200, decided.text
    assert [n["title"] for n in notices(asks, "approval_decided")] == ["Approved: Buy a printer"]


def test_my_choices_are_my_own(owner, join, restricted_as):
    person = join(owner, "employee")
    choose(person, "tasks")
    assert restricted_as(owner, "select * from app.notification_preferences") == []
    assert len(restricted_as(person, "select * from app.notification_preferences")) == 1


@pytest.fixture
def restricted_as(api_db_url):
    def ask(account, query):
        with psycopg.connect(api_db_url, autocommit=True) as conn:
            conn.execute("select set_config('app.user_id', %s, false)", (account.id,))
            conn.execute("select set_config('app.tenant_id', %s, false)", (account.workspace,))
            return conn.execute(query).fetchall()

    return ask


def test_two_engines_never_do_the_same_thing_twice(owner, engine, admin_db, stand_in, join, mail):
    person = join(owner, "employee")
    choose(person, "tasks")
    made = make(owner, action=task(assignee_member_id=person.member_id_of(owner)))
    engine()
    due(admin_db, made, minutes=1)

    async def both():
        one, two = make_engine(stand_in.url), make_engine(stand_in.url)
        async with one.open(), two.open():
            for _ in range(4):
                for step in ("plan_schedule_once", "run_schedule_once", "mail_once"):
                    await asyncio.gather(getattr(one, step)(), getattr(two, step)())

    asyncio.run(both())
    assert len(runs(owner, made)) == 1
    assert owner.ws("GET", "/tasks").json()["total"] == 1
    assert len(mailed(stand_in)) == 1
    assert delivery.EmailClaim  # the same code that the engine runs
