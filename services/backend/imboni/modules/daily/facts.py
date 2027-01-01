"""What a department's records say about a day. Imboni collects this before any AI is asked.

Each fact has a short reference. A report has to cite them, and people can open what is behind
them. Everything is read with the rights of the person the report is for. What can't be found is
said, never filled in."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.core.permissions import Permission
from imboni.modules.performance import kpis

Label = Literal["verified", "estimated", "missing", "incomplete", "unverified", "outdated"]
Group = Literal[
    "completed",
    "in_progress",
    "outstanding",
    "approvals",
    "decisions",
    "missing",
    "kpis",
    "documents",
    "workflows",
    "records",
    "work",
    "systems",
    "findings",
    "internal",
    "reports",
    "dailies",
    "followups",
    "absent",
    "company",
    "objectives",
    "pending",
    "evidence",
]
_LETTER: dict[Group, str] = {
    "completed": "C",
    "in_progress": "P",
    "outstanding": "O",
    "approvals": "A",
    "decisions": "G",
    "missing": "M",
    "kpis": "K",
    "documents": "D",
    "workflows": "W",
    "records": "R",
    "work": "E",
    "systems": "S",
    "findings": "F",
    "internal": "Y",
    "reports": "T",
    "dailies": "B",
    "followups": "U",
    "absent": "N",
    "company": "Z",
    "objectives": "J",
    "pending": "V",
    "evidence": "",
}
TITLES: dict[Group, str] = {
    "completed": "Tasks completed",
    "in_progress": "Tasks in progress",
    "outstanding": "Outstanding tasks",
    "approvals": "Waiting for approval",
    "decisions": "Decided requests",
    "missing": "Missing information and documents",
    "kpis": "KPIs",
    "documents": "New documents",
    "workflows": "Workflows",
    "records": "Records added or changed",
    "work": "AI work that ended",
    "systems": "Systems that may be checked",
    "findings": "Open security findings",
    "internal": "CYRA's internal report",
    "reports": "Reports of the departments",
    "dailies": "Daily reports of this week",
    "followups": "Earlier decisions to report on",
    "absent": "Departments without a report",
    "company": "The company in figures",
    "objectives": "Objectives of the company",
    "pending": "Recommendations that wait for the CEO",
    # Cited by the departments. Shown next to what they wrote, so it has no list of its own.
    "evidence": "Evidence in the departments' reports",
}
# What each group shows. The count is always of everything.
MOST = 30


class Fact(BaseModel):
    ref: str
    group: Group
    # What to open: a task, an approval, a run and so on.
    type: str
    id: str
    label: str
    detail: str = ""
    status: Label = "verified"
    # Something that is finished. Only this can prove an activity or an achievement.
    done: bool = False
    flag: Literal["", "overdue", "off_target", "failed", "serious"] = ""
    # Of an earlier decision: how far it is. Of a KPI: whether it is on target. From the records.
    state: str = ""
    # Of a KPI: its figure, so that reports can be compared.
    value: float | None = None
    unit: str = ""


# What a query says about a fact. The reference and the group come from add().
_GIVEN = set(Fact.model_fields) - {"ref", "group"}


class Facts(BaseModel):
    since: datetime
    until: datetime
    timezone: str
    counts: dict[Group, int] = {}
    overdue: int = 0
    failed: int = 0
    items: list[Fact] = []
    # What couldn't be looked at, and why.
    gaps: list[str] = []

    def add(self, group: Group, rows: Iterable[dict[str, Any]], total: int | None = None) -> None:
        """Each row: type, id, label and what else is known of a fact."""
        start = self.counts.get(group, 0)
        found = list(rows)
        for n, row in enumerate(found[:MOST], start + 1):
            known = {k: v for k, v in row.items() if k in _GIVEN and v is not None}
            known["id"] = str(known["id"])
            known["label"] = known["label"][:300]
            known["detail"] = known.get("detail", "")[:6000]
            self.items.append(Fact(ref=f"{_LETTER[group]}{n}", group=group, **known))
        self.counts[group] = start + (len(found) if total is None else total)

    def of(self, group: Group) -> list[Fact]:
        return [f for f in self.items if f.group == group]


async def collect(
    ctx: WorkspaceContext,
    department_id: UUID,
    since: datetime,
    until: datetime,
    timezone: str,
    agent_id: UUID | None = None,
) -> Facts:
    """Of a department, or of one AI employee in it."""
    facts = Facts(since=since, until=until, timezone=timezone)
    who = {
        "tenant": ctx.tenant_id,
        "department": department_id,
        "agent": agent_id,
        "since": since,
        "until": until,
        "tz": timezone,
        "user": ctx.user_id,
        "all_work": ctx.can(Permission.EXECUTIONS_READ),
        "most": MOST,
    }
    await _tasks(ctx, facts, who)
    await _approvals(ctx, facts, who)
    await _work(ctx, facts, who)
    await _kpis(ctx, facts, department_id, until, timezone, agent_id)
    if agent_id is None:
        await _documents(ctx, facts, who)
    await _records(ctx, facts, who)
    return facts


async def _list(ctx: WorkspaceContext, facts: Facts, group: Group, query: str, who: Any) -> int:
    rows = await fetch_all(
        ctx.conn,
        f"select x.*, count(*) over () as total from ({query}) x limit %(most)s",  # noqa: S608 - the queries are in this file
        who,
    )
    total = rows[0]["total"] if rows else 0
    facts.add(group, rows, total)
    return total


# A department's tasks: its own, and those of its AI employees and people.
_TASK = """
    from app.tasks t left join app.agents g on g.id = t.assignee_agent_id
      left join app.memberships m on m.id = t.assignee_member_id
      left join app.users u on u.id = m.user_id
    where t.tenant_id = %(tenant)s and t.daily_report_id is null
      and coalesce(t.department_id, g.department_id, m.department_id) = %(department)s
      and (%(agent)s::uuid is null or t.assignee_agent_id = %(agent)s)
      and (t.initiative_id is null or %(all_work)s or t.created_by = %(user)s)
