"""The weeks: when they are due, the executive report with its fixed sections, and what became of
the CEO's decisions.

A week is a round like a day. The department reports are read through daily/reports.py."""

from datetime import date, datetime, time
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.daily import checks, reports
from imboni.modules.daily.executive import Executive, Priority, Rating
from imboni.modules.daily.facts import Fact, Facts
from imboni.modules.daily.reports import ReportLine, Status
from imboni.modules.daily.writing import Concern, Line, Link, WeeklyBody
from imboni.modules.tasks import projects
from imboni.modules.tasks import service as tasks

# When ------------------------------------------------------------------------------------------


class SaveWeeklySettings(BaseModel):
    enabled: bool
    # 7: Sunday, with what is known by then. 1: the Monday after, with the whole Sunday.
    weekday: Literal[7, 1]
    report_time: time
    consolidate_time: time
    deliver_time: time

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        minutes = [
            t.hour * 60 + t.minute
            for t in (self.report_time, self.consolidate_time, self.deliver_time)
        ]
        if minutes[1] - minutes[0] < 15 or minutes[2] - minutes[1] < 15:
            raise ValueError("Leave at least 15 minutes between the three times")
        return self


class WeeklySettings(SaveWeeklySettings):
    timezone: str
    recipient_name: str
    # The Sunday of the next week that is reported on, and when that starts.
    next_date: date | None
    next_at: datetime | None
    # The Sunday of the week this person can ask for right now. None: nothing to ask for.
    ask_for: date | None
    # That week isn't over, so its usual report still follows.
    ask_is_early: bool


async def get_settings(ctx: WorkspaceContext) -> WeeklySettings:
    row = await fetch_one(
        ctx.conn,
        """
        select s.*, c.timezone, coalesce(nullif(u.full_name, ''), u.email, '') as recipient_name,
          n.sunday as next_date, n.at as next_at,
          case when (%(owner)s or u.id = %(user)s) and not exists (select from app.report_rounds r
            where r.tenant_id = s.tenant_id and r.period = 'week' and r.report_date = w.sunday)
            then w.sunday end as ask_for,
          now() < (w.sunday + case s.weekday when 7 then 0 else 1 end + s.report_time)
            at time zone c.timezone as ask_is_early
        from app.weekly_report_settings s
          join app.company_settings c on c.tenant_id = s.tenant_id
          left join app.users u on u.id = app.report_recipient(s.tenant_id)
          cross join lateral (select t.day + 7 - extract(isodow from t.day)::int as sunday
            from (select (now() at time zone c.timezone)::date as day) t) w
          left join lateral (
            select x.sunday, x.at from (select d::date as sunday, (d::date
                + case s.weekday when 7 then 0 else 1 end + s.report_time) at time zone c.timezone
                as at
              from generate_series(w.sunday - 7, w.sunday + 7, interval '7 days') d) x
            where s.enabled and x.at > now()
            order by x.at limit 1) n on true
        where s.tenant_id = %(tenant)s
        """,
        {"tenant": ctx.tenant_id, "owner": ctx.is_owner, "user": ctx.user_id},
    )
    return WeeklySettings.model_validate(row)


async def save_settings(ctx: WorkspaceContext, body: SaveWeeklySettings) -> WeeklySettings:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await get_settings(ctx)
    await ctx.conn.execute(
        "update app.weekly_report_settings set enabled = %(enabled)s, weekday = %(weekday)s,"
        " report_time = %(report_time)s, consolidate_time = %(consolidate_time)s,"
        " deliver_time = %(deliver_time)s,"
        # Another time must not ask for a week that has already passed.
        " counts_from = case when (enabled, weekday, report_time) is distinct from"
        " (%(enabled)s, %(weekday)s::smallint, %(report_time)s) then now() else counts_from end"
        " where tenant_id = %(tenant)s",
        {**body.model_dump(), "tenant": ctx.tenant_id},
    )
    after = await get_settings(ctx)
    if changes := audit.changes(before, after, tuple(SaveWeeklySettings.model_fields)):
        await audit.record(
            ctx,
            "daily_settings.updated",
            target_type="daily_settings",
            target_id=ctx.tenant_id,
            target_label="Weekly reports",
            details=changes,
        )
    return after


# What became of a decision ---------------------------------------------------------------------

