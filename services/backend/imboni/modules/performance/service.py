"""Dashboards for the company, a department or an AI employee, and the records behind them."""

from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.performance import figures, kpis
from imboni.modules.performance.figures import ON_TIME, Group, MeasureResult, Reach, reach, within
from imboni.modules.performance.kpis import KpiStatus
from imboni.modules.workforce import agents, departments
from imboni.modules.workforce.catalogue import MeasureCode
from imboni.modules.workforce.profile import MEASURE_UNITS

Compare = Literal["previous", "year", "none"]


class PerformanceQuery(BaseModel):
    """Without dates: the last 30 days. Without a department or AI employee: the company."""

    since: date | None = None
    until: date | None = None
    department_id: UUID | None = None
    agent_id: UUID | None = None

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if self.department_id and self.agent_id:
            raise ValueError("Choose a department or an AI employee, not both")
        if (self.since is None) != (self.until is None):
            raise ValueError("Give both dates or neither")
        if self.since and self.until and not 0 <= (self.until - self.since).days <= 366:
            raise ValueError("The period has to be between a day and a year")
        return self


class PerformancePeriod(BaseModel):
    since: date
    until: date


class PerformancePoint(BaseModel):
    # The day, or the Monday of the week.
    day: date
    tasks_completed: int
    with_due_date: int
    on_time: int
    runs_ended: int
    runs_failed: int
    ai_cost: float


class PerformanceShare(BaseModel):
    id: UUID | None
    name: str
    values: dict[MeasureCode, float | None]


class PerformanceAlert(BaseModel):
    kind: Literal["overdue_tasks", "waiting_approvals", "failed_runs", "kpis_off_target"]
    count: int
    message: str


class PerformanceOverview(BaseModel):
    scope: Literal["company", "department", "agent"]
    name: str
    period: PerformancePeriod
    compared_with: PerformancePeriod | None
    timezone: str
    generated_at: datetime
    measures: list[MeasureResult]
    points_are: Literal["days", "weeks"]
    points: list[PerformancePoint]
    # The company's departments, or a department's AI employees. People are never compared.
    breakdown_by: Group | None
    breakdown: list[PerformanceShare]
    kpis: list[KpiStatus]
    alerts: list[PerformanceAlert]


class PerformanceRecord(BaseModel):
    type: Literal["task", "approval", "run", "other"]
    id: str
    title: str
    who: str | None
    department_name: str | None
    at: datetime
    value: float | None
    unit: str
    # False: it counts against the measure. None: neither.
    good: bool | None


