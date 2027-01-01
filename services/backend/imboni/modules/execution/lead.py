"""Work of an initiative inside a run: what the Chief and the owners of its work are told, and
the tools only the Chief has. The tools propose, report and raise. None of them starts work."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import Title, text
from imboni.core.permissions import Permission
from imboni.modules.coordination import issues, messages, plans, reports, settings, state
from imboni.modules.coordination.messages import cut
from imboni.modules.coordination.plans import Key, Plan
from imboni.modules.coordination.playbooks import PLAYBOOKS
from imboni.modules.coordination.reports import ReportBody
from imboni.modules.coordination.state import Record
from imboni.modules.execution.base import Created, Evidence, Job, Output, Tool
from imboni.modules.workforce.agents import Agent, colleagues

_LONGEST_RESULT = 12_000

ROLE = """\
You lead this initiative for the person who asked. Colleagues in the departments do the work.
- If you can answer by yourself, answer in submit_result. Don't involve departments needlessly.
- If something essential is missing or unclear, end with needs_person and put your questions in \
open_questions. Never guess what the person wants.
- If departments are needed, propose a plan with chief_plan. Give each piece of work one owner, a \
clear instruction, the context they need, a deliverable and a realistic deadline. Let work run at \
the same time unless it needs another's result. Share a document only with those who need it.
- A plan is a proposal. Nobody starts until it is accepted, so never say that work has begun.
- You can't change what a colleague may do, and you can't approve anything.
- When the work has ended, compare the results. Raise an issue for each contradiction between \
departments, each serious risk and each decision only the leadership can make. Set out both sides \
and don't choose for them. Then write the report with chief_report. Say plainly what is missing.
- People can also talk to departments directly. Don't ask them to go through you."""


async def _led(ctx: WorkspaceContext, task_id: UUID) -> Record:
    row = await fetch_one(
        ctx.conn,
        "select * from app.initiatives where lead_task_id = %s and tenant_id = %s",
        (task_id, ctx.tenant_id),
    )
    if row is None or row["finished_at"]:
        raise AppError(409, "initiative_closed", "This initiative has ended.")
    return Record.model_validate(row)


async def started_alone(ctx: WorkspaceContext, task_id: UUID) -> UUID | None:
    """The Chief, if it started this work without a person's yes."""
    row = await fetch_one(
        ctx.conn,
        "select i.chief_agent_id from app.work_items w join app.initiatives i"
        " on i.id = w.initiative_id where w.tenant_id = %s and w.task_id = %s"
        " and w.confirmed_by is null",
        (ctx.tenant_id, task_id),
    )
    return row["chief_agent_id"] if row else None


async def teammates(ctx: WorkspaceContext, task_id: UUID) -> dict[UUID, str]:
    """The AI employees whose finished work this work builds on. Nobody else can be asked."""
    rows = await fetch_all(
        ctx.conn,
        """
        with recursive before as (
          select d.depends_on_id as id from app.work_items w
            join app.work_item_dependencies d on d.work_item_id = w.id
          where w.tenant_id = %(tenant)s and w.task_id = %(task)s
          union
          select d.depends_on_id from before b
            join app.work_item_dependencies d on d.work_item_id = b.id)
        select a.id, a.display_name || ' (' || string_agg(t.title, '; ' order by w.position) || ')'
          as name
        from before b join app.work_items w on w.id = b.id and w.status = 'delivered'
          join app.tasks t on t.id = w.task_id join app.agents a on a.id = t.assignee_agent_id
        where a.status = 'active' and a.id is distinct from
          (select assignee_agent_id from app.tasks where id = %(task)s)
        group by a.id, a.display_name order by a.display_name
        """,
        {"tenant": ctx.tenant_id, "task": task_id},
    )
    return {row["id"]: row["name"] for row in rows}


# What they are told -------------------------------------------------------------------------