State = Literal[
    "waiting", "analysis", "agreed", "working", "overdue", "done", "stopped", "rejected"
]
ENDED: tuple[State, ...] = ("done", "stopped", "rejected")
# From the records alone. Needs x, the recommendation.
FOLLOWED = """
  left join app.tasks t on t.id = x.task_id
  left join app.projects p on p.id = x.project_id
  left join app.tasks n on n.id = x.analysis_task_id
  cross join lateral (select coalesce(p.due_on, t.due_on, x.due_on) as due_on) du
  cross join lateral (select count(*) filter (where k.status <> 'cancelled') as tasks,
      count(*) filter (where k.status = 'done') as tasks_done
    from app.tasks k where k.tenant_id = x.tenant_id and k.project_id = x.project_id) pt
  cross join lateral (select case
      when x.status in ('waiting', 'analysis', 'rejected') then x.status
      when x.finished_at is not null or p.status = 'completed'
        or (p.id is null and t.status = 'done') then 'done'
      when p.status = 'archived' or (p.id is null and t.status = 'cancelled') then 'stopped'
      when du.due_on < (now() at time zone c.timezone)::date then 'overdue'
      when p.id is null and t.id is null then 'agreed' else 'working' end as state) st
"""


async def followups(
    ctx: WorkspaceContext, department_id: UUID, until: datetime
) -> list[dict[str, Any]]:
    """Decisions that this department has to report on: all that were made, until their end has
    been reported once."""
    rows = await fetch_all(
        ctx.conn,
        f"""
        select x.id, x.body, x.note, x.decided_at, x.finished_note, st.state, du.due_on,
          t.title as task, t.status as task_status, p.name as project, pt.tasks, pt.tasks_done,
          n.status as analysis_status, e.summary
        from app.report_recommendations x
          join app.company_settings c on c.tenant_id = x.tenant_id {FOLLOWED}
          left join lateral (select e.result ->> 'summary' as summary from app.executions e
            where e.tenant_id = x.tenant_id and e.parent_id is null and e.status = 'succeeded'
              and e.task_id = case x.status when 'analysis' then x.analysis_task_id
                else x.task_id end
            order by e.finished_at desc limit 1) e on true
        where x.tenant_id = %(tenant)s and x.details is not null and x.status <> 'waiting'
          and x.department_id = %(department)s and x.decided_at < %(until)s
          and not exists (select from app.recommendation_updates d
            where d.recommendation_id = x.id and d.state = any(%(ended)s))
        order by x.decided_at, x.position limit 30
        """,  # noqa: S608 - constants of this file
        {
            "tenant": ctx.tenant_id,
            "department": department_id,
            "until": until,
            "ended": list(ENDED),
        },
    )
    return [
        {
            "type": "recommendation",
            "id": row["id"],
            "label": row["body"],
            "detail": _so_far(row),
            "state": row["state"],
            "done": row["state"] == "done",
            "flag": "overdue" if row["state"] == "overdue" else "",
        }
        for row in rows
    ]


_DECIDED = {
    "rejected": "The CEO said no",
    "analysis": "The CEO asked for more analysis",
    "agreed": "Approved, but no task or project was started",
    "working": "Approved, and the work goes on",
    "overdue": "Approved, and overdue",
    "done": "Approved and done",
    "stopped": "Approved, but the work was stopped",
}


def _so_far(row: dict[str, Any]) -> str:
    parts = [f"{_DECIDED[row['state']]} (decided {row['decided_at']:%Y-%m-%d})"]
    if row["note"]:
        parts.append(f"Note: {row['note']}")
    if row["due_on"]:
        parts.append(f"Due on {row['due_on']}")
    if row["project"]:
        parts.append(f"Project {row['project']}: {row['tasks_done']} of {row['tasks']} tasks done")
    elif row["task"]:
        parts.append(f"Its task is {row['task_status'].replace('_', ' ')}")
    if row["state"] == "analysis" and row["analysis_status"]:
        parts.append(f"The analysis is {row['analysis_status'].replace('_', ' ')}")
    if row["finished_note"]:
        parts.append(f"Closed with: {row['finished_note']}")
    if row["summary"]:
        # What the AI employee said about its own work. Nobody has checked it.
        parts.append(f"In its own words, not checked: {row['summary'][:600]}")
    return ". ".join(parts)


# What the executive report is written on ---------------------------------------------------------