async def _reach(ctx: WorkspaceContext, query: PerformanceQuery) -> tuple[Reach, date, str]:
    """Whose figures, today's date where the company is, and the name."""
    row = await fetch_one(
        ctx.conn,
        "select s.timezone, (now() at time zone s.timezone)::date as today, t.name"
        " from app.company_settings s join app.tenants t on t.id = s.tenant_id"
        " where s.tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert row is not None  # noqa: S101 - created together with the company
    today, name = row["today"], row["name"]
    if query.agent_id:
        name = (await agents.get(ctx, query.agent_id)).display_name
    elif query.department_id:
        name = (await departments.get(ctx, query.department_id)).name
    until = min(query.until or today, today)
    since = query.since or today - timedelta(days=29)
    if since > until:
        raise AppError(422, "in_the_future", "The period hasn't started yet.")
    where = Reach(row["timezone"], since, until, query.department_id, query.agent_id)
    return where, today, name


def _a_year_before(day: date) -> date:
    return day.replace(year=day.year - 1, day=28 if (day.month, day.day) == (2, 29) else day.day)


def _earlier(where: Reach, compare: Compare) -> Reach | None:
    if compare == "none":
        return None
    if compare == "year":
        since, until = _a_year_before(where.since), _a_year_before(where.until)
    else:
        until = where.since - timedelta(days=1)
        since = until - (where.until - where.since)
    return Reach(where.timezone, since, until, where.department_id, where.agent_id)


async def _points(ctx: WorkspaceContext, where: Reach, weeks: bool) -> list[PerformancePoint]:
    def bucket(column: str) -> str:
        return f"date_trunc('{'week' if weeks else 'day'}', {column} at time zone %(tz)s)::date"

    queries = (
        f"""select {bucket("t.completed_at")} as day, count(*) as tasks_completed,
              count(t.due_on) as with_due_date, count(*) filter (where {ON_TIME}) as on_time
            from app.tasks t
            where t.daily_report_id is null and {reach("t", "assignee_agent_id")}
              and t.status = 'done'
              and {within("t.completed_at")} group by 1""",  # noqa: S608
        f"""select {bucket("e.finished_at")} as day, count(*) as runs_ended,
              count(*) filter (where e.status = 'failed') as runs_failed
            from app.executions e where {reach("e")} and e.status <> 'cancelled'
              and {within("e.finished_at")} group by 1""",  # noqa: S608
        f"""select {bucket("r.created_at")} as day,
              sum(coalesce(r.cost_micros, r.reserved_micros)) / 1e6 as ai_cost
            from app.ai_requests r where {reach("r")} and {within("r.created_at")}
            group by 1""",  # noqa: S608
    )
    step = timedelta(days=7 if weeks else 1)
    day = where.since - timedelta(days=where.since.weekday()) if weeks else where.since
    empty = {name: 0 for name in PerformancePoint.model_fields if name != "day"}
    found: dict[date, dict[str, Any]] = {}
    while day <= where.until:
        found[day] = {**empty, "day": day}
        day += step
    for query in queries:
        for row in await fetch_all(ctx.conn, query, where.params(ctx)):
            found[row["day"]].update(row)
    return [PerformancePoint.model_validate(point) for point in found.values()]


async def _breakdown(ctx: WorkspaceContext, where: Reach, by: Group) -> list[PerformanceShare]:
    if by == "department":
        rows = await fetch_all(
            ctx.conn,
            "select id, name, status = 'active' as listed from app.departments"
            " where tenant_id = %s order by lower(name)",
            (ctx.tenant_id,),
        )
    else:
        rows = await fetch_all(
            ctx.conn,
            "select id, display_name as name, status = 'active' as listed from app.agents"
            " where tenant_id = %s and department_id = %s order by lower(display_name)",
            (ctx.tenant_id, where.department_id),
        )
    counted = await figures.count(ctx, where, by)

    def line(key: UUID | None, name: str) -> PerformanceShare:
        counts = counted.get(key, {})
        return PerformanceShare(
            id=key,
            name=name,
            values={code: figures.work_out(code, counts)[0] for code in figures.MEASURES},
        )

    lines = [line(r["id"], r["name"]) for r in rows if r["listed"] or r["id"] in counted]
    if None in counted:
        lines.append(line(None, "No department" if by == "department" else "People"))
    return lines


async def _alerts(
    ctx: WorkspaceContext, where: Reach, lines: list[KpiStatus]
) -> list[PerformanceAlert]:
    """What needs someone now, whatever period is shown. Only what the reader may open."""
    asks: tuple[tuple[Any, Permission, str, str, str], ...] = (
        (
            "overdue_tasks",
            Permission.TASKS_READ,
            f"""app.tasks t where {reach("t", "assignee_agent_id")}
                and t.status in ('open', 'in_progress', 'blocked')
                and t.due_on < (now() at time zone %(tz)s)::date""",
            "task is overdue",
            "tasks are overdue",
        ),
        (
            "waiting_approvals",
            Permission.APPROVALS_READ,
            f"""app.approvals a where {reach("a")} and a.status = 'pending'
                and a.created_at < now() - interval '1 day'""",
            "request has waited for a decision for more than a day",
            "requests have waited for a decision for more than a day",
        ),
        (
            "failed_runs",
            Permission.EXECUTIONS_READ,
            f"""app.executions e where {reach("e")} and e.status = 'failed'
                and e.finished_at > now() - interval '7 days'""",
            "piece of AI work failed in the last 7 days",
            "pieces of AI work failed in the last 7 days",
        ),
    )
    found = []
    for kind, permission, source, one, many in asks:
        if not ctx.can(permission):
            continue
        row = await fetch_one(
            ctx.conn,
            f"select count(*) as n from {source}",  # noqa: S608 - written above
            where.params(ctx),
        )
        if row and row["n"]:
            message = f"{row['n']} {one if row['n'] == 1 else many}"
            found.append(PerformanceAlert(kind=kind, count=row["n"], message=message))
    if off := sum(line.state == "off_target" for line in lines):
        message = f"{off} KPI{' is' if off == 1 else 's are'} off target"
        found.append(PerformanceAlert(kind="kpis_off_target", count=off, message=message))
    return found


async def overview(
    ctx: WorkspaceContext, query: PerformanceQuery, compare: Compare
) -> PerformanceOverview:
    where, today, name = await _reach(ctx, query)
    earlier = _earlier(where, compare)
    counts = (await figures.count(ctx, where)).get(None, {})
    before = (await figures.count(ctx, earlier)).get(None, {}) if earlier else None
    weeks = (where.until - where.since).days > 62
    by: Group | None = None
    if not query.agent_id:
        by = "agent" if query.department_id else "department"
    lines = await kpis.status(ctx, where.timezone, today, query.department_id, query.agent_id)
    return PerformanceOverview(
        scope="agent" if query.agent_id else "department" if query.department_id else "company",
        name=name,
        period=PerformancePeriod(since=where.since, until=where.until),
        compared_with=PerformancePeriod(since=earlier.since, until=earlier.until)
        if earlier
        else None,
        timezone=where.timezone,
        generated_at=datetime.now(UTC),
        measures=figures.results(counts, before),
        points_are="weeks" if weeks else "days",
        points=await _points(ctx, where, weeks),
        breakdown_by=by,
        breakdown=await _breakdown(ctx, where, by) if by else [],
        kpis=lines,
        alerts=await _alerts(ctx, where, lines),
    )


# The records behind a figure ----------------------------------------------------------------------

_TASK = """'task' as type, t.id::text, t.title,
    coalesce(g.display_name, nullif(u.full_name, ''), u.email) as who, d.name as department_name"""
# An initiative is private to the person who asked and to roles that see all AI work.
_TASKS = f"""from app.tasks t left join app.agents g on g.id = t.assignee_agent_id
    left join app.memberships m on m.id = t.assignee_member_id left join app.users u
      on u.id = m.user_id left join app.departments d on d.id = t.department_id
    where {reach("t", "assignee_agent_id")} and t.daily_report_id is null
      and (t.initiative_id is null or %(all_work)s or t.created_by = %(user)s
        or t.assignee_member_id = %(member)s)"""  # noqa: S608
_DONE = f"{_TASKS} and t.status = 'done' and {within('t.completed_at')}"
_HOURS = "extract(epoch from {} - {}) / 3600"


def _finished(value: str, good: str, extra: str = "") -> str:
    return f"select {_TASK}, t.completed_at as at, {value} as value, {good} as good {_DONE} {extra}"


_COST = f"""
    select case when e.id is null then 'other' else 'run' end as type,
      coalesce(e.id::text, '') as id,
      coalesce(t.title, 'Writing help and tests') as title, g.display_name as who,
      d.name as department_name, max(r.created_at) as at,
      sum(coalesce(r.cost_micros, r.reserved_micros)) / 1e6 as value, null::boolean as good
    from app.ai_requests r left join app.executions e on e.id = r.execution_id
      left join app.tasks t on t.id = e.task_id left join app.agents g on g.id = r.agent_id
      left join app.departments d on d.id = r.department_id
    where {reach("r")} and {within("r.created_at")} group by e.id, t.title, g.id, d.id"""  # noqa: S608
_RECORDS: dict[MeasureCode, tuple[Permission, str]] = {
    "tasks_completed": (Permission.TASKS_READ, _finished("null::float", "null::boolean")),
    "on_time_rate": (
        Permission.TASKS_READ,
        _finished("null::float", ON_TIME, "and t.due_on is not null"),
    ),
    "first_time_rate": (
        Permission.TASKS_READ,
        _finished("t.rework_count", "t.rework_count = 0", "and t.requires_approval"),
    ),
    "rework_rate": (Permission.TASKS_READ, _finished("t.rework_count", "t.rework_count = 0")),
    "response_hours": (
        Permission.TASKS_READ,
        f"select {_TASK}, t.created_at as at,"
        f" {_HOURS.format('t.started_at', 't.created_at')} as value, null::boolean as good"
        f" {_TASKS} and t.status <> 'cancelled' and {within('t.created_at')}",
    ),
    "approval_hours": (
        Permission.APPROVALS_READ,
        f"""select 'approval' as type, a.id::text, a.title,
              coalesce(g.display_name, nullif(u.full_name, ''), u.email) as who,
              d.name as department_name, a.decided_at as at,
              {_HOURS.format("a.decided_at", "a.created_at")} as value, null::boolean as good
            from app.approvals a left join app.agents g on g.id = a.agent_id
              left join app.users u on u.id = a.requested_by
              left join app.departments d on d.id = a.department_id
            where {reach("a")} and a.decided_by is not null
              and {within("a.decided_at")}""",  # noqa: S608
    ),
    "failure_rate": (
        Permission.EXECUTIONS_READ,
        f"""select 'run' as type, e.id::text, t.title, g.display_name as who,
              d.name as department_name, e.finished_at as at, null::float as value,
              e.status = 'succeeded' as good
            from app.executions e join app.tasks t on t.id = e.task_id
              join app.agents g on g.id = e.agent_id
              left join app.departments d on d.id = e.department_id
            where {reach("e")} and e.status <> 'cancelled'
              and {within("e.finished_at")}""",  # noqa: S608
    ),
    "ai_cost": (Permission.EXECUTIONS_READ, _COST),
    "cost_per_task": (Permission.EXECUTIONS_READ, _COST),
}
# What the value of a record is counted in, where that differs from the measure.
_UNITS: dict[MeasureCode, str] = {
    "first_time_rate": "times sent back",
    "rework_rate": "times sent back",
    "on_time_rate": "",
    "failure_rate": "",
}


async def records(
    ctx: WorkspaceContext,
    paging: PageParams,
    query: PerformanceQuery,
    measure: MeasureCode,
    search: str | None,
    problems_only: bool,
) -> Page[PerformanceRecord]:
    permission, source = _RECORDS[measure]
    if not ctx.can(permission):
        raise not_allowed("Your role can see the totals, but not the records behind them.")
    where, _, _ = await _reach(ctx, query)
    return await paginate(
        ctx.conn,
        PerformanceRecord,
        f"""select x.*, %(unit)s::text as unit from ({source}) x
          where (%(search)s::text is null or strpos(lower(concat_ws(' ', title, who,
              department_name)), lower(%(search)s)) > 0)
            and (not %(problems)s or good is false)""",  # noqa: S608 - written above
        {
            **where.params(ctx),
            "all_work": ctx.can(Permission.EXECUTIONS_READ),
            "user": ctx.user_id,
            "member": ctx.member_id,
            "unit": _UNITS.get(measure, MEASURE_UNITS[measure]),
            "search": search,
            "problems": problems_only,
        },
        order="at desc, id",
        paging=paging,
    )
