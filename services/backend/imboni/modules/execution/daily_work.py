"""Writing a daily or weekly report inside a run: what the managers, CYRA and the Chief of Staff
are told, and the tools with which they submit. Each can only submit the one report its run was
started for."""

from typing import Any

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.core.errors import AppError
from imboni.modules.daily import reports
from imboni.modules.daily.executive import Executive, wrong_with_executive
from imboni.modules.daily.facts import Facts, written
from imboni.modules.daily.writing import (
    Briefing,
    ReportBody,
    WeeklyBody,
    wrong_with,
    wrong_with_briefing,
)
from imboni.modules.execution.base import Created, Evidence, Job, Tool

REPORTER = """\
You are writing today's report for the CEO. Imboni collected the facts below from the company's \
records. Each has a reference in square brackets and says how sure it is.
- Write only what the facts, or passages you find with your tools, support. Cite their references.
- Never invent an achievement, a transaction, a figure or a finished task. A quiet day gets a \
short report: say so plainly, and leave a list empty if there is nothing to say.
- Label every line. Use verified only for what the cited facts prove. If something is missing, \
incomplete or outdated, say why.
- Name what is overdue, off target or failed as a problem or a risk. Don't leave it out.
- A recommendation is something the CEO can say yes or no to. It isn't permission to do it.
- You are only reporting now. Don't start other work.
- Submit with report_submit. If it is refused, correct what it names. Then finish with \
submit_result and a one-line summary."""
INTERNAL = """\
This report is internal: it goes to {manager}, who brings what matters into the department's \
report. Say what you checked, on which authorised systems, what you found, and what waits for \
approval. Nobody may check a system that isn't authorised, so never suggest one was made."""
BRIEFER = """\
You are briefing the CEO on today's department reports, which you see below. You didn't write \
them and you can't write one for a department whose report is missing.
- Lead with what needs a decision. Highlight the most important risks and recommendations.
- Cite the report each point comes from, by its reference.
- Say where reports contradict each other or the records, and what each side says. Don't decide \
who is right.
- Never fill in what a missing report might have said.
- Submit with report_brief. If it is refused, correct what it names. Then finish with \
submit_result and a one-line summary."""

WEEKLY = """\
This is the report for the whole week, not for one day.
- Sum the week up. Don't list every small thing. The daily reports are there to remind you, but \
cite the records themselves where you can.
- Write developments: what changed this week that matters beyond single tasks.
- Write follow_up: one line for each earlier decision of the CEO (U references): what was done \
about it, with what result, and what is left. Say plainly if nothing was done.
- The priorities are for the coming week.
- Your recommendations go to the Chief of Staff, who weighs them for the executive report.
- Submit with report_week, not with another tool."""
EXECUTIVE = """\
You are writing the Weekly Executive Report for the CEO from the departments' weekly reports \
below. You didn't write those reports and you can't write one for a department that is missing.
- Check the reports against each other and against the records. What Imboni noticed is listed.
- Write one part for each submitted report, and cite its evidence, such as T1.C2. T1 alone is \
only what the department says.
- For each missing report (N references) say what the CEO can't judge because of it. Never guess \
what it might have said. Name the incomplete coverage among the issues.
- Label every line. Verified is only for what the cited records prove.
- A recommendation needs evidence, a responsible department, a benefit and a time. Put what \
nobody has shown into its assumptions. Rate its urgency and what depends on it honestly: Imboni \
puts them in order from your ratings.
- Look at what the departments say about earlier decisions, and at what still waits for the CEO.
- You are only reporting. Nothing you recommend is carried out by it.
- Submit with report_executive. If it is refused, correct what it names. Then finish with \
submit_result and a one-line summary."""


async def brief(ctx: WorkspaceContext, execution_id: Any) -> tuple[str, list[str]]:
    """The role, and what there is to write about."""
    report = await _own(ctx, execution_id)
    facts = Facts(**report["facts"])
    week = report["period"] == "week"
    if report["kind"] == "briefing" and week:
        about = f"The week to Sunday {report['report_date']}. {_covers(facts)}"
        return EXECUTIVE, [about, written(facts)]
    if report["kind"] == "briefing":
        parts = ["The reports that were submitted:\n\n" + written(facts)]
        return BRIEFER, parts
    role = REPORTER.replace("today's report", "this week's report") if week else REPORTER
    if week:
        role = role.replace("report_submit", "report_week") + "\n" + WEEKLY
    if report["kind"] == "internal":
        role += "\n" + INTERNAL.format(manager=await _manager(ctx, report))
    about = f"{'Week to Sunday' if week else 'Report for'} {report['report_date']}."
    return role, [f"{about} {_covers(facts)}", written(facts)]


def _covers(facts: Facts) -> str:
    return f"The facts cover {facts.since:%Y-%m-%d %H:%M} to {facts.until:%Y-%m-%d %H:%M} UTC."


async def _manager(ctx: WorkspaceContext, report: dict[str, Any]) -> str:
    rows = await fetch_all(
        ctx.conn,
        "select agent_name from app.daily_reports where tenant_id = %s and round_id = %s"
        " and department_id = %s and kind = 'department'",
        (ctx.tenant_id, report["round_id"], report["department_id"]),
    )
    return rows[0]["agent_name"] if rows else "the department's manager"