async def dailies(ctx: WorkspaceContext, department_id: UUID, sunday: date) -> list[dict[str, Any]]:
    """The department's daily reports of the week."""
    rows = await fetch_all(
        ctx.conn,
        "select 'daily_report' as type, d.id, 'Daily report of ' || r.report_date as label,"
        " case when d.status = 'submitted' then 'It said: ' || (d.body ->> 'headline') || '. '"
        "   || left(d.body ->> 'summary', 600) else 'Missing. ' || d.problem end as detail,"
        # Written by an AI employee. The records behind it are facts of their own.
        " case when d.status = 'submitted' then 'unverified' else 'missing' end as status"
        " from app.daily_reports d join app.report_rounds r on r.id = d.round_id"
        " where d.tenant_id = %(tenant)s and d.department_id = %(department)s"
        " and d.kind = 'department' and r.period = 'day'"
        " and r.report_date between %(sunday)s::date - 6 and %(sunday)s order by r.report_date",
        {"tenant": ctx.tenant_id, "department": department_id, "sunday": sunday},
    )
    return [dict(row) for row in rows]


def add_report(facts: Facts, row: dict[str, Any], number: int) -> None:
    """A department's weekly report, with the evidence it cites. T1 is the report, T1.C2 the
    fact C2 in it, T1.Q1 its first recommendation."""
    ref, body = f"T{number}", WeeklyBody(**row["body"])
    own = {f.ref: f for f in Facts(**row["facts"]).items}
    sources = {s["ref"]: s for s in row["sources"]}
    cited: dict[str, Fact] = {}

    def write(title: str, line: Any, extra: str = "") -> str:
        refs = []
        for r in line.refs:
            name = f"{ref}.{r}"
            if r in own:
                cited[name] = own[r].model_copy(update={"ref": name, "group": "evidence"})
            elif r in sources:
                place = f"{sources[r]['document']}, {sources[r]['place']}".strip(", ")
                cited[name] = Fact(
                    ref=name,
                    group="evidence",
                    type="document",
                    id=str(sources[r]["document_id"]),
                    label=place[:300],
                )
            refs.append(f"{name}: {cited[name].status}" if name in cited else name)
        return f"- {title}{extra}: {line.text} [{'; '.join(refs) or 'no evidence'}]"

    parts = [body.headline, body.summary]
    for name in WeeklyBody.model_fields:
        if name in ("headline", "summary", "recommendations"):
            continue
        for line in getattr(body, name):
            extra = f" ({line.severity})" if isinstance(line, Concern) else f" ({line.label})"
            parts.append(write(name.replace("_", " "), line, extra))
    for n, one in enumerate(body.recommendations, 1):
        parts.append(write(f"recommends, {ref}.Q{n}", one, f", because {one.why}"))
        cited[f"{ref}.Q{n}"] = Fact(
            ref=f"{ref}.Q{n}",
            group="evidence",
            type="daily_report",
            id=str(row["id"]),
            label=one.text[:300],
            detail=one.why,
            status="unverified",
        )
    detail = "\n".join(parts)
    if len(detail) > 9000:
        detail = detail[:9000] + "\n(cut: the report is longer)"
    facts.items.append(
        Fact(
            ref=ref,
            group="reports",
            type="daily_report",
            id=str(row["id"]),
            label=row["department_name"],
            detail=detail,
            # Its judgement is the AI's. What proves it has references of its own.
            status="unverified",
        )
    )
    facts.items += cited.values()
    facts.counts["reports"] = facts.counts.get("reports", 0) + 1