"""
_WHO = "coalesce(g.display_name, nullif(u.full_name, ''), u.email, 'nobody yet')"
_LATE = "t.due_on < (%(until)s::timestamptz at time zone %(tz)s)::date"


async def _tasks(ctx: WorkspaceContext, facts: Facts, who: dict[str, Any]) -> None:
    await _list(
        ctx,
        facts,
        "completed",
        f"""select 'task' as type, t.id, t.title as label, true as done,
              'Finished by ' || {_WHO} || case when t.due_on is null then ''
                when (t.completed_at at time zone %(tz)s)::date <= t.due_on then ', on time'
                else ', late' end as detail
            {_TASK} and t.status = 'done' and t.completed_at >= %(since)s
              and t.completed_at < %(until)s order by t.completed_at desc""",  # noqa: S608
        who,
    )
    shape = f"""select 'task' as type, t.id, t.title as label,
              initcap(replace(t.status, '_', ' ')) || ', with ' || {_WHO}
                || coalesce(', due on ' || t.due_on, '') || case when {_LATE} then ', overdue'
                  else '' end as detail,
              case when {_LATE} then 'overdue' else '' end as flag {_TASK}"""  # noqa: S608
    order = f"order by {_LATE} desc nulls last, t.due_on nulls last, t.created_at"
    await _list(
        ctx,
        facts,
        "in_progress",
        f"{shape} and t.status in ('in_progress', 'in_review') {order}",
        who,
    )
    await _list(
        ctx, facts, "outstanding", f"{shape} and t.status in ('open', 'blocked') {order}", who
    )
    late = await fetch_all(
        ctx.conn,
        f"select count(*) as n {_TASK} and {_LATE}"  # noqa: S608
        " and t.status in ('open', 'in_progress', 'blocked', 'in_review')",
        who,
    )
    facts.overdue = late[0]["n"]


async def _approvals(ctx: WorkspaceContext, facts: Facts, who: dict[str, Any]) -> None:
    if not ctx.can(Permission.APPROVALS_READ):
        facts.gaps.append("Approvals: the person this report is for may not see them.")
        return
    base = """select 'approval' as type, a.id, a.title as label, {} from app.approvals a
        where a.tenant_id = %(tenant)s and a.department_id = %(department)s
          and (%(agent)s::uuid is null or a.agent_id = %(agent)s) and {}"""
    await _list(
        ctx,
        facts,
        "approvals",
        base.format(
            "'Risk: ' || a.risk || ', waiting since '"
            " || to_char(a.created_at at time zone %(tz)s, 'YYYY-MM-DD') as detail",
            "a.status = 'pending' order by a.created_at",
        ),
        who,
    )
    await _list(
        ctx,
        facts,
        "decisions",
        base.format(
            "initcap(replace(a.status, '_', ' ')) || coalesce(': ' || nullif(a.decision_note, ''),"
            " '') as detail, a.status = 'approved' as done",
            "a.decided_by is not null and a.decided_at >= %(since)s and a.decided_at < %(until)s"
            " order by a.decided_at desc",
        ),
        who,
    )
    await _list(
        ctx,
        facts,
        "missing",
        """select 'request' as type, q.id, q.title as label, case q.status
               when 'incomplete' then 'incomplete' when 'outdated' then 'outdated'
               when 'received' then 'unverified' when 'requires_verification' then 'unverified'
               else 'missing' end as status,
             'Request ' || q.number || ', ' || replace(q.status, '_', ' ')
               || ', due on ' || q.due_on
               || case when q.reminders > 0 then ', reminders: ' || q.reminders else '' end
               || case when q.escalated_to is not null then ', passed on' else '' end
               || coalesce('. ' || nullif(q.reason, ''), '') as detail,
             case when q.status = 'overdue' then 'overdue' else '' end as flag
           from app.information_requests q join app.agents g on g.id = q.agent_id
           where q.tenant_id = %(tenant)s and q.closed_at is null
             and coalesce(q.department_id, g.department_id) = %(department)s
             and (%(agent)s::uuid is null or q.agent_id = %(agent)s) order by q.due_on, q.number""",
        who,
    )


async def _work(ctx: WorkspaceContext, facts: Facts, who: dict[str, Any]) -> None:
    ended = """from app.executions e join app.agents g on g.id = e.agent_id
        join app.tasks t on t.id = e.task_id
        where e.tenant_id = %(tenant)s and e.department_id = %(department)s and e.parent_id is null
          and (%(agent)s::uuid is null or e.agent_id = %(agent)s)
          and t.daily_report_id is null and e.finished_at >= %(since)s
          and e.finished_at < %(until)s and e.status <> 'cancelled'
          and (e.requested_by = %(user)s or %(all_work)s)"""
    await _list(
        ctx,
        facts,
        "work",
        f"""select 'run' as type, e.id, g.display_name || ': ' || t.title as label,
              case when e.status = 'failed' then 'Failed: ' || coalesce(e.error_message, '')
                when e.result ->> 'outcome' = 'needs_person' then 'Needs a person: '
                  || left(e.result ->> 'summary', 400)
                -- What it said about its own work. Nobody has checked it.
                else 'In its own words: ' || left(e.result ->> 'summary', 400) end as detail,
              case when e.status = 'failed' then 'verified'
                when e.result ->> 'outcome' = 'needs_person' then 'incomplete'
                else 'unverified' end as status,
              e.status = 'succeeded' and e.result ->> 'outcome' = 'completed' as done,
              case when e.status = 'failed' then 'failed' else '' end as flag
            {ended} order by e.status = 'failed' desc, e.finished_at desc""",  # noqa: S608
        who,
    )
    failed = await fetch_all(
        ctx.conn,
        f"select count(*) as n {ended} and e.status = 'failed'",  # noqa: S608
        who,
    )
    facts.failed = failed[0]["n"]
    if who["agent"]:
        return
    if not ctx.can(Permission.WORKFLOWS_READ):
        facts.gaps.append("Workflows: the person this report is for may not see them.")
        return
    await _list(
        ctx,
        facts,
        "workflows",
        """select 'workflow' as type, r.id, w.name as label,
             case r.status when 'succeeded' then 'Finished' when 'failed' then 'Failed: '
               || r.message else initcap(r.status) end as detail,
             r.status = 'succeeded' as done,
             case when r.status = 'failed' then 'failed' else '' end as flag
           from app.workflow_runs r join app.workflows w on w.id = r.workflow_id
           where r.tenant_id = %(tenant)s and w.department_id = %(department)s
             and r.created_at < %(until)s and (r.finished_at is null or r.finished_at >= %(since)s)
           order by r.created_at desc""",
        who,
    )


async def _kpis(
    ctx: WorkspaceContext,
    facts: Facts,
    department_id: UUID,
    until: datetime,
    timezone: str,
    agent_id: UUID | None,
) -> None:
    today = await fetch_all(
        ctx.conn, "select (%s::timestamptz at time zone %s)::date as day", (until, timezone)
    )
    rows = []
    for line in await kpis.status(
        ctx, timezone, today[0]["day"], None if agent_id else department_id, agent_id
    ):
        if line.value is None:
            status: Label = "outdated" if "last one is of" in line.note else "missing"
        elif line.measure in ("ai_cost", "cost_per_task"):
            status = "estimated"
        elif line.measure is None:
            # A person wrote it down. Imboni can't check where it comes from.
            status = "unverified"
        else:
            status = "verified"
        value = "No figure" if line.value is None else f"{line.value:.4g} {line.unit}".strip()
        state = line.state.replace("_", " ")
        rows.append(
            {
                "type": line.owner_type,
                "id": line.owner_id,
                "label": f"{line.owner_name}: {line.name}",
                "detail": f"{value}. Target: {line.target or line.goal}."
                f" {line.period.capitalize()}, {state}."
                f" {line.note}",
                "status": status,
                "flag": "off_target" if line.state == "off_target" else "",
                "state": line.state,
                "value": line.value,
                "unit": line.unit,
            }
        )
    facts.add("kpis", rows)


async def _documents(ctx: WorkspaceContext, facts: Facts, who: dict[str, Any]) -> None:
    if not ctx.can(Permission.DOCUMENTS_READ):
        facts.gaps.append("Documents: the person this report is for may not see them.")
        return
    await _list(
        ctx,
        facts,
        "documents",
        """select 'document' as type, d.id, d.name as label, true as done,
             case when d.text_status = 'ready' then 'Added and read'
               else 'Added, but its text can''t be used yet' end as detail,
             case when d.text_status = 'ready' then 'verified' else 'incomplete' end as status
           from app.documents d where d.tenant_id = %(tenant)s and d.department_id = %(department)s
             and d.origin = 'library' and not d.confidential
             and d.created_at >= %(since)s and d.created_at < %(until)s
           order by d.created_at desc""",
        who,
    )


async def _records(ctx: WorkspaceContext, facts: Facts, who: dict[str, Any]) -> None:
    if not ctx.can(Permission.RECORDS_READ):
        facts.gaps.append("Records: the person this report is for may not see them.")
        return
    await _list(
        ctx,
        facts,
        "records",
        f"""select 'record' as type, r.register_id as id, l.name || ': ' || r.title as label,
              true as done, case when r.version = 1 then 'Added. ' else 'Changed. ' end
                || {_VALUES} as detail
            from app.records r join app.registers l on l.id = r.register_id
            where r.tenant_id = %(tenant)s and l.department_id = %(department)s
              and (%(agent)s::uuid is null or r.updated_by_agent_id = %(agent)s)
              and r.updated_at >= %(since)s and r.updated_at < %(until)s
            order by r.updated_at desc""",  # noqa: S608
        who,
    )


# A record's fields by their names, in the order of the list.
_VALUES = """coalesce((select left(string_agg((f.value ->> 'name') || ': '
    || (r.field_values ->> (f.value ->> 'key')), ', ' order by f.ordinality), 500)
  from jsonb_array_elements(l.fields) with ordinality f
  where r.field_values ? (f.value ->> 'key')), '')"""


async def add_security(ctx: WorkspaceContext, facts: Facts) -> None:
    """For CYRA and for the manager of its department: what may be checked and what is open."""
    who = {
        "tenant": ctx.tenant_id,
        "tz": facts.timezone,
        "until": facts.until,
        "most": MOST,
    }
    total = await _list(
        ctx,
        facts,
        "systems",
        """select 'system' as type, s.id, s.name as label,
             'Allowed until ' || s.valid_until || ': ' || s.scope as detail,
             case when s.valid_until < (%(until)s::timestamptz at time zone %(tz)s)::date
               then 'outdated' else 'verified' end as status
           from app.authorised_systems s where s.tenant_id = %(tenant)s and s.revoked_at is null
           order by s.valid_until desc""",
        who,
    )
    if not total:
        facts.gaps.append(
            "Security: no system is authorised for checks, so nothing outside was looked at."
        )
    if not ctx.can(Permission.RECORDS_READ):
        return
    await _list(
        ctx,
        facts,
        "findings",
        f"""select 'record' as type, r.register_id as id, r.title as label, {_VALUES} as detail,
              case when r.updated_at < %(until)s::timestamptz - interval '30 days' then 'outdated'
                else 'verified' end as status,
              case when r.field_values ->> 'harm' in ('High', 'Critical') then 'serious' else '' end
                as flag
            from app.records r join app.registers l on l.id = r.register_id
            where r.tenant_id = %(tenant)s and l.template_code = 'security'
              and coalesce(r.field_values ->> 'status', '') not in ('Fixed', 'Accepted')
            order by array_position(array['Critical', 'High', 'Medium', 'Low'],
              r.field_values ->> 'harm') nulls last, r.created_at""",  # noqa: S608
        who,
    )


def written(facts: Facts) -> str:
    """For the AI employee that writes about them."""
    parts = []
    for group, title in TITLES.items():
        if group not in facts.counts:
            continue
        items = facts.of(group)
        total = facts.counts[group]
        lines = [
            f"[{f.ref}] ({f.status}{', ' + f.flag.replace('_', ' ') if f.flag else ''}) {f.label}"
            + (f". {f.detail}" if f.detail else "")
            for f in items
        ]
        more = f"\n(and {total - len(items)} more)" if total > len(items) else ""
        parts.append(f"{title}: {total}\n" + "\n".join(lines) + more)
    if facts.gaps:
        parts.append("Not known:\n" + "\n".join(f"- {g}" for g in facts.gaps))
    return "\n\n".join(parts)