async def about(ctx: WorkspaceContext, task_id: Any) -> list[str]:
    """For a question about a report: what it said and the facts it was written on."""
    report = await reports.of_task(ctx, task_id)
    if report is None:
        return []
    body = report["body"]
    lines = [body["headline"], body["summary"]]
    for name, found in body.items():
        if isinstance(found, list) and found:
            lines.append(f"{name.replace('_', ' ')}:")
            lines += [f"- {_one(line)}" for line in found]
    facts = written(Facts(**report["facts"]))
    return [
        f"The report you submitted for {report['report_date']}:\n" + "\n".join(lines),
        "The facts it was written on:\n" + facts[:15_000],
        "This is a question about that report. The report itself never changes. If something in it"
        " was wrong or has changed since, say so.",
    ]


def _one(line: dict[str, Any]) -> str:
    """Any line of any report, as it was submitted."""
    words = next(line[k] for k in ("text", "action", "summary", "implication") if k in line)
    more = f" Why: {line['reason']}" if "reason" in line else ""
    points = "".join(f"\n  - {_one(p)}" for p in line.get("points", []))
    refs = line.get("refs") or [line.get("report") or line.get("department") or ""]
    return f"{words}{more} [{', '.join(filter(None, refs))}]{points}"


async def _own(ctx: WorkspaceContext, execution_id: Any) -> dict[str, Any]:
    report = await reports.of_run(ctx, execution_id)
    if report is None:
        raise AppError(409, "no_report", "This work doesn't write a report.")
    return report


async def submitted(ctx: WorkspaceContext, execution_id: Any) -> bool:
    return bool((await _own(ctx, execution_id))["status"] == "submitted")


async def _passages(ctx: WorkspaceContext, execution_id: Any) -> dict[str, dict[str, Any]]:
    """What a search in this same work really returned."""
    rows = await fetch_all(
        ctx.conn,
        "select output -> 'passages' as found from app.tool_calls where tenant_id = %s"
        " and execution_id = %s and tool = 'documents.search' and status = 'succeeded'",
        (ctx.tenant_id, execution_id),
    )
    return {p["ref"]: p for row in rows for p in row["found"] or []}


async def _save(job: Job, body: ReportBody | Briefing | Executive) -> Created:
    report = await _own(job.ctx, job.execution_id)
    if report["status"] == "submitted":
        raise AppError(409, "already_submitted", "This report has been submitted. Finish now.")
    facts = Facts(**report["facts"])
    sources: list[dict[str, Any]] = []
    if isinstance(body, Briefing):
        wrong = wrong_with_briefing(body, facts)
    elif isinstance(body, Executive):
        wrong = wrong_with_executive(body, facts)
    else:
        passages = await _passages(job.ctx, job.execution_id)
        wrong = wrong_with(body, facts, {ref: p["text"] for ref, p in passages.items()})
        cited = {
            ref
            for found in body.model_dump().values()
            if isinstance(found, list)
            for line in found
            for ref in line["refs"]
        }
        sources = [
            {k: p[k] for k in ("ref", "document_id", "document", "place")}
            for ref, p in passages.items()
            if ref in cited
        ]
    if wrong:
        raise AppError(422, "report_refused", " ".join(wrong[:12])[:4000])
    await reports.submit(job.ctx, report, body, sources)
    name = reports.label(
        report["kind"], report["department_name"], report["report_date"], report["period"]
    )
    return Created(
        id=str(report["id"]),
        message="Submitted. Finish with submit_result.",
        evidence=[Evidence(type="report", id=str(report["id"]), label=name, did="created")],
    )


async def submit_report(job: Job, body: ReportBody) -> Created:
    return await _save(job, body)


async def submit_briefing(job: Job, body: Briefing) -> Created:
    return await _save(job, body)


async def submit_week(job: Job, body: WeeklyBody) -> Created:
    return await _save(job, body)


async def submit_executive(job: Job, body: Executive) -> Created:
    return await _save(job, body)


def _tool(code: str, name: str, description: str, place: Any, body: Any, run: Any) -> Tool[Any]:
    model: type[BaseModel] = body
    return Tool(
        code=code,
        version=1,
        name=name,
        description=description,
        kind="note",
        risk="low",
        permission=None,
        input=model,
        output=Created,
        run=run,
        built_in=True,
        place=place,
    )


REPORT_TOOLS = (
    _tool(
        "report.submit",
        "Submit a daily report",
        "Submit your daily report. Imboni checks every reference and figure first and refuses"
        " what the facts don't support. After that it can't be changed.",
        "reporter",
        ReportBody,
        submit_report,
    ),
    _tool(
        "report.brief",
        "Submit the daily briefing",
        "Submit your briefing on the departments' reports. After that it can't be changed.",
        "briefer",
        Briefing,
        submit_briefing,
    ),
    _tool(
        "report.week",
        "Submit a weekly report",
        "Submit your weekly report. Imboni checks every reference and figure first and refuses"
        " what the facts don't support. After that it can't be changed.",
        "weekly",
        WeeklyBody,
        submit_week,
    ),
    _tool(
        "report.executive",
        "Submit the Weekly Executive Report",
        "Submit the executive report on the departments' weekly reports. Imboni checks every"
        " reference and figure first. After that it can't be changed.",
        "executive",
        Executive,
        submit_executive,
    ),
)
