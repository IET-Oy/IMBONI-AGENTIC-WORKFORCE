"""Every report that was ever owed, findable, with who wrote it as that AI employee was then.

A submitted report never changes, and neither does a version of an AI employee: the database lets
nobody edit either. So a report from last year still shows last year's name, role and
instructions."""

# ruff: noqa: S608 - the SQL is put together from constants. Values are parameters.

from collections import Counter
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.coordination import messages
from imboni.modules.coordination.messages import CollaborationMessage
from imboni.modules.daily import reports
from imboni.modules.daily.facts import Fact, Facts
from imboni.modules.daily.reports import Kind, Period, Status
from imboni.modules.workforce.profile import AgentProfile


class ArchivedReport(BaseModel):
    id: UUID
    kind: Kind
    period: Period
    round_id: UUID
    # Of a week: its Monday and its Sunday.
    starts_on: date
    report_date: date
    department_id: UUID | None
    # As they were then.
    department_name: str
    agent_id: UUID | None
    agent_name: str
    # The version of the AI employee that wrote it, or that should have.
    agent_version: int | None
    status: Status
    late: bool
    problem: str
    headline: str
    high_concerns: int
    submitted_at: datetime | None
    reviewed_at: datetime | None


# What a reader can read in a report, without the names of its fields.
_WORDS = """concat_ws(' ', d.department_name, d.agent_name, d.problem,
    (select string_agg(v #>> '{}', ' ') from jsonb_path_query(d.body,
      'strict $.**{1 to 4} ? (@.type() == "string")') v))"""
_REPORTS = f"""
    select l.id, l.kind, l.period, l.round_id, l.report_date,
      case l.period when 'week' then l.report_date - 6 else l.report_date end as starts_on,
      l.department_id, l.department_name, l.agent_id, l.agent_name, l.status, l.late, l.problem,
      l.headline, l.high_concerns, l.submitted_at, l.reviewed_at,
      coalesce(e.agent_version, (select max(v.version) from app.agent_versions v
        where v.tenant_id = %(tenant)s and v.agent_id = l.agent_id
          and v.created_at <= l.closes_at)) as agent_version
    from ({reports.LINE}) l left join app.executions e on e.id = l.execution_id
"""


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None = None,
    period: Period | None = None,
    kind: Kind | None = None,
    status: Literal["submitted", "late", "missing"] | None = None,
    department_id: UUID | None = None,
    agent_id: UUID | None = None,
    since: date | None = None,
    until: date | None = None,
) -> Page[ArchivedReport]:
    found = ""
    if query:
        # Every word has to be there. Looked for only when asked, because it reads whole reports.
        found = (
            " where l.id in (select d.id from app.daily_reports d"
            f" where d.tenant_id = %(tenant)s and (select bool_and(strpos(lower({_WORDS}), w) > 0)"
            " from unnest(%(words)s::text[]) w))"
        )
    return await paginate(
        ctx.conn,
        ArchivedReport,
        f"""select * from ({_REPORTS}{found}) x
          where (%(period)s::text is null or period = %(period)s)
            and (%(kind)s::text is null or kind = %(kind)s)
            and (%(status)s::text is null or status = case %(status)s when 'late' then 'submitted'
              else %(status)s end and (%(status)s <> 'late' or late))
            and (%(department)s::uuid is null or department_id = %(department)s)
            and (%(agent)s::uuid is null or agent_id = %(agent)s)
            and (%(since)s::date is null or report_date >= %(since)s)
            and (%(until)s::date is null or starts_on <= %(until)s)""",
        {
            **reports.params(ctx),
            "words": query.lower().split() if query else [],
            "period": period,
            "kind": kind,
            "status": status,
            "department": department_id,
            "agent": agent_id,
            "since": since,
            "until": until,
        },
        order="report_date desc, period desc, lower(department_name), id",
        paging=paging,
    )


# One report ------------------------------------------------------------------------------------


class Author(BaseModel):
    """Who wrote it, as that AI employee was then, next to what it is called now."""

    agent_id: UUID
    name: str
    version: int | None
    # When this version was saved, and by whom.
    version_from: datetime | None
    changed_by: str
    current_version: int
    name_now: str
    department_name: str
    department_now: str | None
    # None: this role may not look at the profiles of AI employees.
    profile: AgentProfile | None
    # The model that answered. Empty if it never got to one.
    provider: str
    model: str
    simulated: bool


class LinkedTask(BaseModel):
    id: UUID
    title: str
    status: str
    due_on: date | None
    who: str | None


class LinkedDocument(BaseModel):
    id: UUID
    name: str


class Connections(BaseModel):
    """What the report rests on, as it is today."""

    author: Author | None
    tasks: list[LinkedTask]
    documents: list[LinkedDocument]
    messages: list[CollaborationMessage]
    # Cited things that are gone since, or that this person may not open.
    not_shown: int


async def _report(ctx: WorkspaceContext, report_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, reports.LINE + " and d.id = %(id)s", {**reports.params(ctx), "id": report_id}
    )
    if row is None:
        raise AppError(404, "report_not_found", "Report not found.")
    return dict(row)


