"""The days, their reports and what the CEO does with them.

A submitted report never changes; the database refuses it. They are for the person they were
written for and for roles that see all AI work. A role limited to a department sees only that
department's."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.daily import checks
from imboni.modules.daily.executive import Executive, priority, ranked, score
from imboni.modules.daily.facts import TITLES, Fact, Facts, Group
from imboni.modules.daily.writing import Briefing, ReportBody, WeeklyBody
from imboni.modules.tasks import service as tasks
from imboni.modules.workforce import departments

Kind = Literal["department", "internal", "briefing"]
Status = Literal["waiting", "writing", "submitted", "missing"]
Period = Literal["day", "week"]


class ReportLine(BaseModel):
    """One report of a day, or the place where it should be."""

    id: UUID
    kind: Kind
    department_id: UUID | None
    department_name: str
    agent_id: UUID | None
    agent_name: str
    portrait_id: UUID | None
    status: Status
    # Submitted, but after the time for it.
    late: bool
    # Why it is missing.
    problem: str
    headline: str
    high_concerns: int
    decisions: int
    recommendations_waiting: int
    inconsistencies: list[str] = []
    submitted_at: datetime | None
    reviewed_at: datetime | None


class Day(BaseModel):
    id: UUID
    report_date: date
    timezone: str
    recipient_name: str
    opens_at: datetime
    closes_at: datetime
    closed_at: datetime | None
    expected: int
    submitted: int
    late: int
    missing: int


class BriefingLink(BaseModel):
    report_id: UUID
    department_name: str


class DayView(Day):
    reports: list[ReportLine]
    # The Chief of Staff's. None if this person sees one department only, or it isn't there yet.
    briefing: Briefing | None
    briefing_by: str
    briefing_status: Status | None
    briefing_problem: str
    briefing_simulated: bool
    # What the references in the briefing stand for.
    briefing_refs: dict[str, BriefingLink]


class DecideRecommendation(BaseModel):
    decision: Literal["approved", "rejected"]
    note: Annotated[str, text(1000)] = ""
    # With a yes: give the work to the AI employee that recommended it.
    make_task: bool = False
    due_on: date | None = None

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if self.decision == "rejected" and self.make_task:
            raise ValueError("Only an approved recommendation can become a task")
        return self


class RecommendationView(BaseModel):
    id: UUID
    text: str
    why: str
    refs: list[str]
    status: Literal["waiting", "approved", "rejected"]
    note: str
    decided_by_name: str | None
    decided_at: datetime | None
    task_id: UUID | None


class CitedPassage(BaseModel):
    ref: str
    document_id: UUID
    document: str
    place: str


class DailyReport(ReportLine):
    """A department's report on a day or a week."""

    period: Period
    # Of a week: its Sunday.
    report_date: date
    round_id: UUID
    timezone: str
    recipient_name: str
    closes_at: datetime
    body: WeeklyBody | None
    facts: Facts | None
    group_titles: dict[Group, str]
    sources: list[CitedPassage]
    recommendations: list[RecommendationView]
    # The stand-in for tests wrote it, not a real AI model.
    simulated: bool
    execution_id: UUID | None
    # Its conversation: questions about the report are asked there.
    task_id: UUID | None
    reviewed_by_name: str | None
    can_decide: bool
    # A missing report can be asked for again.
    can_ask_again: bool
    previous_id: UUID | None
    next_id: UUID | None


class TrendDay(BaseModel):
    day: date
    submitted: int
    missing: int
    completed: int
    overdue: int
    high_concerns: int


_NAME = "coalesce(nullif({0}.full_name, ''), {0}.email, 'Former member')"
_MINE = "(r.requested_for = %(user)s or %(reads)s)"
_SEEN = (
    f"d.tenant_id = %(tenant)s and {_MINE}"
    " and (not %(scoped)s or d.department_id = %(my_department)s)"
)


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "reads": ctx.can(Permission.REPORTS_READ) and ctx.can(Permission.EXECUTIONS_READ),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


