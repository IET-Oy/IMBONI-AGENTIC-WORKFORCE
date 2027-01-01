"""The charts of the reporting centre, and the records behind every bar.

Each chart is one query that gives a row per record. The chart counts those rows and a click on a
bar lists them, so a figure and its records can't disagree. People see what their role may see:
the same rows are missing from both."""

# ruff: noqa: S608 - the SQL is put together from constants. Values are parameters.

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.daily import reports, weeks
from imboni.modules.daily.reports import Period
from imboni.modules.information import requests
from imboni.modules.workforce import departments

ChartCode = Literal[
    "performance",
    "kpis",
    "completion",
    "outstanding",
    "risks",
    "finance",
    "compliance",
    "requests",
    "recommendations",
]


class CentreQuery(BaseModel):
    """Without dates: the last 90 days. Without a department: the company."""

    since: date | None = None
    until: date | None = None
    department_id: UUID | None = None
    # Risks, KPIs and who reported are read from the daily or from the weekly reports, never from
    # both: the same risk would count twice.
    reports: Period = "day"
    # Amounts of different currencies are never added up. None: the one most entries have.
    currency: str | None = None

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if (self.since is None) != (self.until is None):
            raise ValueError("Give both dates or neither")
        if self.since and self.until and not 0 <= (self.until - self.since).days <= 366:
            raise ValueError("The period has to be between a day and a year")
        return self


class ChartSeries(BaseModel):
    code: str
    label: str
    # Over the whole period. Of a level, such as open tasks: at the end of it.
    total: float


class ChartPoint(BaseModel):
    # The day, or the Monday of the week.
    day: date
    values: dict[str, float]


class Chart(BaseModel):
    code: ChartCode
    title: str
    how: str
    # False: a flow, such as tasks finished. True: how many there were at the end of each step.
    level: bool
    # A currency, or nothing for a count.
    unit: str
    series: list[ChartSeries]
    points: list[ChartPoint]
    # Why there is nothing to see, or what isn't in it.
    note: str = ""


class DepartmentFigures(BaseModel):
    id: UUID
    name: str
    # chart.series: its total.
    totals: dict[str, float]
    # Tasks completed in each step, in the order of the charts.
    completed: list[float]


class Analytics(BaseModel):
    since: date
    until: date
    timezone: str
    points_are: Literal["days", "weeks"]
    # Set for a role that is limited to its department.
    department_id: UUID | None
    charts: list[Chart]
    # Charts that this role can't see.
    hidden: list[str]
    currencies: list[str]
    departments: list[DepartmentFigures]


class SourceRecord(BaseModel):
    """What is behind a bar."""

    type: Literal[
        "task",
        "daily_report",
        "weekly_report",
        "request",
        "recommendation",
        "daily_advice",
        "record",
    ]
    id: str
    title: str
    who: str | None
    department_name: str | None
    detail: str
    series: str
    at: datetime
    amount: float | None


@dataclass(frozen=True)
class Definition:
    title: str
    how: str
    series: dict[str, str]
    needs: Permission
    # Gives series, day, at, type, id, title, who, department_id, department_name, detail, amount.
    source: str
    level: bool = False


# Someone whose role is limited to their department, but who has none, sees no department at all.
_PLACE = """((%(place)s::uuid is null or {0} = %(place)s)
  and (not %(scoped)s or {0} = %(my_department)s))"""


def _bucket(column: str) -> str:
    return f"date_trunc(%(unit)s, {column} at time zone %(tz)s)::date"


def _within(column: str) -> str:
    return (
        f"{column} >= (%(since)s::date::timestamp at time zone %(tz)s)"
        f" and {column} < ((%(until)s::date + 1)::timestamp at time zone %(tz)s)"
    )


# A task belongs to its department, or else to that of who does it, as in the reports. An
# initiative is private to the person who asked and to roles that see all AI work.
_TASK = """
    'task' as type, t.id::text as id, t.title,
      coalesce(g.display_name, nullif(u.full_name, ''), u.email, 'Nobody yet') as who,
      p.id as department_id, p.name as department_name"""
_TASKS = """
    from app.tasks t left join app.agents g on g.id = t.assignee_agent_id
      left join app.memberships m on m.id = t.assignee_member_id
      left join app.users u on u.id = m.user_id
      left join app.departments p
        on p.id = coalesce(t.department_id, g.department_id, m.department_id)"""
_OPEN_TO_ME = """t.tenant_id = %(tenant)s and t.daily_report_id is null
      and (t.initiative_id is null or %(reads)s or t.created_by = %(user)s
        or t.assignee_member_id = %(member)s)"""