async def add_company(ctx: WorkspaceContext, facts: Facts, kpi_states: dict[str, int]) -> None:
    """Counted for the whole company, also where a department's report is missing."""
    row = await fetch_one(
        ctx.conn,
        """
        with w as (select %(since)s::timestamptz as since, %(until)s::timestamptz as until),
        t as (select * from app.tasks where tenant_id = %(tenant)s and daily_report_id is null)
        select
          (select count(*) from t, w where t.status = 'done' and t.completed_at >= w.since
            and t.completed_at < w.until) as completed,
          (select count(*) from t, w where t.status = 'done'
            and t.completed_at >= w.since - interval '7 days' and t.completed_at < w.since)
            as completed_before,
          (select count(*) from t, w where t.created_at >= w.since and t.created_at < w.until)
            as created,
          (select count(*) from t where t.status in ('open', 'in_progress', 'blocked', 'in_review'))
            as open,
          (select count(*) from t, w where t.status in ('open', 'in_progress', 'blocked',
            'in_review') and t.due_on < (w.until at time zone %(tz)s)::date) as overdue,
          (select count(*) from app.executions e, w where e.tenant_id = %(tenant)s
            and e.parent_id is null and e.status = 'failed' and e.finished_at >= w.since
            and e.finished_at < w.until) as failed,
          (select count(*) from app.information_requests q where q.tenant_id = %(tenant)s
            and q.closed_at is null) as requests,
          (select count(*) from app.information_requests q where q.tenant_id = %(tenant)s
            and q.closed_at is null and q.status = 'overdue') as requests_late
        """,
        {
            "tenant": ctx.tenant_id,
            "since": facts.since,
            "until": facts.until,
            "tz": facts.timezone,
        },
    )
    assert row is not None  # noqa: S101 - scalar subqueries always give a row
    lines: list[tuple[str, str, str]] = [
        ("Tasks completed", str(row["completed"]), f"{row['completed_before']} in the week before"),
        ("Tasks created", str(row["created"]), ""),
        ("Tasks open", str(row["open"]), f"{row['overdue']} overdue"),
        ("Work by AI employees that failed", str(row["failed"]), ""),
        ("Open requests for information", str(row["requests"]), f"{row['requests_late']} overdue"),
        (
            "KPIs on target",
            str(kpi_states.get("on_target", 0)),
            f"{kpi_states.get('off_target', 0)} off target,"
            f" {kpi_states.get('no_data', 0)} without data",
        ),
    ]
    facts.add(
        "company",
        [
            {"type": "company", "id": "company", "label": f"{name}: {value}", "detail": more}
            for name, value, more in lines
        ],
    )


async def add_waiting(ctx: WorkspaceContext, facts: Facts) -> None:
    """What the CEO hasn't answered yet, and what the company wants to reach."""
    goals = await fetch_all(
        ctx.conn,
        "select 'objective' as type, id, title as label, 'Priority: ' || priority"
        " || coalesce(', due on ' || due_on, '') || coalesce('. ' || nullif(details, ''), '')"
        " as detail from app.company_objectives where tenant_id = %s and status = 'active'"
        " order by array_position(array['high', 'normal', 'low'], priority), created_at",
        (ctx.tenant_id,),
    )
    facts.add("objectives", goals)
    if ctx.can(Permission.APPROVALS_READ):
        approvals = await fetch_all(
            ctx.conn,
            "select 'approval' as type, a.id, a.title as label, 'Risk: ' || a.risk"
            " || ', waiting since ' || a.created_at::date as detail from app.approvals a"
            " where a.tenant_id = %s and a.status = 'pending' order by a.created_at",
            (ctx.tenant_id,),
        )
        facts.add("approvals", approvals)
    else:
        facts.gaps.append("Approvals: the person this report is for may not see them.")
    # Earlier executive reports' own, and the daily ones of this week.
    waiting = await fetch_all(
        ctx.conn,
        "select case when x.details is null then 'daily_report' else 'recommendation' end as type,"
        " case when x.details is null then d.id else x.id end as id, x.body as label,"
        " 'From ' || coalesce(nullif(x.department_name, ''), d.department_name) || ', report of '"
        " || r.report_date || case when x.status = 'analysis' then '. The CEO asked for more"
        " analysis' else '' end as detail from app.report_recommendations x"
        " join app.daily_reports d on d.id = x.report_id join app.report_rounds r"
        " on r.id = d.round_id where x.tenant_id = %s and x.status in ('waiting', 'analysis')"
        " and (x.details is not null or d.submitted_at >= %s) order by x.created_at desc",
        (ctx.tenant_id, facts.since),
    )
    facts.add("pending", waiting)


# The executive report ----------------------------------------------------------------------------

# The sections between the company's performance and the open issues, always in this order.
SECTIONS = {
    "finance": "Finance and accounting",
    "hr": "HR and personnel",
    "sales": "Sales and business development",
    "marketing": "Marketing and communications",
    "customer_service": "Customer service",
    "operations": "Operations",
    "projects": "Project management",
    "supply_chain": "Supply chain and procurement",
    "administration": "Administration",
    "it": "IT and cybersecurity",
    "legal": "Legal and compliance",
    "research": "Research and development",
    "strategy": "Strategy and business intelligence",
    "grants": "Grants and funding",
    "product": "Product and service management",
    "facilities": "Facilities and assets",
}


class Week(BaseModel):
    id: UUID
    # Its Monday and Sunday.
    starts_on: date
    report_date: date
    timezone: str
    recipient_name: str
    early: bool
    opens_at: datetime
    cutoff_at: datetime
    # The Chief of Staff starts then.
    closes_at: datetime
    deliver_at: datetime
    delivered_at: datetime | None
    closed_at: datetime | None
    # Something on the last days can still be missing, because the report was written before.
    incomplete_week: bool
    expected: int
    submitted: int
    late: int
    missing: int