_DAY = f"""
    select r.id, r.report_date, r.timezone, r.opens_at, r.closes_at, r.closed_at,
      {_NAME.format("u")} as recipient_name, n.*
    from app.report_rounds r left join app.users u on u.id = r.requested_for
      cross join lateral (select count(*) as expected,
          count(*) filter (where d.status = 'submitted') as submitted,
          count(*) filter (where d.submitted_at > r.closes_at) as late,
          count(*) filter (where d.status = 'missing') as missing
        from app.daily_reports d where d.round_id = r.id and d.kind = 'department' and {_SEEN}) n
    where r.tenant_id = %(tenant)s and r.period = 'day' and {_MINE}
"""  # noqa: S608 - constants of this file
_LINE = f"""
    select d.id, d.kind, d.department_id, d.department_name, d.agent_id, d.agent_name,
      a.portrait_id, d.status, coalesce(d.submitted_at > r.closes_at, false) as late, d.problem,
      coalesce(d.body ->> 'headline', '') as headline, d.submitted_at, d.reviewed_at,
      case when d.kind = 'briefing' or d.body is null then 0 else
        (select count(*) from jsonb_array_elements((d.body -> 'problems') || (d.body -> 'risks')) c
          where c ->> 'severity' = 'high') end as high_concerns,
      case when d.body is null then 0 else jsonb_array_length(d.body -> 'decisions') end
        as decisions,
      (select count(*) from app.report_recommendations x where x.report_id = d.id
        and x.status = 'waiting') as recommendations_waiting,
      d.body, d.facts, d.sources, d.execution_id, d.task_id, d.reviewed_by, d.round_id,
      r.period, r.report_date, r.timezone, r.opens_at, r.closes_at, r.requested_for
    from app.daily_reports d join app.report_rounds r on r.id = d.round_id
      left join app.agents a on a.id = d.agent_id
    where {_SEEN}
"""  # noqa: S608
_SIMULATED = (
    "select exists (select from app.ai_requests where tenant_id = %s and execution_id = %s"
    " and simulated) as yes"
)


async def days(ctx: WorkspaceContext, paging: PageParams) -> Page[Day]:
    return await paginate(
        ctx.conn, Day, _DAY, _params(ctx), order="report_date desc", paging=paging
    )


async def day(ctx: WorkspaceContext, on: date | None) -> DayView | None:
    """The reports of one date, or the newest ones. None if there are none yet."""
    row = await fetch_one(
        ctx.conn,
        _DAY + " and (%(on)s::date is null or r.report_date = %(on)s)"
        " order by r.report_date desc limit 1",
        {**_params(ctx), "on": on},
    )
    if row is None:
        if on is not None:
            raise AppError(404, "report_not_found", "There are no reports for this day.")
        return None
    rows = await of_round(ctx, row["id"])
    written = [
        (r["id"], r["department_name"], Facts(**r["facts"]), ReportBody(**r["body"]))
        for r in rows
        if r["kind"] == "department" and r["status"] == "submitted"
    ]
    found = await checks.compare(ctx, written)
    lines = [
        ReportLine.model_validate({**r, "inconsistencies": found.get(r["id"], [])})
        for r in rows
        if r["kind"] != "briefing"
    ]
    chief = next((r for r in rows if r["kind"] == "briefing"), None)
    refs = {}
    if chief and chief["facts"]:
        refs = {
            f.ref: BriefingLink(report_id=UUID(f.id), department_name=f.label)
            for f in Facts(**chief["facts"]).of("reports")
        }
    return DayView.model_validate(
        {
            **row,
            "reports": lines,
            "briefing": chief and chief["body"],
            "briefing_by": chief["agent_name"] if chief else "",
            "briefing_status": chief and chief["status"],
            "briefing_problem": chief["problem"] if chief else "",
            "briefing_simulated": bool(chief and await simulated(ctx, chief["execution_id"])),
            "briefing_refs": refs,
        }
    )


async def of_round(ctx: WorkspaceContext, round_id: UUID) -> list[dict[str, Any]]:
    """What this person may see of a day or a week."""
    rows = await fetch_all(
        ctx.conn,
        _LINE + " and d.round_id = %(round)s order by d.kind, lower(d.department_name)",
        {**_params(ctx), "round": round_id},
    )
    return [dict(row) for row in rows]


async def simulated(ctx: WorkspaceContext, execution_id: UUID | None) -> bool:
    row = await fetch_one(ctx.conn, _SIMULATED, (ctx.tenant_id, execution_id))
    return bool(row and row["yes"])