async def item_brief(ctx: WorkspaceContext, task_id: UUID, agent_id: UUID) -> list[str]:
    parts = []
    for message in await messages.inbox(ctx, task_id, agent_id):
        if message.kind == "handover":
            parts.append(
                f"Result from {message.sender_name}, {message.instruction}\n{message.context}"
            )
        elif message.kind == "guidance":
            parts.append(
                f"{message.sender_name}, who asked for this, wrote:\n{message.instruction}"
            )
        else:
            about = f"\nWhat you need to know: {message.context}" if message.context else ""
            parts.append(
                f"{message.sender_name} asks you for this:\n{message.instruction}{about}"
                f"\nWhat a good result is: {message.deliverable}"
            )
    if documents := await state.shared_documents(ctx, task_id, lead=False):
        parts.append(f"Files you may search for this work: {', '.join(documents.values())}")
    if team := await teammates(ctx, task_id):
        lines = "\n".join(f"- {name} (id {i})" for i, name in team.items())
        parts.append(f"Teammates you can ask about their finished work:\n{lines}")
    parts.append(
        "Do only your own part, and give the full result in the answer. Others may build on it."
        " If you can't go on without a person's decision or information, end with needs_person."
    )
    return parts


async def own_work(ctx: WorkspaceContext, task_id: UUID, agent_id: UUID) -> list[str]:
    """For a teammate that is asked something: its own finished work in the same initiative."""
    rows = await fetch_all(
        ctx.conn,
        "select t.title, e.result ->> 'summary' as summary, e.result ->> 'answer' as answer"
        " from app.tasks here join app.work_items w on w.tenant_id = here.tenant_id"
        " and w.initiative_id = here.initiative_id and w.status = 'delivered'"
        " join app.tasks t on t.id = w.task_id join app.executions e on e.id = w.execution_id"
        " where here.tenant_id = %s and here.id = %s and e.agent_id = %s order by w.position",
        (ctx.tenant_id, task_id, agent_id),
    )
    return [
        f"Your own finished work, {r['title']}:\n"
        + cut(f"{r['summary']}\n{r['answer']}", _LONGEST_RESULT)
        for r in rows
    ]


async def chief_brief(ctx: WorkspaceContext, task_id: UUID, chief: Agent) -> list[str]:
    record = await _led(ctx, task_id)
    limits = await settings.get(ctx)
    work = await state.items(ctx, record.id)
    parts = []
    if goals := await settings.objectives(ctx, active_only=True):
        lines = [
            f"- ({g.priority} priority) {g.title}"
            + (f", by {g.due_on}" if g.due_on else "")
            + (f": {g.details}" if g.details else "")
            for g in goals
        ]
        parts.append("The company's objectives:\n" + "\n".join(lines))
    parts.append(await _team(ctx, chief))
    if documents := await state.shared_documents(ctx, task_id, lead=True):
        lines = [f"- {name} (id {i})" for i, name in documents.items()]
        parts.append("Attached documents:\n" + "\n".join(lines))
    if record.playbook and not work:
        parts.append(await _playbook(ctx, record.playbook))
    said = [m for m in await messages.of_initiative(ctx, record.id) if m.initiative_id]
    lines = [
        f"{m.sender_name}: {cut(m.instruction, 4000)}"
        for m in said
        if m.kind in ("instruction", "reply")
    ]
    parts.append("Your conversation, oldest first:\n" + "\n\n".join(lines[-20:]))
    if work:
        lines = [
            f"[{i.key}] {i.title}. Owner: {i.owner_name or 'nobody'}. Status: {i.status}"
            + (", late" if i.is_late else "")
            + (f". Due on {i.due_on}" if i.due_on else "")
            + (f". After: {', '.join(i.depends_on)}" if i.depends_on else "")
            + (
                "\nResult: " + cut(f"{i.summary}\n{i.answer or ''}", _LONGEST_RESULT)
                if i.status == "delivered" and i.summary
                else "\nA person finished this. There is no written result."
                if i.status == "delivered"
                else ""
            )
            for i in work
        ]
        parts.append("The work so far:\n\n" + "\n\n".join(lines))
    if known := await issues.of_initiative(ctx, record.id):
        lines = [
            f"- ({i.kind}, {i.status}) {i.title}: {cut(i.details, 1000)}"
            + (f" Decided: {i.resolution}" if i.resolution else "")
            for i in known
        ]
        parts.append("Issues. Don't raise the same one again:\n" + "\n".join(lines))
    rounds = limits.max_rounds - record.round
    parts.append(
        f"Limits: {limits.max_items - len(work)} more pieces of work, {rounds} more plans,"
        f" {f'everything by {record.due_on}' if record.due_on else 'no final deadline'}."
    )
    if work and all(i.finished for i in work):
        parts.append(
            "All work has ended. Compare the results, raise what the leadership must know, and"
            " write the report with chief_report. If something essential is missing and there is a"
            " plan left, propose only that work instead."
        )
    return parts