class DepartmentSection(BaseModel):
    title: str
    # none: the company has no active department for it.
    state: Literal["covered", "not_covered", "none"]
    report_id: UUID | None = None
    department_name: str = ""
    agent_name: str = ""
    # Why there is no report, and what that means.
    problem: str = ""
    implication: str = ""
    # It came after the executive report was written.
    came_later: bool = False
    summary: str = ""
    points: list[Line] = []


class Update(BaseModel):
    """What a department reported about a decision."""

    report_id: UUID
    recommendation_id: UUID
    action: str
    report_date: date
    department_name: str
    state: State
    text: str


class Proposed(BaseModel):
    """A recommendation of the executive report, and how far it is."""

    id: UUID
    report_id: UUID
    round_id: UUID
    report_date: date
    position: int
    action: str
    reason: str
    refs: list[str]
    # What the references stand for, as it was when the report was written.
    evidence: list[Fact]
    assumptions: list[str]
    department_id: UUID | None
    department_name: str
    # The AI employee that leads it now.
    agent_id: UUID | None
    agent_name: str | None
    urgency: Rating
    financial: Rating
    operational: Rating
    objectives: Rating
    score: int
    priority: Priority
    benefit: str
    due_in_days: int
    suggested_due: date
    needs_approval: bool
    status: Literal["waiting", "analysis", "approved", "rejected"]
    state: State
    note: str
    decided_by_name: str | None
    decided_at: datetime | None
    due_on: date | None
    task_id: UUID | None
    project_id: UUID | None
    analysis_task_id: UUID | None
    analysis_done: bool
    tasks: int
    tasks_done: int
    finished_note: str
    updates: list[Update]
    can_decide: bool


class LeftOut(BaseModel):
    """A department's recommendation that the Chief of Staff didn't take up."""

    report_id: UUID
    department_name: str
    text: str


class ExecutiveView(BaseModel):
    report_id: UUID
    agent_name: str
    status: Status
    problem: str
    late: bool
    submitted_at: datetime | None
    simulated: bool
    can_ask_again: bool
    # Its conversation: questions are asked there.
    task_id: UUID | None
    headline: str = ""
    summary: str = ""
    performance: list[Line] = []
    departments: list[DepartmentSection] = []
    issues: list[Concern] = []
    decisions: list[Line] = []
    inconsistencies: list[Link] = []
    left_out: list[LeftOut] = []
    # Counted by Imboni: the figures, what waits for the CEO and what the lines above cite.
    facts: list[Fact] = []


class WeekView(Week):
    reports: list[ReportLine]
    # None: this person sees one department only.
    executive: ExecutiveView | None
    recommendations: list[Proposed]
    # What became of earlier decisions, as reported this week.
    updates: list[Update]


_WEEK = f"""
    select r.id, r.report_date - 6 as starts_on, r.report_date, r.timezone, r.early, r.opens_at,
      r.cutoff_at, r.closes_at, r.deliver_at, r.delivered_at, r.closed_at, r.requested_for,
      r.cutoff_at < (r.report_date + 1)::timestamp at time zone r.timezone - interval '1 minute'
        as incomplete_week, {reports.NAME.format("u")} as recipient_name, n.*
    from app.report_rounds r left join app.users u on u.id = r.requested_for
      cross join lateral (select count(*) as expected,
          count(*) filter (where d.status = 'submitted') as submitted,
          count(*) filter (where d.submitted_at > r.closes_at) as late,
          count(*) filter (where d.status = 'missing') as missing
        from app.daily_reports d
        where d.round_id = r.id and d.kind = 'department' and {reports.SEEN}) n
    where r.tenant_id = %(tenant)s and r.period = 'week' and {reports.MINE}
"""  # noqa: S608 - constants
_ORDER = "report_date desc, early, id"


async def weeks(ctx: WorkspaceContext, paging: PageParams) -> Page[Week]:
    return await paginate(
        ctx.conn,
        Week,
        _WEEK,
        reports.params(ctx),
        order=_ORDER,
        paging=paging,
    )