async def _row(ctx: WorkspaceContext, report_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        _LINE + " and d.kind <> 'briefing' and d.id = %(id)s",
        {**_params(ctx), "id": report_id},
    )
    if row is None:
        raise AppError(404, "report_not_found", "Report not found.")
    return dict(row)


def _decides(ctx: WorkspaceContext, row: dict[str, Any]) -> bool:
    """The person the reports are for, or an owner."""
    return ctx.is_owner or row["requested_for"] == ctx.user_id


async def get(ctx: WorkspaceContext, report_id: UUID) -> DailyReport:
    row = await _row(ctx, report_id)
    people = await fetch_one(
        ctx.conn,
        f"select (select {_NAME.format('u')} from app.users u where u.id = %s) as reviewed_by_name,"  # noqa: S608
        f" (select {_NAME.format('u')} from app.users u where u.id = %s) as recipient_name",
        (row["reviewed_by"], row["requested_for"]),
    )
    around = await fetch_one(
        ctx.conn,
        f"""
        with near as (select d.id, (r.report_date, not r.early) as place from app.daily_reports d
          join app.report_rounds r on r.id = d.round_id
          where {_SEEN} and d.kind = %(kind)s and d.department_id = %(department)s
            and r.period = %(period)s),
        this as (select place from near where id = %(id)s)
        select (select id from near where place < (select place from this)
            order by place desc limit 1) as previous_id,
          (select id from near where place > (select place from this)
            order by place limit 1) as next_id
        """,  # noqa: S608
        {
            **_params(ctx),
            "kind": row["kind"],
            "department": row["department_id"],
            "period": row["period"],
            "id": report_id,
        },
    )
    recommendations = await fetch_all(
        ctx.conn,
        f"""select x.id, x.body as text, x.reason as why, x.refs, x.status, x.note, x.decided_at,
              x.task_id, case when x.decided_by is not null then {_NAME.format("u")} end
              as decided_by_name
            from app.report_recommendations x left join app.users u on u.id = x.decided_by
            where x.tenant_id = %s and x.report_id = %s order by x.position""",  # noqa: S608
        (ctx.tenant_id, report_id),
    )
    said: list[str] = []
    if row["body"] and row["kind"] == "department":
        one = (row["id"], row["department_name"], Facts(**row["facts"]), ReportBody(**row["body"]))
        said = (await checks.compare(ctx, [one]))[row["id"]]
    return DailyReport.model_validate(
        {
            **row,
            **(people or {}),
            **(around or {}),
            "inconsistencies": said,
            "recommendations": recommendations,
            "group_titles": TITLES,
            "simulated": await simulated(ctx, row["execution_id"]),
            "can_decide": _decides(ctx, row),
            "can_ask_again": row["status"] == "missing"
            and row["kind"] == "department"
            and row["agent_id"] is not None
            and row["requested_for"] == ctx.user_id
            and ctx.can(Permission.EXECUTIONS_START),
        }
    )


async def mark_read(ctx: WorkspaceContext, report_id: UUID) -> DailyReport:
    """The CEO has seen it."""
    ctx = await lock_workspace(ctx)
    row = await _row(ctx, report_id)
    if not _decides(ctx, row):
        raise not_allowed("Only the person the reports are for, or an owner, can do this.")
    if row["status"] != "submitted":
        raise AppError(409, "nothing_to_read", "This report hasn't been submitted.")
    if row["reviewed_at"] is None:
        await ctx.conn.execute(
            "update app.daily_reports set reviewed_by = %s, reviewed_at = now()"
            " where id = %s and tenant_id = %s",
            (ctx.user_id, report_id, ctx.tenant_id),
        )
        await _note(ctx, "daily_report.reviewed", row)
    return await get(ctx, report_id)