async def _team(ctx: WorkspaceContext, chief: Agent) -> str:
    rows = await fetch_all(
        ctx.conn,
        "select a.id, a.display_name, a.job_title, a.biography, d.name as department"
        " from app.agents a left join app.departments d on d.id = a.department_id"
        " where a.tenant_id = %s and a.status = 'active' and a.id = any(%s)"
        " order by a.display_name",
        (ctx.tenant_id, list(colleagues(chief))),
    )
    if not rows:
        return "You have no active colleagues, so you can't pass work on. Say so if it is needed."
    lines = [
        f"- {r['display_name']}, {r['job_title']}, {r['department'] or 'no department'}"
        f" (id {r['id']}): {cut(r['biography'], 300)}"
        for r in rows
    ]
    return "Colleagues you can pass work to:\n" + "\n".join(lines)


async def _playbook(ctx: WorkspaceContext, code: str) -> str:
    playbook = PLAYBOOKS[code]
    names = {
        r["template_code"]: r["display_name"]
        for r in await fetch_all(
            ctx.conn,
            "select template_code, display_name from app.agents where tenant_id = %s"
            " and status = 'active' and template_code is not null order by created_at desc",
            (ctx.tenant_id,),
        )
    }
    lines = [
        f"- {s.key}: {names.get(s.template, 'the best colleague for it')}. {s.work}"
        + (f" After: {', '.join(s.after)}." if s.after else "")
        for s in playbook.steps
    ]
    return (
        f"The company's usual steps for: {playbook.name}. Fit them to this case. Leave out what"
        " isn't needed, and say so if nobody can do a step.\n" + "\n".join(lines)
    )


# The Chief's tools --------------------------------------------------------------------------


async def propose_plan(job: Job, body: Plan) -> Created:
    record = await _led(job.ctx, job.task_id)
    if found := await plans.propose(job.ctx, record, job.agent, body):
        raise AppError(422, "plan_refused", " ".join(found))
    return Created(
        id=str(record.id),
        message="Saved as a proposal. Nobody has started. Finish with submit_result.",
        evidence=[
            Evidence(type="note", id=str(record.id), label="A plan to look at", did="created")
        ],
    )


class RaiseIssue(BaseModel):
    kind: Literal["risk", "conflict", "decision"] = Field(
        description="conflict: departments contradict each other"
    )
    severity: Literal["normal", "high"]
    title: Title = Field(description="The problem in one line")
    details: Annotated[str, text(5000, 5)] = Field(
        description="For a conflict, what each side says. For a decision, the options."
    )
    item_keys: Annotated[list[Key], Field(max_length=20)] = Field(
        description="The pieces of work it is about. A conflict needs at least two."
    )


async def raise_issue(job: Job, body: RaiseIssue) -> Created:
    record = await _led(job.ctx, job.task_id)
    known = {i.key for i in await state.items(job.ctx, record.id)}
    if wrong := [k for k in body.item_keys if k not in known]:
        raise AppError(422, "unknown_work", f"There is no work called {', '.join(wrong)}.")
    if body.kind == "conflict" and len(set(body.item_keys)) < 2:
        raise AppError(422, "one_sided", "Name the pieces of work that contradict each other.")
    issue_id = await issues.raise_one(
        job.ctx,
        record.id,
        body.kind,
        body.title,
        body.details,
        severity=body.severity,
        about=body.item_keys,
        raised_by=job.agent.id,
    )
    return Created(
        id=str(issue_id),
        message="Raised. The person who asked sees it.",
        evidence=[Evidence(type="issue", id=str(issue_id), label=body.title, did="created")],
    )


async def write_report(job: Job, body: ReportBody) -> Created:
    record = await _led(job.ctx, job.task_id)
    if record.proposed_plan:
        raise AppError(409, "plan_open", "You proposed more work. Report when it has ended.")
    saved = await reports.write(job.ctx, record, job.execution_id, body)
    if isinstance(saved, str):
        raise AppError(422, "report_refused", saved)
    return Created(
        id=str(saved),
        message="Saved for review. Finish with submit_result.",
        evidence=[Evidence(type="draft", id=str(saved), label=body.headline, did="created")],
    )


class ReadProgress(BaseModel):
    pass


class InitiativeLine(BaseModel):
    title: str
    status: str
    due_on: str | None
    work: int
    finished: int
    blocked: int
    late: int
    open_issues: list[str]