async def week(ctx: WorkspaceContext, round_id: UUID | None) -> WeekView | None:
    """One week, or the newest. None if there is none yet."""
    params = reports.params(ctx)
    row = await fetch_one(
        ctx.conn,
        f"{_WEEK} and (%(round)s::uuid is null or r.id = %(round)s) order by {_ORDER} limit 1",
        {**params, "round": round_id},
    )
    if row is None:
        if round_id is not None:
            raise AppError(404, "report_not_found", "There are no reports for this week.")
        return None
    rows = await reports.of_round(ctx, row["id"])
    written = [
        (r["id"], r["department_name"], Facts(**r["facts"]), WeeklyBody(**r["body"]))
        for r in rows
        if r["kind"] == "department" and r["status"] == "submitted"
    ]
    found = await checks.compare(ctx, [(i, n, f, b) for i, n, f, b in written])
    chief = next((r for r in rows if r["kind"] == "briefing"), None)
    return WeekView.model_validate(
        {
            **row,
            "reports": [
                ReportLine.model_validate({**r, "inconsistencies": found.get(r["id"], [])})
                for r in rows
                if r["kind"] != "briefing"
            ],
            "executive": await _executive(ctx, dict(row), rows, chief) if chief else None,
            "recommendations": await proposals(ctx, "x.report_id = %(report)s", report=chief["id"])
            if chief
            else [],
            "updates": await _updates(ctx, "d.round_id = %(on)s", row["id"]),
        }
    )


async def _executive(
    ctx: WorkspaceContext, week: dict[str, Any], rows: list[dict[str, Any]], chief: dict[str, Any]
) -> ExecutiveView:
    view: dict[str, Any] = {
        "report_id": chief["id"],
        "agent_name": chief["agent_name"],
        "status": chief["status"],
        "problem": chief["problem"],
        "late": bool(chief["submitted_at"] and chief["submitted_at"] > week["deliver_at"]),
        "submitted_at": chief["submitted_at"],
        "simulated": await reports.simulated(ctx, chief["execution_id"]),
        "task_id": chief["task_id"],
        "can_ask_again": chief["status"] == "missing"
        and chief["agent_id"] is not None
        and week["requested_for"] == ctx.user_id
        and ctx.can(Permission.EXECUTIONS_START)
        and any(r["kind"] == "department" and r["status"] == "submitted" for r in rows),
    }
    if chief["status"] != "submitted":
        return ExecutiveView.model_validate(view)
    body, facts = Executive(**chief["body"]), Facts(**chief["facts"])
    named = {f.ref: f for f in facts.items if f.group in ("reports", "absent")}
    parts = {named[p.report].id: p for p in body.departments}
    gaps = {named[g.department].id: g.implication for g in body.not_covered}
    used = {r for one in body.recommendations for r in one.refs}
    departments = [r for r in rows if r["kind"] == "department"]
    codes = await fetch_all(
        ctx.conn,
        "select id, template_code from app.departments where tenant_id = %s and id = any(%s)",
        (ctx.tenant_id, [r["department_id"] for r in departments]),
    )
    code_of = {row["id"]: row["template_code"] for row in codes}
    by_code = {code_of.get(r["department_id"]): r for r in departments}

    def section(title: str, row: dict[str, Any]) -> DepartmentSection:
        part = parts.get(str(row["id"]))
        return DepartmentSection(
            title=title,
            state="covered" if part else "not_covered",
            report_id=row["id"],
            department_name=row["department_name"],
            agent_name=row["agent_name"],
            # As it was when the executive report was written.
            problem=""
            if part
            else next((f.detail for f in facts.of("absent") if f.id == str(row["id"])), ""),
            implication=gaps.get(str(row["id"]), ""),
            came_later=part is None and row["status"] == "submitted",
            summary=part.summary if part else "",
            points=part.points if part else [],
        )

    sections = [
        section(title, by_code[code])
        if code in by_code
        else DepartmentSection(title=title, state="none")
        for code, title in SECTIONS.items()
    ]
    # Departments that the company added itself.
    sections += [
        section(r["department_name"], r)
        for r in departments
        if code_of.get(r["department_id"]) not in SECTIONS
    ]
    left_out = [
        {
            "report_id": f.id,
            "department_name": named[f.ref.partition(".")[0]].label,
            "text": f.label,
        }
        for f in facts.of("evidence")
        if f.ref.partition(".")[2].startswith("Q") and f.ref not in used
    ]
    return ExecutiveView.model_validate(
        {
            **view,
            **body.model_dump(
                include={
                    "headline",
                    "summary",
                    "performance",
                    "issues",
                    "decisions",
                    "inconsistencies",
                }
            ),
            "departments": sections,
            "left_out": left_out,
            # The reports themselves are on their own pages.
            "facts": [
                f.model_copy(update={"detail": ""}) if f.group == "reports" else f
                for f in facts.items
            ],
        }
    )