_DUE = "coalesce('Due on ' || t.due_on, 'No due date')"
_ON_TIME = "(t.completed_at at time zone %(tz)s)::date <= t.due_on"

# A report that was asked for before its day counts on the day it was asked for or handed in.
_ON = """least(r.report_date,
  (coalesce(d.submitted_at, r.opens_at) at time zone %(tz)s)::date)"""
# The submitted or expected reports of departments, of days or of weeks.
_REPORT = f"""
    from app.daily_reports d join app.report_rounds r on r.id = d.round_id
    where {reports.SEEN} and d.kind = 'department' and r.period = %(reports)s
      and {_ON} between %(since)s and %(until)s"""
_REPORT_IS = "case r.period when 'day' then 'daily_report' else 'weekly_report' end as type"
_REPORT_DAY = f"date_trunc(%(unit)s, {_ON})::date as day"

_MONEY = """
    select case l.template_code when 'expenses' then 'expenses' else
        case v.direction when 'To a customer' then 'invoiced' when 'From a supplier' then 'bills'
        end end as series,
      date_trunc(%(unit)s, v.day)::date as day, v.day::timestamp at time zone %(tz)s as at,
      'record' as type, l.id::text || '/' || x.id as id, x.title, v.party as who,
      p.id as department_id, p.name as department_name,
      concat_ws(', ', l.name, x.field_values ->> 'status') as detail, v.amount, v.currency,
      v.day as on_day
    from app.records x join app.registers l on l.id = x.register_id
      join app.departments p on p.id = l.department_id
      -- A company can change the fields of its lists. What doesn't fit is left out, and counted.
      cross join lateral (select
        case when jsonb_typeof(x.field_values -> 'amount') = 'number'
          then (x.field_values ->> 'amount')::float end as amount,
        nullif(upper(btrim(x.field_values ->> 'currency')), '') as currency,
        x.field_values ->> 'direction' as direction,
        coalesce(x.field_values ->> 'other_party', x.field_values ->> 'claimed_by') as party,
        case when coalesce(x.field_values ->> 'issued_on', x.field_values ->> 'spent_on')
            ~ '^\\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\\d|3[01])$'
          then coalesce(x.field_values ->> 'issued_on', x.field_values ->> 'spent_on')::date
          end as day) v
    where x.tenant_id = %(tenant)s and l.template_code in ('invoices', 'expenses')"""
_WHOLE = "series is not null and on_day is not null and amount is not null and currency is not null"