class DepartmentLine(BaseModel):
    department: str
    open: int
    late: int
    blocked: int
    done_last_30_days: int


class Progress(Output):
    note: str = "Counted from the company's records just now."
    initiatives: list[InitiativeLine]
    tasks_by_department: list[DepartmentLine]


async def read_progress(job: Job, body: ReadProgress) -> Progress:
    """Only what the person who asked may see too."""
    who = {
        "tenant": job.ctx.tenant_id,
        "user": job.ctx.user_id,
        "all_work": job.ctx.can(Permission.EXECUTIONS_READ),
        "task": job.task_id,
    }
    initiatives = await fetch_all(
        job.ctx.conn,
        """
        select i.title, i.status, i.due_on::text as due_on, count(w.id) as work,
          count(w.id) filter (where w.finished_at is not null) as finished,
          count(w.id) filter (where w.status = 'blocked') as blocked,
          count(w.id) filter (where w.finished_at is null
            and t.due_on < (now() at time zone s.timezone)::date) as late,
          array(select x.title from app.initiative_issues x where x.tenant_id = i.tenant_id
            and x.initiative_id = i.id and x.status = 'open' order by x.created_at limit 10)
            as open_issues
        from app.initiatives i join app.company_settings s on s.tenant_id = i.tenant_id
          left join app.work_items w on w.initiative_id = i.id and w.tenant_id = i.tenant_id
          left join app.tasks t on t.id = w.task_id
        where i.tenant_id = %(tenant)s and (i.requested_by = %(user)s or %(all_work)s)
          and (i.finished_at is null or i.finished_at > now() - interval '7 days')
          and i.lead_task_id is distinct from %(task)s
        group by i.id, s.timezone order by i.created_at desc limit 30
        """,
        who,
    )
    departments = await fetch_all(
        job.ctx.conn,
        """
        select coalesce(d.name, 'No department') as department,
          count(*) filter (where t.status in ('open', 'in_progress')) as open,
          count(*) filter (where t.status in ('open', 'in_progress', 'blocked')
            and t.due_on < (now() at time zone s.timezone)::date) as late,
          count(*) filter (where t.status = 'blocked') as blocked,
          count(*) filter (where t.status = 'done'
            and t.completed_at > now() - interval '30 days') as done_last_30_days
        from app.tasks t join app.company_settings s on s.tenant_id = t.tenant_id
          left join app.departments d on d.id = t.department_id
        where t.tenant_id = %(tenant)s and t.daily_report_id is null
          and (t.initiative_id is null or t.created_by = %(user)s or %(all_work)s)
        group by d.name order by d.name nulls last limit 40
        """,
        who,
    )
    return Progress(
        initiatives=[InitiativeLine.model_validate(r) for r in initiatives],
        tasks_by_department=[DepartmentLine.model_validate(r) for r in departments],
    )


CHIEF_TOOLS = (
    Tool(
        code="chief.plan",
        version=1,
        name="Propose a plan",
        description="Propose which colleague does what, in which order and by when. It replaces"
        " your earlier proposal. Nothing starts until it is accepted.",
        kind="note",
        risk="low",
        permission=Permission.EXECUTIONS_START,
        input=Plan,
        output=Created,
        run=propose_plan,
        built_in=True,
        place="chief",
    ),
    Tool(
        code="chief.raise_issue",
        version=1,
        name="Raise an issue",
        description="Tell the leadership about a risk, a contradiction between departments or a"
        " decision they have to make.",
        kind="note",
        risk="low",
        permission=None,
        input=RaiseIssue,
        output=Created,
        run=raise_issue,
        built_in=True,
        place="chief",
    ),
    Tool(
        code="chief.report",
        version=1,
        name="Write the executive report",
        description="Bring all results together for the person who asked, when the work has ended.",
        kind="note",
        risk="low",
        permission=None,
        input=ReportBody,
        output=Created,
        run=write_report,
        built_in=True,
        place="chief",
    ),
    Tool(
        code="chief.progress",
        version=1,
        name="Read company progress",
        description="See how the other initiatives and each department's tasks are going.",
        kind="read",
        risk="low",
        permission=Permission.TASKS_READ,
        input=ReadProgress,
        output=Progress,
        run=read_progress,
        attempts=2,
        built_in=True,
        place="chief",
    ),
)