async def _author(ctx: WorkspaceContext, report: dict[str, Any]) -> Author | None:
    if report["agent_id"] is None:
        return None
    row = await fetch_one(
        ctx.conn,
        """
        select a.id as agent_id, a.display_name as name_now, a.version as current_version,
          p.name as department_now, v.version, v.created_at as version_from, v.profile,
          coalesce(v.changed_by_label, '') as changed_by, coalesce(m.provider, '') as provider,
          coalesce(m.model, '') as model, coalesce(m.simulated, false) as simulated
        from app.agents a left join app.departments p on p.id = a.department_id
          left join app.executions e on e.id = %(run)s and e.tenant_id = a.tenant_id
          left join lateral (select * from app.agent_versions v where v.agent_id = a.id
            and case when e.agent_version is null then v.created_at <= %(closes_at)s
              else v.version = e.agent_version end
            order by v.version desc limit 1) v on true
          left join lateral (select r.provider, coalesce(r.served_model, r.model) as model,
              r.simulated from app.ai_requests r
            where r.tenant_id = a.tenant_id and r.execution_id = e.id and r.status = 'succeeded'
            order by r.created_at desc limit 1) m on true
        where a.tenant_id = %(tenant)s and a.id = %(agent)s
        """,
        {
            "tenant": ctx.tenant_id,
            "agent": report["agent_id"],
            "run": report["execution_id"],
            "closes_at": report["closes_at"],
        },
    )
    assert row is not None  # noqa: S101 - an AI employee is archived, never deleted
    shown = {**row, "name": report["agent_name"], "department_name": report["department_name"]}
    if not ctx.can(Permission.AGENTS_READ):
        shown["profile"] = None
    return Author.model_validate(shown)


def _facts(report: dict[str, Any]) -> Facts | None:
    return Facts(**report["facts"]) if report["facts"] else None


async def connections(ctx: WorkspaceContext, report_id: UUID) -> Connections:
    report = await _report(ctx, report_id)
    facts = _facts(report)
    cited: dict[str, set[UUID]] = {"task": set(), "document": set()}
    for fact in facts.items if facts else []:
        if fact.type in cited:
            cited[fact.type].add(UUID(fact.id))
    cited["document"] |= {UUID(s["document_id"]) for s in report["sources"] or []}
    tasks = (
        await fetch_all(
            ctx.conn,
            "select t.id, t.title, t.status, t.due_on,"
            " coalesce(g.display_name, nullif(u.full_name, ''), u.email) as who"
            " from app.tasks t left join app.agents g on g.id = t.assignee_agent_id"
            " left join app.memberships m on m.id = t.assignee_member_id"
            " left join app.users u on u.id = m.user_id"
            " where t.tenant_id = %(tenant)s and t.id = any(%(ids)s)"
            " and (t.initiative_id is null or %(reads)s or t.created_by = %(user)s"
            " or t.assignee_member_id = %(member)s)"
            " order by t.status in ('done', 'cancelled'), t.due_on nulls last, t.title",
            {**reports.params(ctx), "member": ctx.member_id, "ids": list(cited["task"])},
        )
        if ctx.can(Permission.TASKS_READ)
        else []
    )
    documents = (
        # The database hides those that this person may not open.
        await fetch_all(
            ctx.conn,
            "select id, name from app.documents where tenant_id = %s and id = any(%s)"
            " order by lower(name)",
            (ctx.tenant_id, list(cited["document"])),
        )
        if ctx.can(Permission.DOCUMENTS_READ)
        else []
    )
    said = (
        await messages.around(
            ctx, [t["id"] for t in tasks], report["agent_id"], facts.since, facts.until
        )
        if facts
        else []
    )
    return Connections(
        author=await _author(ctx, report),
        tasks=[LinkedTask.model_validate(row) for row in tasks],
        documents=[LinkedDocument.model_validate(row) for row in documents],
        messages=said,
        not_shown=len(cited["task"]) + len(cited["document"]) - len(tasks) - len(documents),
    )


# Two reports next to each other -----------------------------------------------------------------


class ComparedFigure(BaseModel):
    name: str
    now: float | None
    before: float | None
    unit: str = ""
    better: Literal["higher", "lower", "neither"] = "neither"
    state_now: str = ""
    state_before: str = ""


class ComparedText(BaseModel):
    """What the two reports say about the same thing. Nobody judges whether they agree."""

    title: str
    now: list[str]
    before: list[str]


class Comparison(BaseModel):
    now: ArchivedReport
    # None: there is no earlier report of this kind.
    before: ArchivedReport | None
    figures: list[ComparedFigure]
    kpis: list[ComparedFigure]
    texts: list[ComparedText]


