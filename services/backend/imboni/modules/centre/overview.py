"""The first page of the reporting centre: what came in, what is missing and what waits for the CEO.

It counts what the other modules hold, with the rights of the person who looks. A part that their
role may not see is left out, not shown as zero."""

# ruff: noqa: S608 - the SQL is put together from constants. Values are parameters.

from collections import Counter
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.pagination import PageParams
from imboni.core.permissions import Permission
from imboni.modules.centre import archive
from imboni.modules.centre.analytics import CentreQuery, analytics, reach
from imboni.modules.centre.archive import ArchivedReport
from imboni.modules.daily import reports, weeks
from imboni.modules.daily.reports import Day, ReportLine
from imboni.modules.daily.weeks import Proposed, State, Week
from imboni.modules.governance import service as approvals
from imboni.modules.information import requests
from imboni.modules.performance import kpis

_FIRST = 5


class OverdueRequest(BaseModel):
    id: UUID
    number: int
    title: str
    department_name: str | None
    requested_from_name: str
    due_on: date


class Requests(BaseModel):
    open: int
    overdue: int
    to_check: int
    # The ones that are overdue longest.
    latest: list[OverdueRequest]


class WaitingApproval(BaseModel):
    id: UUID
    title: str
    risk: str
    asked_by: str | None
    department_name: str | None
    created_at: datetime


class Approvals(BaseModel):
    pending: int
    # Of these, the ones that this person can decide.
    for_me: int
    oldest: list[WaitingApproval]


class ReportedLine(BaseModel):
    """Something that a department wrote in its newest report."""

    report_id: UUID
    period: Literal["day", "week"]
    report_date: date
    department_name: str
    agent_name: str
    kind: Literal["problem", "risk", "decision"]
    text: str
    label: str


class Advice(BaseModel):
    """A recommendation of a daily report that waits for an answer."""

    id: UUID
    report_id: UUID
    report_date: date
    department_name: str
    text: str


class Decided(BaseModel):
    id: UUID
    # Weekly ones have a page of their own. Daily ones are on their report.
    period: Literal["day", "week"]
    report_id: UUID
    action: str
    department_name: str
    state: State
    decided_at: datetime
    due_on: date | None
    tasks: int
    tasks_done: int
    outcome: str


class Recommendations(BaseModel):
    waiting: int
    # Of the executive reports, most important first.
    weekly: list[Proposed]
    weekly_waiting: int
    daily: list[Advice]
    daily_waiting: int


class DepartmentLine(BaseModel):
    id: UUID
    name: str
    # The newest of each. None: it never owed one.
    daily: ReportLine | None
    weekly: ReportLine | None
    kpis_on_target: int
    kpis_off_target: int
    kpis_no_data: int
    # Over the last 30 days. None: this role may not see tasks.
    completed: int | None
    on_time: int | None
    late: int | None
    overdue: int | None
    days: list[float]


class CentreOverview(BaseModel):
    as_of: datetime
    timezone: str
    # Set for a role that is limited to its department.
    department_id: UUID | None
    daily: Day | None
    weekly: Week | None
    # The last 14 days.
    missing: list[ArchivedReport]
    missing_total: int
    requests: Requests
    approvals: Approvals | None
    recommendations: Recommendations
    # Of every department's newest report of the last 14 days.
    risks: list[ReportedLine]
    decisions: list[ReportedLine]
    decided: list[Decided]
    decided_states: dict[State, int]
    departments: list[DepartmentLine]


_NEWEST = f"""
    with newest as (select distinct on (d.department_id) d.id, d.body, d.department_name,
        d.agent_name, r.period, r.report_date
      from app.daily_reports d join app.report_rounds r on r.id = d.round_id
      where {reports.SEEN} and d.kind = 'department' and d.status = 'submitted'
        and r.report_date >= %(since)s
      order by d.department_id, r.cutoff_at desc nulls last, d.submitted_at desc)
    select n.id as report_id, n.period, n.report_date, n.department_name, n.agent_name, x.kind,
      x.line ->> 'text' as text, x.line ->> 'label' as label
    from newest n cross join lateral (
      select 'problem' as kind, jsonb_array_elements(n.body -> 'problems') as line
      union all select 'risk', jsonb_array_elements(n.body -> 'risks')
      union all select 'decision', jsonb_array_elements(n.body -> 'decisions')) x
    where x.kind = 'decision' or x.line ->> 'severity' = 'high'
    order by lower(n.department_name), x.kind
"""
_ADVICE = f"""
    select x.id, d.id as report_id, r.report_date, d.department_name, x.body as text
    from app.report_recommendations x join app.daily_reports d on d.id = x.report_id
      join app.report_rounds r on r.id = d.round_id
    where {reports.SEEN} and x.details is null and x.status = 'waiting'
    order by r.report_date desc, lower(d.department_name), x.position
"""
_DECIDED = f"""
    select x.id, r.period, d.id as report_id, x.body as action,
      coalesce(nullif(x.department_name, ''), d.department_name) as department_name, st.state,
      x.decided_at, du.due_on, pt.tasks, pt.tasks_done, x.finished_note as outcome
    from app.report_recommendations x join app.daily_reports d on d.id = x.report_id
      join app.report_rounds r on r.id = d.round_id
      join app.company_settings c on c.tenant_id = x.tenant_id {weeks.FOLLOWED}
    where {reports.SEEN} and x.decided_at is not null
    order by x.decided_at desc, x.id
"""