async def decide(
    ctx: WorkspaceContext, recommendation_id: UUID, body: DecideRecommendation
) -> DailyReport:
    """Agrees or not. A yes carries nothing out: the work it leads to asks for its own approvals."""
    ctx = await lock_workspace(ctx)
    found = await fetch_one(
        ctx.conn,
        "select report_id, body, reason, status from app.report_recommendations"
        # Those of the executive report are decided on its own page.
        " where id = %s and tenant_id = %s and details is null for update",
        (recommendation_id, ctx.tenant_id),
    )
    if found is None:
        raise AppError(404, "recommendation_not_found", "Recommendation not found.")
    row = await _row(ctx, found["report_id"])
    if not _decides(ctx, row):
        raise not_allowed("Only the person the reports are for, or an owner, can decide.")
    if found["status"] != "waiting":
        raise AppError(409, "already_decided", "This has been decided already.")
    task_id = None
    if body.make_task:
        ctx.require(Permission.TASKS_CREATE)
        words = found["body"]
        task = await tasks.create(
            ctx,
            tasks.SaveTask(
                title=words if len(words) <= 200 else f"{words[:199]}…",
                description=f"{words}\n\nWhy: {found['reason']}\n\nApproved from the daily report"
                f" of {row['department_name']}, {row['report_date']}."
                + (f"\n{body.note}" if body.note else ""),
                due_on=body.due_on,
                department_id=row["department_id"],
                assignee_agent_id=row["agent_id"],
            ),
        )
        task_id = task.id
    await ctx.conn.execute(
        "update app.report_recommendations set status = %s, note = %s, decided_by = %s,"
        " decided_at = now(), task_id = %s where id = %s and tenant_id = %s",
        (body.decision, body.note, ctx.user_id, task_id, recommendation_id, ctx.tenant_id),
    )
    await _note(
        ctx,
        f"recommendation.{body.decision}",
        row,
        {"recommendation": found["body"][:300], "task": bool(task_id)},
    )
    return await get(ctx, found["report_id"])


async def _note(
    ctx: WorkspaceContext, action: str, row: dict[str, Any], details: dict[str, Any] | None = None
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="daily_report",
        target_id=row["id"],
        target_label=label(
            row["kind"], row["department_name"], row["report_date"], row.get("period", "day")
        ),
        details=details,
    )


def label(kind: Kind, department: str, on: date, period: Period = "day") -> str:
    week = period == "week"
    name = {
        "department": f"{'Weekly' if week else 'Daily'} report of {department}",
        "internal": f"Internal {'weekly ' if week else ''}security report for {department}",
        "briefing": "Weekly Executive Report" if week else "Daily briefing",
    }[kind]
    return f"{name}, {'week to ' if week else ''}{on}"[:200]


async def trend(ctx: WorkspaceContext, department_id: UUID | None, number: int) -> list[TrendDay]:
    """The last days with reports, oldest first, with the figures the reports were written on."""
    rows = await fetch_all(
        ctx.conn,
        f"""
        select * from (
          select r.report_date as day,
            count(*) filter (where d.status = 'submitted') as submitted,
            count(*) filter (where d.status = 'missing') as missing,
            coalesce(sum((d.facts -> 'counts' ->> 'completed')::int), 0) as completed,
            coalesce(sum((d.facts ->> 'overdue')::int), 0) as overdue,
            coalesce(sum((select count(*) from jsonb_array_elements(
              coalesce(d.body -> 'problems', '[]') || coalesce(d.body -> 'risks', '[]')) c
              where c ->> 'severity' = 'high')), 0) as high_concerns
          from app.daily_reports d join app.report_rounds r on r.id = d.round_id
          where {_SEEN} and d.kind = 'department' and r.period = 'day'
            and (%(department)s::uuid is null or d.department_id = %(department)s)
          group by r.report_date order by r.report_date desc limit %(number)s) x
        order by day
        """,  # noqa: S608
        {**_params(ctx), "department": department_id, "number": number},
    )
    return [TrendDay.model_validate(row) for row in rows]


async def history(
    ctx: WorkspaceContext, department_id: UUID, period: Period, paging: PageParams
) -> Page["PastReport"]:
    await departments.get(ctx, department_id)  # not found, also for another company's
    return await paginate(
        ctx.conn,
        PastReport,
        _LINE + " and d.kind = 'department' and d.department_id = %(department)s"
        " and r.period = %(period)s",
        {**_params(ctx), "department": department_id, "period": period},
        order="report_date desc",
        paging=paging,
    )


class PastReport(ReportLine):
    report_date: date


# For the engine ----------------------------------------------------------------------------------


async def of_run(ctx: WorkspaceContext, execution_id: UUID) -> dict[str, Any] | None:
    """The report that this piece of work writes."""
    row = await fetch_one(
        ctx.conn,
        "select d.*, r.period, r.report_date, r.timezone from app.daily_reports d"
        " join app.report_rounds r on r.id = d.round_id"
        " where d.tenant_id = %s and d.execution_id = %s",
        (ctx.tenant_id, execution_id),
    )
    return dict(row) if row else None