Better = Literal["higher", "lower", "neither"]
_COUNTS: tuple[tuple[str, str, Better], ...] = (
    ("completed", "Tasks completed", "higher"),
    ("in_progress", "Tasks in progress", "neither"),
    ("outstanding", "Outstanding tasks", "lower"),
    ("overdue", "Overdue tasks", "lower"),
    ("approvals", "Waiting for approval", "lower"),
    ("missing", "Missing information", "lower"),
    ("failed", "AI work that failed", "lower"),
    ("serious", "Serious problems and risks", "lower"),
)
_COMPANY: dict[str, Better] = {
    "Tasks completed": "higher",
    "Work by AI employees that failed": "lower",
    "Open requests for information": "lower",
    "KPIs on target": "higher",
}


def _figures(report: dict[str, Any]) -> dict[str, tuple[float, Better]]:
    """The figures that Imboni counted for it. None are taken from what the AI wrote."""
    facts, body = _facts(report), report["body"] or {}
    if facts is None:
        return {}
    if report["kind"] == "briefing":
        found: dict[str, tuple[float, Better]] = {}
        for fact in facts.of("company"):
            name, _, value = fact.label.partition(": ")
            found[name] = (float(value), _COMPANY.get(name, "neither"))
        found["Departments without a report"] = (facts.counts.get("absent", 0), "lower")
        return found
    counts: dict[str, int] = {
        **{str(group): n for group, n in facts.counts.items()},
        "overdue": facts.overdue,
        "failed": facts.failed,
        "serious": Counter(
            c["severity"] for c in [*body.get("problems", []), *body.get("risks", [])]
        )["high"],
    }
    return {name: (counts.get(key, 0), better) for key, name, better in _COUNTS}


_TEXTS = (
    ("In one line", "headline"),
    ("Achievements", "achievements"),
    ("Problems", "problems"),
    ("Risks", "risks"),
    ("Issues and risks", "issues"),
    ("Decisions for the CEO", "decisions"),
    ("Priorities", "priorities"),
)


def _said(report: dict[str, Any], name: str) -> list[str]:
    found = (report["body"] or {}).get(name, [])
    if isinstance(found, str):
        return [found]
    return [
        line["text"] + (" (serious)" if line.get("severity") == "high" else "") for line in found
    ]


async def compare(ctx: WorkspaceContext, report_id: UUID, with_id: UUID | None) -> Comparison:
    """A report next to an earlier one of the same department and kind. Without a choice, next to
    the last one before it that was submitted."""
    report = await _report(ctx, report_id)
    same = {
        **reports.params(ctx),
        "period": report["period"],
        "kind": report["kind"],
        "department": report["department_id"],
        "id": report_id,
        "with": with_id,
        "closes_at": report["closes_at"],
    }
    other = await fetch_one(
        ctx.conn,
        reports.LINE + " and d.kind = %(kind)s and r.period = %(period)s and d.id <> %(id)s"
        " and d.department_id is not distinct from %(department)s and d.status = 'submitted'"
        " and case when %(with)s::uuid is null then r.closes_at < %(closes_at)s"
        " else d.id = %(with)s end order by r.closes_at desc limit 1",
        same,
    )
    if other is None and with_id:
        raise AppError(
            404, "report_not_found", "Choose a submitted report of the same department and kind."
        )
    both = {
        one.id: one
        for one in (
            ArchivedReport.model_validate(row)
            for row in await fetch_all(
                ctx.conn,
                f"{_REPORTS} where l.id = any(%(ids)s)",
                {**reports.params(ctx), "ids": [report_id, *([other["id"]] if other else [])]},
            )
        )
    }
    earlier = dict(other) if other else None
    now, before = _figures(report), _figures(earlier) if earlier else {}
    names = list(dict.fromkeys([*now, *before]))
    return Comparison(
        now=both[report_id],
        before=both[earlier["id"]] if earlier else None,
        figures=[
            ComparedFigure(
                name=name,
                now=now[name][0] if name in now else None,
                before=before[name][0] if name in before else None,
                better=(now.get(name) or before[name])[1],
            )
            for name in names
        ],
        kpis=_kpis(report, earlier),
        texts=[
            ComparedText(
                title=title, now=_said(report, key), before=_said(earlier or {"body": None}, key)
            )
            for title, key in _TEXTS
            if _said(report, key) or (earlier and _said(earlier, key))
        ],
    )


def _kpis(report: dict[str, Any], earlier: dict[str, Any] | None) -> list[ComparedFigure]:
    def of(one: dict[str, Any] | None) -> dict[tuple[str, str], Fact]:
        """By the ID of whose KPI it is: an AI employee can have got another name in between."""
        facts = _facts(one) if one else None
        found = facts.of("kpis") if facts else []
        return {(f.id, f.label.partition(": ")[2]): f for f in found}

    now, before = of(report), of(earlier)
    return [
        ComparedFigure(
            name=(now.get(key) or before[key]).label,
            now=now[key].value if key in now else None,
            before=before[key].value if key in before else None,
            unit=(now.get(key) or before[key]).unit,
            state_now=now[key].state if key in now else "",
            state_before=before[key].state if key in before else "",
        )
        for key in dict.fromkeys([*now, *before])
    ]
