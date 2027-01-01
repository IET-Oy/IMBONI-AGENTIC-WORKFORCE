"""Writing a daily report inside a run: what the managers, CYRA and the Chief are told, and the
tools with which they submit. Each can only submit the one report its run was started for."""

from typing import Any

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.core.errors import AppError
from imboni.modules.daily import reports
from imboni.modules.daily.facts import Facts, written
from imboni.modules.daily.writing import (
    Briefing,
    ReportBody,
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


async def brief(ctx: WorkspaceContext, execution_id: Any) -> tuple[str, list[str]]:
    """The role, and what there is to write about."""
    report = await _own(ctx, execution_id)
    facts = Facts(**report["facts"])
    if report["kind"] == "briefing":
        parts = ["The reports that were submitted:\n\n" + written(facts)]
        return BRIEFER, parts
    role = REPORTER
    if report["kind"] == "internal":
        role += "\n" + INTERNAL.format(manager=await _manager(ctx, report))
    period = f"{facts.since:%Y-%m-%d %H:%M} to {facts.until:%Y-%m-%d %H:%M} UTC"
    return role, [f"Report for {report['report_date']}. The facts cover {period}.", written(facts)]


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
            lines += [f"- {line['text']} [{', '.join(line['refs'])}]" for line in found]
    facts = written(Facts(**report["facts"]))
    return [
        f"The report you submitted for {report['report_date']}:\n" + "\n".join(lines),
        "The facts of that day:\n" + facts[:15_000],
        "This is a question about that report. The report itself never changes. If something in it"
        " was wrong or has changed since, say so.",
    ]


async def _own(ctx: WorkspaceContext, execution_id: Any) -> dict[str, Any]:
    report = await reports.of_run(ctx, execution_id)
    if report is None:
        raise AppError(409, "no_report", "This work doesn't write a daily report.")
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


async def _save(job: Job, body: ReportBody | Briefing) -> Created:
    report = await _own(job.ctx, job.execution_id)
    if report["status"] == "submitted":
        raise AppError(409, "already_submitted", "This report has been submitted. Finish now.")
    facts = Facts(**report["facts"])
    sources: list[dict[str, Any]] = []
    if isinstance(body, Briefing):
        wrong = wrong_with_briefing(body, facts)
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
    name = reports.label(report["kind"], report["department_name"], report["report_date"])
    return Created(
        id=str(report["id"]),
        message="Submitted. Finish with submit_result.",
        evidence=[Evidence(type="report", id=str(report["id"]), label=name, did="created")],
    )


async def submit_report(job: Job, body: ReportBody) -> Created:
    return await _save(job, body)


async def submit_briefing(job: Job, body: Briefing) -> Created:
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
)