CHARTS: dict[ChartCode, Definition] = {
    "performance": Definition(
        "Finished on time",
        "Finished tasks that had a due date: on or before that date, or later.",
        {"on_time": "On time", "late": "Late"},
        Permission.TASKS_READ,
        f"""select case when {_ON_TIME} then 'on_time' else 'late' end as series,
              {_bucket("t.completed_at")} as day, t.completed_at as at, {_TASK},
              {_DUE} as detail, null::float as amount
            {_TASKS} where {_OPEN_TO_ME} and t.status = 'done' and t.due_on is not null
              and {_within("t.completed_at")}""",
    ),
    "kpis": Definition(
        "KPIs in the reports",
        "How each department's own KPIs stood on the day of its report, as Imboni counted them or"
        " people recorded them. KPIs without a figure and those still running aren't shown.",
        {"on_target": "On target", "off_target": "Off target"},
        Permission.REPORTS_READ,
        f"""select f ->> 'state' as series, {_REPORT_DAY}, d.submitted_at as at, {_REPORT_IS},
              d.id::text as id, f ->> 'label' as title, d.agent_name as who, d.department_id,
              d.department_name, f ->> 'detail' as detail, null::float as amount
            from app.daily_reports d join app.report_rounds r on r.id = d.round_id
              cross join lateral jsonb_array_elements(d.facts -> 'items') f
            where {reports.SEEN} and d.kind = 'department' and d.status = 'submitted'
              and r.period = %(reports)s and {_ON} between %(since)s and %(until)s
              and f ->> 'group' = 'kpis' and f ->> 'state' in ('on_target', 'off_target')""",
    ),
    "completion": Definition(
        "Tasks created and completed",
        "Tasks by the day they were created, and by the day they were finished.",
        {"created": "Created", "completed": "Completed"},
        Permission.TASKS_READ,
        f"""select 'created' as series, {_bucket("t.created_at")} as day, t.created_at as at,
              {_TASK}, {_DUE} as detail, null::float as amount
            {_TASKS} where {_OPEN_TO_ME} and {_within("t.created_at")}
            union all
            select 'completed', {_bucket("t.completed_at")}, t.completed_at, {_TASK}, {_DUE},
              null::float
            {_TASKS} where {_OPEN_TO_ME} and t.status = 'done'
              and {_within("t.completed_at")}""",
    ),
    "outstanding": Definition(
        "Outstanding tasks",
        "Tasks that weren't finished at the end of each step, worked out from when they were"
        " created and finished. Cancelled tasks aren't counted, and due dates are those of today.",
        {"in_time": "Not due yet", "overdue": "Overdue"},
        Permission.TASKS_READ,
        f"""select case when t.due_on < (b.until - interval '1 second')::date then 'overdue'
                else 'in_time' end as series, b.day, t.created_at as at, {_TASK},
              {_DUE} as detail, null::float as amount
            {_TASKS} join (select s::date as day,
                least(s + ('1 ' || %(unit)s)::interval, %(until)s::date + 1) as until
              from generate_series(date_trunc(%(unit)s, %(since)s::date::timestamp),
                %(until)s::date::timestamp, ('1 ' || %(unit)s)::interval) s) b
              on t.created_at < b.until at time zone %(tz)s
                and (t.completed_at is null or t.completed_at >= b.until at time zone %(tz)s)
            where {_OPEN_TO_ME} and t.status <> 'cancelled'""",
        level=True,
    ),
    "risks": Definition(
        "Problems and risks",
        "What the departments called serious or medium in their reports. The AI employee that wrote"
        " the report judged it. A risk that is reported again counts again.",
        {"high": "Serious", "medium": "Medium"},
        Permission.REPORTS_READ,
        f"""select c.line ->> 'severity' as series, {_REPORT_DAY}, d.submitted_at as at,
              {_REPORT_IS}, d.id::text as id, c.line ->> 'text' as title, d.agent_name as who,
              d.department_id, d.department_name, c.kind as detail, null::float as amount
            from app.daily_reports d join app.report_rounds r on r.id = d.round_id
              cross join lateral (
                select 'Problem' as kind, jsonb_array_elements(d.body -> 'problems') as line
                union all select 'Risk', jsonb_array_elements(d.body -> 'risks')) c
            where {reports.SEEN} and d.kind = 'department' and d.status = 'submitted'
              and r.period = %(reports)s and {_ON} between %(since)s and %(until)s
              and c.line ->> 'severity' in ('high', 'medium')""",
    ),
    "finance": Definition(
        "Money in the finance records",
        "Amounts in the lists “Invoices and bills” and “Expenses”, by the day they were issued or"
        " spent. This isn't bookkeeping: it is as complete as those lists.",
        {
            "invoiced": "Invoiced to customers",
            "bills": "Bills from suppliers",
            "expenses": "Expenses",
        },
        Permission.RECORDS_READ,
        f"""select series, day, at, type, id, title, who, department_id, department_name, detail,
              amount
            from ({_MONEY}) y where {_WHOLE} and currency = %(currency)s
              and on_day between %(since)s and %(until)s""",
    ),
    "compliance": Definition(
        "Reports handed in",
        "Every report that a department owed: in time, after the time for it, or never.",
        {"on_time": "In time", "late": "Late", "missing": "Missing"},
        Permission.REPORTS_READ,
        f"""select case when d.status = 'missing' then 'missing'
                when d.submitted_at > r.closes_at then 'late' else 'on_time' end as series,
              {_REPORT_DAY}, coalesce(d.submitted_at, r.closes_at) as at, {_REPORT_IS},
              d.id::text as id, d.department_name || ', ' || r.report_date as title,
              d.agent_name as who, d.department_id, d.department_name, d.problem as detail,
              null::float as amount
            {_REPORT} and d.status in ('submitted', 'missing')""",
    ),
    "requests": Definition(
        "Requests for information",
        "What AI employees asked people for, by the day they asked, and what was verified or ended"
        " without it, by the day that happened.",
        {
            "asked": "Asked for",
            "verified": "Verified",
            "without": "Ended without it",
        },
        Permission.REPORTS_READ,
        f"""select e.series, {_bucket("e.at")} as day, e.at, 'request' as type, q.id::text as id,
              'Request ' || q.number || ': ' || q.title as title, q.requested_from_name as who,
              q.department_id, q.department_name,
              initcap(replace(q.status, '_', ' ')) || ', due on ' || q.due_on as detail,
              null::float as amount
            from ({requests.VISIBLE}) q cross join lateral (values ('asked', q.created_at),
              (case q.status when 'verified' then 'verified' else 'without' end, q.closed_at))
                e (series, at)
            where {_within("e.at")}""",
    ),
    "recommendations": Definition(
        "Recommendations",
        "What the reports recommended, what the CEO decided about it, and what was then carried"
        " out. Carried out follows from the task or project, not from what an AI employee says.",
        {"made": "Made", "decided": "Decided", "done": "Carried out"},
        Permission.REPORTS_READ,
        f"""select e.series, {_bucket("e.at")} as day, e.at,
              case when x.details is null then 'daily_advice' else 'recommendation' end as type,
              (case when x.details is null then d.id else x.id end)::text as id, x.body as title,
              null::text as who, w.id as department_id, w.name as department_name,
              replace(st.state, '_', ' ') as detail, null::float as amount
            from app.report_recommendations x join app.daily_reports d on d.id = x.report_id
              join app.report_rounds r on r.id = d.round_id
              join app.company_settings c on c.tenant_id = x.tenant_id {weeks.FOLLOWED}
              cross join lateral (select coalesce(x.department_id, d.department_id) as id,
                coalesce(nullif(x.department_name, ''), d.department_name) as name) w
              cross join lateral (values ('made', d.submitted_at),
                ('decided', case when x.status in ('approved', 'rejected') then x.decided_at end),
                ('done', case when st.state = 'done'
                  then coalesce(x.finished_at, p.completed_at, t.completed_at) end))
                e (series, at)
            where {reports.SEEN} and {_within("e.at")}""",
    ),
}
# The last step of a chart is today, so a whole year has at most 54 of them.
_MOST_DAYS = 45