async def of_task(ctx: WorkspaceContext, task_id: UUID) -> dict[str, Any] | None:
    """The report that a question is about."""
    row = await fetch_one(
        ctx.conn,
        "select d.*, r.period, r.report_date from app.tasks t join app.daily_reports d"
        " on d.id = t.daily_report_id join app.report_rounds r on r.id = d.round_id"
        " where t.tenant_id = %s and t.id = %s and d.status = 'submitted'",
        (ctx.tenant_id, task_id),
    )
    return dict(row) if row else None


async def submit(
    ctx: WorkspaceContext,
    report: dict[str, Any],
    body: ReportBody | Briefing | Executive,
    sources: list[dict[str, Any]],
) -> None:
    await ctx.conn.execute(
        "update app.daily_reports set status = 'submitted', body = %s, sources = %s, problem = '',"
        " submitted_at = now() where id = %s and tenant_id = %s",
        (Jsonb(body.model_dump(mode="json")), Jsonb(sources), report["id"], ctx.tenant_id),
    )
    if isinstance(body, Executive):
        await _keep_proposals(ctx, report, body)
    elif isinstance(body, WeeklyBody):
        await _keep_follow_up(ctx, report, body)
    elif isinstance(body, ReportBody) and report["kind"] == "department":
        for n, one in enumerate(body.recommendations, 1):
            await ctx.conn.execute(
                "insert into app.report_recommendations (tenant_id, report_id, position, body,"
                " reason, refs) values (%s, %s, %s, %s, %s, %s)",
                (ctx.tenant_id, report["id"], n, one.text, one.why, Jsonb(one.refs)),
            )
    await _note(ctx, "daily_report.submitted", report)


async def _keep_proposals(ctx: WorkspaceContext, report: dict[str, Any], body: Executive) -> None:
    """In the order of their weight, with the department that would do each."""
    named = {
        f.ref: f.id for f in Facts(**report["facts"]).items if f.group in ("reports", "absent")
    }
    for n, one in enumerate(ranked(body.recommendations), 1):
        details = {
            **one.model_dump(mode="json", exclude={"action", "reason", "refs", "department"}),
            "score": score(one),
            "priority": priority(one),
        }
        await ctx.conn.execute(
            "insert into app.report_recommendations (tenant_id, report_id, position, body, reason,"
            " refs, details, department_id, department_name) select %s, %s, %s, %s, %s, %s, %s,"
            " d.department_id, d.department_name from app.daily_reports d"
            " where d.id = %s and d.tenant_id = %s",
            (
                ctx.tenant_id,
                report["id"],
                n,
                one.action,
                one.reason,
                Jsonb(one.refs),
                Jsonb(details),
                named[one.department],
                ctx.tenant_id,
            ),
        )


async def _keep_follow_up(ctx: WorkspaceContext, report: dict[str, Any], body: WeeklyBody) -> None:
    """What the department says, next to what the records say about the same decision."""
    for fact in Facts(**report["facts"]).of("followups"):
        said = "\n".join(line.text for line in body.follow_up if fact.ref in line.refs)
        await ctx.conn.execute(
            "insert into app.recommendation_updates (tenant_id, recommendation_id, report_id,"
            " state, body) values (%s, %s, %s, %s, %s)",
            (ctx.tenant_id, fact.id, report["id"], fact.state, said[:3000]),
        )


def as_fact(row: dict[str, Any], number: int) -> Fact:
    """A department's report, for the Chief of Staff's briefing."""
    body = ReportBody(**row["body"])
    parts = [body.headline, body.summary]
    for name in ("problems", "risks"):
        parts += [f"{name[:-1].title()} ({c.severity}): {c.text}" for c in getattr(body, name)]
    parts += [f"Decision: {line.text}" for line in body.decisions]
    parts += [f"Recommends: {r.text}" for r in body.recommendations]
    if body.security:
        parts += [f"Security: {line.text}" for line in body.security]
    return Fact(
        ref=f"T{number}",
        group="reports",
        type="daily_report",
        id=str(row["id"]),
        label=row["department_name"],
        detail="\n".join(parts)[:6000],
        done=True,
    )