_PROPOSED = f"""
    select x.id, x.report_id, r.id as round_id, r.report_date, x.position, x.body as action,
      x.reason, x.refs,
      (select coalesce(jsonb_agg(f.fact), '[]') from jsonb_array_elements(d.facts -> 'items')
        f (fact) where x.refs ? (f.fact ->> 'ref')) as evidence,
      x.details, x.department_id, x.department_name, x.status, x.note, x.decided_at, x.task_id,
      x.project_id, x.analysis_task_id, x.finished_note, st.state, du.due_on, pt.tasks,
      pt.tasks_done, coalesce(n.status = 'done', false) or exists (select from app.executions e
        where e.tenant_id = x.tenant_id and e.task_id = x.analysis_task_id
          and e.parent_id is null and e.status = 'succeeded') as analysis_done,
      r.report_date + (x.details ->> 'due_in_days')::int as suggested_due,
      case when x.decided_by is not null then {reports.NAME.format("u")} end as decided_by_name,
      g.id as agent_id, g.display_name as agent_name,
      (%(owner)s or r.requested_for = %(user)s) as can_decide
    from app.report_recommendations x
      join app.daily_reports d on d.id = x.report_id
      join app.report_rounds r on r.id = d.round_id
      join app.company_settings c on c.tenant_id = x.tenant_id {FOLLOWED}
      left join app.users u on u.id = x.decided_by
      left join lateral (
        -- Who leads the department: the one that reports for it.
        select a.id, a.display_name from app.daily_reports l join app.agents a on a.id = l.agent_id
        where l.tenant_id = x.tenant_id and l.round_id = d.round_id and l.kind = 'department'
          and l.department_id = x.department_id and a.status = 'active') g on true
    where x.details is not null and {reports.SEEN}
"""  # noqa: S608 - constants


async def proposals(ctx: WorkspaceContext, condition: str, **more: Any) -> list[Proposed]:
    rows = await fetch_all(
        ctx.conn,
        f"{_PROPOSED} and {condition} order by r.report_date desc, x.position, x.id",
        {**reports.params(ctx), "owner": ctx.is_owner, **more},
    )
    said = await _updates(ctx, "u.recommendation_id = any(%(on)s)", [row["id"] for row in rows])
    return [
        Proposed.model_validate(
            {
                **row["details"],
                **row,
                "updates": [u for u in said if u.recommendation_id == row["id"]],
            }
        )
        for row in rows
    ]


async def _updates(ctx: WorkspaceContext, condition: str, on: UUID | list[UUID]) -> list[Update]:
    rows = await fetch_all(
        ctx.conn,
        "select u.report_id, u.recommendation_id, x.body as action, r.report_date,"  # noqa: S608
        " d.department_name, u.state, u.body as text from app.recommendation_updates u"
        " join app.report_recommendations x on x.id = u.recommendation_id"
        " join app.daily_reports d on d.id = u.report_id"
        " join app.report_rounds r on r.id = d.round_id"
        f" where {reports.SEEN} and {condition} order by r.report_date desc, u.created_at",
        {**reports.params(ctx), "on": on},
    )
    return [Update.model_validate(row) for row in rows]


Show = Literal["open", "waiting", "working", "ended", "all"]
_SHOWN: dict[Show, tuple[State, ...]] = {
    "open": ("waiting", "analysis", "agreed", "working", "overdue"),
    "waiting": ("waiting", "analysis"),
    "working": ("agreed", "working", "overdue"),
    "ended": ENDED,
}


async def tracked(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    show: Show = "open",
    recommendation_id: UUID | None = None,
    department_id: UUID | None = None,
    priority: Priority | None = None,
    query: str | None = None,
) -> Page[Proposed]:
    """The recommendations of all executive reports, newest week first."""
    filtered = f"""{_PROPOSED} and (%(states)s::text[] is null or st.state = any(%(states)s))
      and (%(one)s::uuid is null or x.id = %(one)s)
      and (%(place)s::uuid is null or x.department_id = %(place)s)
      and (%(priority)s::text is null or x.details ->> 'priority' = %(priority)s)
      and (%(query)s::text is null or strpos(lower(concat_ws(' ', x.body, x.reason,
        x.department_name, x.note)), lower(%(query)s)) > 0)"""
    params = {
        **reports.params(ctx),
        "owner": ctx.is_owner,
        "states": list(_SHOWN[show]) if show in _SHOWN else None,
        "one": recommendation_id,
        "place": department_id,
        "priority": priority,
        "query": query,
    }
    found = await paginate(
        ctx.conn, _Key, filtered, params, order="report_date desc, position, id", paging=paging
    )
    return Page[Proposed](
        items=await proposals(ctx, "x.id = any(%(ids)s)", ids=[one.id for one in found.items]),
        total=found.total,
        page=found.page,
        page_size=found.page_size,
    )