@dataclass(frozen=True)
class Reach:
    timezone: str
    since: date
    until: date
    unit: Literal["day", "week"]
    department_id: UUID | None
    reports: Period
    currency: str | None
    currencies: list[str]
    # Finance records without a date, an amount or a currency.
    left_out: int

    def steps(self) -> list[date]:
        day = self.since
        if self.unit == "week":
            day -= timedelta(days=day.weekday())
        step = timedelta(days=7 if self.unit == "week" else 1)
        found = []
        while day <= self.until:
            found.append(day)
            day += step
        return found

    def params(self, ctx: WorkspaceContext) -> dict[str, Any]:
        return {
            **reports.params(ctx),
            **requests.params(ctx),
            "member": ctx.member_id,
            "tz": self.timezone,
            "since": self.since,
            "until": self.until,
            "unit": self.unit,
            "place": self.department_id,
            "reports": self.reports,
            "currency": self.currency,
        }


async def reach(ctx: WorkspaceContext, query: CentreQuery) -> Reach:
    row = await fetch_one(
        ctx.conn,
        "select timezone, (now() at time zone timezone)::date as today from app.company_settings"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert row is not None  # noqa: S101 - created together with the company
    place = query.department_id
    if ctx.department_scoped:
        if place and place != ctx.department_id:
            raise not_allowed("Your role sees its own department only.")
        place = ctx.department_id
    elif place:
        await departments.get(ctx, place)  # not found, also for another company's
    until = min(query.until or row["today"], row["today"])
    since = query.since or until - timedelta(days=89)
    if since > until:
        raise AppError(422, "in_the_future", "The period hasn't started yet.")
    found: list[str] = []
    left_out = 0
    if ctx.can(Permission.RECORDS_READ):
        rows = await fetch_all(
            ctx.conn,
            f"select currency, count(*) filter (where {_WHOLE}) as whole,"
            f" count(*) filter (where not ({_WHOLE})) as broken from ({_MONEY}) y"
            f" where {_PLACE.format('department_id')}"
            " group by currency order by 2 desc, 1",
            {**reports.params(ctx), "tz": row["timezone"], "unit": "day", "place": place},
        )
        found = [r["currency"] for r in rows if r["currency"] and r["whole"]]
        left_out = sum(r["broken"] for r in rows)
    return Reach(
        timezone=row["timezone"],
        since=since,
        until=until,
        unit="day" if (until - since).days < _MOST_DAYS else "week",
        department_id=place,
        reports=query.reports,
        currency=query.currency or (found[0] if found else None),
        currencies=found,
        left_out=left_out,
    )


def _rows(code: ChartCode) -> str:
    return f"select * from ({CHARTS[code].source}) y where {_PLACE.format('department_id')}"


async def _count(ctx: WorkspaceContext, where: Reach, code: ChartCode) -> list[dict[str, Any]]:
    rows = await fetch_all(
        ctx.conn,
        "select series, day, department_id, coalesce(sum(amount), count(*))::float as value"
        f" from ({_rows(code)}) z group by 1, 2, 3",
        where.params(ctx),
    )
    return [dict(row) for row in rows]


def _note(code: ChartCode, where: Reach, empty: bool) -> str:
    if code != "finance":
        return "Nothing in this period." if empty else ""
    parts = []
    if not where.currencies:
        parts.append(
            "No financial data yet. It comes from the lists “Invoices and bills” and “Expenses”"
            " in Records, filled by people or by the finance AI employee."
        )
    elif empty:
        parts.append("Nothing in this period and currency.")
    if where.left_out:
        parts.append(
            f"{where.left_out} {'entry has' if where.left_out == 1 else 'entries have'} no date,"
            " amount, currency or direction, and can't be counted."
        )
    return " ".join(parts)


async def analytics(
    ctx: WorkspaceContext, query: CentreQuery, only: tuple[ChartCode, ...] | None = None
) -> Analytics:
    where = await reach(ctx, query)
    steps = where.steps()
    names = {
        row["id"]: row["name"]
        for row in await fetch_all(
            ctx.conn,
            "select id, name from app.departments where tenant_id = %(tenant)s"
            f" and status = 'active' and {_PLACE.format('id')}"
            " order by lower(name)",
            {**reports.params(ctx), "place": where.department_id},
        )
    }
    shares = {
        key: DepartmentFigures(id=key, name=names[key], totals={}, completed=[]) for key in names
    }
    completed: dict[UUID, dict[date, float]] = {key: {} for key in names}
    charts, hidden = [], []
    for code, chart in CHARTS.items():
        if only and code not in only:
            continue
        if not ctx.can(chart.needs):
            hidden.append(chart.title)
            continue
        rows = await _count(ctx, where, code)
        values: dict[date, dict[str, float]] = {s: dict.fromkeys(chart.series, 0.0) for s in steps}
        totals = dict.fromkeys(chart.series, 0.0)
        for row in rows:
            series, day, value, place = (
                row["series"],
                row["day"],
                row["value"],
                row["department_id"],
            )
            values[day][series] += value
            if place in completed and (code, series) == ("completion", "completed"):
                completed[place][day] = value
            if chart.level and day != steps[-1]:
                continue
            totals[series] += value
            if place in shares:
                own = shares[place].totals
                own[f"{code}.{series}"] = own.get(f"{code}.{series}", 0) + value
        charts.append(
            Chart(
                code=code,
                title=chart.title,
                how=chart.how,
                level=chart.level,
                unit=(where.currency or "") if code == "finance" else "",
                series=[
                    ChartSeries(code=key, label=label, total=totals[key])
                    for key, label in chart.series.items()
                ],
                points=[ChartPoint(day=day, values=found) for day, found in values.items()],
                note=_note(code, where, not rows),
            )
        )
    for key, share in shares.items():
        share.completed = [completed[key].get(day, 0) for day in steps]
    return Analytics(
        since=where.since,
        until=where.until,
        timezone=where.timezone,
        points_are="weeks" if where.unit == "week" else "days",
        department_id=where.department_id,
        charts=charts,
        hidden=hidden,
        currencies=where.currencies,
        departments=list(shares.values()),
    )


async def records(
    ctx: WorkspaceContext,
    paging: PageParams,
    query: CentreQuery,
    code: ChartCode,
    series: str | None,
    day: date | None,
    search: str | None,
) -> Page[SourceRecord]:
    """What one bar, one series or a whole chart was counted from."""
    chart = CHARTS[code]
    if not ctx.can(chart.needs):
        raise not_allowed("Your role can't see the records behind this chart.")
    if series is not None and series not in chart.series:
        raise AppError(422, "invalid_reference", "This chart has no such series.")
    where = await reach(ctx, query)
    if day is None and chart.level:
        day = where.steps()[-1]  # a task is in every step that it was open in
    return await paginate(
        ctx.conn,
        SourceRecord,
        f"""select * from ({_rows(code)}) z
          where (%(series)s::text is null or series = %(series)s)
            and (%(day)s::date is null or day = %(day)s)
            and (%(search)s::text is null or strpos(lower(concat_ws(' ', title, who,
              department_name, detail)), lower(%(search)s)) > 0)""",
        {**where.params(ctx), "series": series, "day": day, "search": search},
        order="at desc, id, title",
        paging=paging,
    )