async def _requests(ctx: WorkspaceContext, place: UUID | None) -> Requests:
    params = {**requests.params(ctx), "place": place}
    mine = (
        f"select * from ({requests.VISIBLE}) v"
        " where (%(place)s::uuid is null or department_id = %(place)s)"
    )
    row = await fetch_one(
        ctx.conn,
        "select count(*) filter (where closed_at is null) as open,"
        " count(*) filter (where status = 'overdue') as overdue, count(*) filter (where"
        " status = 'requires_verification' or record_change = 'proposed') as to_check"
        f" from ({mine}) q",
        params,
    )
    latest = await fetch_all(
        ctx.conn,
        f"select * from ({mine}) q where status = 'overdue' order by due_on, number limit 5",
        params,
    )
    return Requests.model_validate({**(row or {}), "latest": [dict(r) for r in latest]})


async def _approvals(ctx: WorkspaceContext, place: UUID | None) -> Approvals:
    params = {**approvals.params(ctx), "place": place}
    waiting = (
        f"select * from ({approvals.VISIBLE}) v where status = 'pending'"
        " and (%(place)s::uuid is null or department_id = %(place)s)"
    )
    row = await fetch_one(
        ctx.conn,
        "select count(*) as pending, count(*) filter (where can_decide) as for_me"
        f" from ({waiting}) a",
        params,
    )
    oldest = await fetch_all(
        ctx.conn,
        "select id, title, risk, coalesce(agent_name, requested_by_name) as asked_by,"
        f" department_name, created_at from ({waiting}) a order by created_at, id limit 5",
        params,
    )
    return Approvals.model_validate({**(row or {}), "oldest": [dict(r) for r in oldest]})


async def _recommendations(ctx: WorkspaceContext) -> Recommendations:
    weekly = await weeks.proposals(ctx, "x.status in ('waiting', 'analysis')")
    weekly.sort(key=lambda one: (-one.score, one.report_date, one.position))
    daily = await fetch_all(ctx.conn, _ADVICE, reports.params(ctx))
    return Recommendations(
        waiting=len(weekly) + len(daily),
        weekly=weekly[:_FIRST],
        weekly_waiting=len(weekly),
        daily=[Advice.model_validate(row) for row in daily[:20]],
        daily_waiting=len(daily),
    )


async def _departments(
    ctx: WorkspaceContext, today: date, timezone: str, day: Day | None, week: Week | None
) -> list[DepartmentLine]:
    found = await analytics(
        ctx,
        CentreQuery(since=date.fromordinal(today.toordinal() - 29), until=today),
        ("performance", "completion", "outstanding"),
    )
    states: dict[UUID, Counter[str]] = {}
    for line in await kpis.status(ctx, timezone, today, None, None):
        states.setdefault(line.owner_id, Counter())[line.state] += 1

    async def lines(round_id: UUID | None) -> dict[UUID, ReportLine]:
        rows = await reports.of_round(ctx, round_id) if round_id else []
        return {
            r["department_id"]: ReportLine.model_validate(r)
            for r in rows
            if r["kind"] == "department"
        }

    daily, weekly = await lines(day.id if day else None), await lines(week.id if week else None)
    sees = ctx.can(Permission.TASKS_READ)

    def figure(totals: dict[str, float], name: str) -> int | None:
        return int(totals.get(name, 0)) if sees else None

    return [
        DepartmentLine(
            id=one.id,
            name=one.name,
            daily=daily.get(one.id),
            weekly=weekly.get(one.id),
            kpis_on_target=states.get(one.id, Counter())["on_target"],
            kpis_off_target=states.get(one.id, Counter())["off_target"],
            kpis_no_data=states.get(one.id, Counter())["no_data"],
            completed=figure(one.totals, "completion.completed"),
            on_time=figure(one.totals, "performance.on_time"),
            late=figure(one.totals, "performance.late"),
            overdue=figure(one.totals, "outstanding.overdue"),
            days=one.completed if sees else [],
        )
        for one in found.departments
    ]


async def overview(ctx: WorkspaceContext) -> CentreOverview:
    where = await reach(ctx, CentreQuery())
    today = where.until
    since = date.fromordinal(today.toordinal() - 13)
    first = PageParams(page=1, page_size=1)
    days = (await reports.days(ctx, first)).items
    all_weeks = (await weeks.weeks(ctx, first)).items
    day, week = (days[0] if days else None), (all_weeks[0] if all_weeks else None)
    missing = await archive.search(
        ctx, PageParams(page=1, page_size=10), kind="department", status="missing", since=since
    )
    told = [
        ReportedLine.model_validate(row)
        for row in await fetch_all(ctx.conn, _NEWEST, {**reports.params(ctx), "since": since})
    ]
    decided = [
        Decided.model_validate(row)
        for row in await fetch_all(ctx.conn, _DECIDED, reports.params(ctx))
    ]
    now = await fetch_one(ctx.conn, "select now() as at", ())
    assert now is not None  # noqa: S101 - always a row
    answer: dict[str, Any] = {
        "as_of": now["at"],
        "timezone": where.timezone,
        "department_id": where.department_id,
        "daily": day,
        "weekly": week,
        "missing": missing.items,
        "missing_total": missing.total,
        "requests": await _requests(ctx, where.department_id),
        "approvals": await _approvals(ctx, where.department_id)
        if ctx.can(Permission.APPROVALS_READ)
        else None,
        "recommendations": await _recommendations(ctx),
        "risks": [one for one in told if one.kind != "decision"],
        "decisions": [one for one in told if one.kind == "decision"],
        "decided": decided[:8],
        "decided_states": Counter(one.state for one in decided),
        "departments": await _departments(ctx, today, where.timezone, day, week),
    }
    return CentreOverview.model_validate(answer)