class _Key(BaseModel):
    id: UUID


# What the CEO does -------------------------------------------------------------------------------


async def to_decide(ctx: WorkspaceContext, recommendation_id: UUID) -> Proposed:
    """Locks it. Only for the person the report is for, or an owner."""
    await ctx.conn.execute(
        "select 1 from app.report_recommendations where id = %s and tenant_id = %s for update",
        (recommendation_id, ctx.tenant_id),
    )
    found = await proposals(ctx, "x.id = %(id)s", id=recommendation_id)
    if not found:
        raise AppError(404, "recommendation_not_found", "Recommendation not found.")
    if not found[0].can_decide:
        raise not_allowed("Only the person the report is for, or an owner, can decide.")
    return found[0]


async def note(
    ctx: WorkspaceContext, one: Proposed, action: str, details: dict[str, Any] | None = None
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="recommendation",
        target_id=one.id,
        target_label=one.action[:200],
        details=details,
    )


class Assign(BaseModel):
    department_id: UUID
    due_on: date | None


async def assign(ctx: WorkspaceContext, recommendation_id: UUID, body: Assign) -> Proposed:
    """Who does it, and by when. Once there is work, the deadline is that of the work."""
    ctx = await lock_workspace(ctx)
    one = await to_decide(ctx, recommendation_id)
    if one.state in ENDED:
        raise AppError(409, "already_ended", "This has ended, so there is nothing to change.")
    moved = body.department_id != one.department_id
    if moved:
        if one.task_id or one.project_id:
            raise AppError(
                409, "work_started", "The work has started. Give the task to someone else instead."
            )
        await require_department(ctx, body.department_id)
    if one.project_id:
        project = await projects.get(ctx, one.project_id)
        changed = projects.SaveProject(**project.model_dump()).model_copy(
            update={"due_on": body.due_on}
        )
        await projects.update(ctx, project.id, changed)
    if one.task_id:
        task = await tasks.get(ctx, one.task_id)
        new = tasks.SaveTask(**task.model_dump()).model_copy(update={"due_on": body.due_on})
        await tasks.update(ctx, task.id, new)
    await ctx.conn.execute(
        "update app.report_recommendations x set department_id = d.id, due_on = %s,"
        " department_name = case when x.department_id is distinct from d.id then d.name"
        " else x.department_name end"
        " from app.departments d where d.id = %s and d.tenant_id = %s"
        " and x.id = %s and x.tenant_id = d.tenant_id",
        (body.due_on, body.department_id, ctx.tenant_id, one.id),
    )
    after = (await proposals(ctx, "x.id = %(id)s", id=one.id))[0]
    if changes := audit.changes(one, after, ("department_name", "due_on")):
        await note(ctx, after, "proposal.assigned", changes)
    return after


async def require_department(ctx: WorkspaceContext, department_id: UUID) -> None:
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.departments where id = %s and tenant_id = %s and status = 'active'",
        (department_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(422, "invalid_reference", "Choose an active department of this company.")


class Finish(BaseModel):
    note: Annotated[str, text(1000, 1)]


async def finish(ctx: WorkspaceContext, recommendation_id: UUID, body: Finish) -> Proposed:
    """For an approval without a task or a project: a person says what came of it."""
    ctx = await lock_workspace(ctx)
    one = await to_decide(ctx, recommendation_id)
    if one.status != "approved" or one.state in ENDED:
        raise AppError(409, "nothing_to_finish", "Only an approved recommendation can be closed.")
    if one.task_id or one.project_id:
        raise AppError(409, "work_started", "Close its task or project. This follows by itself.")
    await ctx.conn.execute(
        "update app.report_recommendations set finished_at = now(), finished_note = %s"
        " where id = %s and tenant_id = %s",
        (body.note, one.id, ctx.tenant_id),
    )
    await note(ctx, one, "proposal.finished", {"note": body.note})
    return (await proposals(ctx, "x.id = %(id)s", id=one.id))[0]
