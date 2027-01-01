from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.modules.audit import service as audit


class DayCount(BaseModel):
    day: date
    created: int
    completed: int
    approvals_requested: int
    ai_runs: int


class Dashboard(BaseModel):
    as_of: datetime
    timezone: str
    active_people: int
    departments: int
    ai_employees: int
    tasks_active: int
    tasks_blocked: int
    tasks_overdue: int
    approvals_pending: int
    documents: int
    # The last 90 days in the company's own time, today included.
    trend: list[DayCount]


class DepartmentActivity(BaseModel):
    name: str
    tasks_created: int
    tasks_completed: int


class ActivityData(BaseModel):
    """Counts of records in this product. Nothing here is estimated."""

    tasks_created: int
    tasks_completed: int
    approvals_requested: int
    approvals_approved: int
    approvals_rejected: int
    messages_sent: int
    documents_uploaded: int
    departments: list[DepartmentActivity]


class CreateReport(BaseModel):
    kind: Literal["company_activity"] = "company_activity"
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def _sensible_period(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("The end date must be on or after the start date")
        if (self.period_end - self.period_start).days > 366:
            raise ValueError("A report can cover up to a year")
        return self


class ReportSummary(BaseModel):
    id: UUID
    kind: Literal["company_activity"]
    period_start: date
    period_end: date
    timezone: str
    created_by_name: str
    created_at: datetime


class Report(ReportSummary):
    data: ActivityData


async def dashboard(ctx: WorkspaceContext) -> Dashboard:
    params = {"tenant": ctx.tenant_id}
    row = await fetch_one(
        ctx.conn,
        """
        select now() as as_of, s.timezone,
          (select count(*) from app.memberships
            where tenant_id = s.tenant_id and status = 'active') as active_people,
          (select count(*) from app.departments
            where tenant_id = s.tenant_id and status = 'active') as departments,
          (select count(*) from app.agents
            where tenant_id = s.tenant_id and status <> 'archived') as ai_employees,
          (select count(*) from app.approvals
            where tenant_id = s.tenant_id and status = 'pending') as approvals_pending,
          (select count(*) from app.documents where tenant_id = s.tenant_id) as documents,
          t.*
        from app.company_settings s cross join lateral (
          select count(*) as tasks_active,
            count(*) filter (where status = 'blocked') as tasks_blocked,
            count(*) filter (where due_on < (now() at time zone s.timezone)::date) as tasks_overdue
          from app.tasks where tenant_id = s.tenant_id and daily_report_id is null
            and status in ('open', 'in_progress', 'blocked')) t
        where s.tenant_id = %(tenant)s
        """,
        params,
    )
    trend = await fetch_all(
        ctx.conn,
        """
        with place as (
          select timezone, (now() at time zone timezone)::date as today
          from app.company_settings where tenant_id = %(tenant)s),
        events as (
          select created_at as at, 'created' as kind from app.tasks
            where tenant_id = %(tenant)s and daily_report_id is null
              and created_at > now() - interval '92 days'
          union all select completed_at, 'completed' from app.tasks
            where tenant_id = %(tenant)s and daily_report_id is null
              and completed_at > now() - interval '92 days'
          union all select created_at, 'approval' from app.approvals
            where tenant_id = %(tenant)s and created_at > now() - interval '92 days'
          union all select created_at, 'ai' from app.executions
            where tenant_id = %(tenant)s and created_at > now() - interval '92 days'),
        -- Counted before the days are added: joining every event to every day is slow.
        counted as (
          select (e.at at time zone p.timezone)::date as day,
            count(*) filter (where e.kind = 'created') as created,
            count(*) filter (where e.kind = 'completed') as completed,
            count(*) filter (where e.kind = 'approval') as approvals_requested,
            count(*) filter (where e.kind = 'ai') as ai_runs
          from events e cross join place p group by 1)
        select d.day::date as day, coalesce(c.created, 0) as created,
          coalesce(c.completed, 0) as completed,
          coalesce(c.approvals_requested, 0) as approvals_requested,
          coalesce(c.ai_runs, 0) as ai_runs
        from place p
          cross join lateral generate_series(p.today - 89, p.today, interval '1 day') as d (day)
          left join counted c on c.day = d.day::date
        order by d.day
        """,
        params,
    )
    return Dashboard.model_validate({**(row or {}), "trend": trend})


async def _activity(ctx: WorkspaceContext, start: date, end: date, timezone: str) -> ActivityData:
    params = {"tenant": ctx.tenant_id, "start": start, "end": end, "tz": timezone}

    def within(column: str) -> str:
        return (
            f"{column} >= (%(start)s::date::timestamp at time zone %(tz)s) and"
            f" {column} < ((%(end)s::date + 1)::timestamp at time zone %(tz)s)"
        )

    totals = await fetch_one(
        ctx.conn,
        f"""
        select
          (select count(*) from app.tasks where tenant_id = %(tenant)s
            and daily_report_id is null
            and {within("created_at")}) as tasks_created,
          (select count(*) from app.tasks where tenant_id = %(tenant)s
            and daily_report_id is null
            and {within("completed_at")}) as tasks_completed,
          (select count(*) from app.approvals where tenant_id = %(tenant)s
            and {within("created_at")}) as approvals_requested,
          (select count(*) from app.approvals where tenant_id = %(tenant)s
            and status = 'approved' and {within("decided_at")}) as approvals_approved,
          (select count(*) from app.approvals where tenant_id = %(tenant)s
            and status = 'rejected' and {within("decided_at")}) as approvals_rejected,
          (select count(*) from app.messages where tenant_id = %(tenant)s
            and {within("created_at")}) as messages_sent,
          (select count(*) from app.documents where tenant_id = %(tenant)s
            and {within("created_at")}) as documents_uploaded
        """,  # noqa: S608 - within() is given column names from this function only
        params,
    )
    by_department = await fetch_all(
        ctx.conn,
        f"""
        select coalesce(d.name, 'Whole company') as name,
          count(*) filter (where {within("t.created_at")}) as tasks_created,
          count(*) filter (where {within("t.completed_at")}) as tasks_completed
        from app.tasks t left join app.departments d on d.id = t.department_id
        where t.tenant_id = %(tenant)s and t.daily_report_id is null
          and ({within("t.created_at")} or {within("t.completed_at")})
        group by d.id, d.name order by lower(coalesce(d.name, 'Whole company'))
        """,  # noqa: S608
        params,
    )
    return ActivityData.model_validate({**(totals or {}), "departments": by_department})


_SUMMARY = """
    select r.id, r.kind, r.period_start, r.period_end, r.timezone, r.created_at, r.data,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as created_by_name
    from app.reports r left join app.users u on u.id = r.created_by
    where r.tenant_id = %(tenant)s
"""


async def list_reports(ctx: WorkspaceContext, paging: PageParams) -> Page[ReportSummary]:
    return await paginate(
        ctx.conn,
        ReportSummary,
        _SUMMARY,
        {"tenant": ctx.tenant_id},
        order="created_at desc, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, report_id: UUID) -> Report:
    row = await fetch_one(
        ctx.conn, _SUMMARY + " and r.id = %(id)s", {"tenant": ctx.tenant_id, "id": report_id}
    )
    if row is None:
        raise AppError(404, "report_not_found", "Report not found.")
    return Report.model_validate(row)


async def create(ctx: WorkspaceContext, body: CreateReport) -> Report:
    """Saved as a snapshot, so a report never changes after people have read it."""
    settings = await fetch_one(
        ctx.conn,
        "select timezone from app.company_settings where tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert settings is not None  # noqa: S101 - created together with the company
    data = await _activity(ctx, body.period_start, body.period_end, settings["timezone"])
    row = await fetch_one(
        ctx.conn,
        "insert into app.reports"
        " (tenant_id, kind, period_start, period_end, timezone, data, created_by)"
        " values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (
            ctx.tenant_id,
            body.kind,
            body.period_start,
            body.period_end,
            settings["timezone"],
            Jsonb(data.model_dump(mode="json")),
            ctx.user_id,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "report.created",
        target_type="report",
        target_id=row["id"],
        target_label=f"Company activity, {body.period_start} to {body.period_end}",
    )
    return await get(ctx, row["id"])
