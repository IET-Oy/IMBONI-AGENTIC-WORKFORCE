"""Where a report doesn't fit the records or another report. Plain comparisons, no AI."""

from typing import Any
from uuid import UUID

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.modules.daily.facts import Facts
from imboni.modules.daily.writing import ReportBody


def _some(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _alone(facts: Facts, body: ReportBody) -> list[str]:
    cited = {
        ref
        for name in ReportBody.model_fields
        if isinstance(found := getattr(body, name), list)
        for line in found
        for ref in line.refs
    }
    said = []
    if facts.overdue and not (body.problems or body.risks):
        late = _some(facts.overdue, "task is overdue", "tasks are overdue")
        said.append(f"{late}, but the report names no problem and no risk.")
    for flag, what in (
        ("off_target", "is off target"),
        ("failed", "failed"),
        ("serious", "is a serious open finding"),
    ):
        silent = [f.label for f in facts.items if f.flag == flag and f.ref not in cited]
        if silent:
            more = f" and {len(silent) - 3} more" if len(silent) > 3 else ""
            said.append(f"Not mentioned, but it {what}: {'; '.join(silent[:3])}{more}.")
    return said


async def compare(
    ctx: WorkspaceContext, reports: list[tuple[UUID, str, Facts, ReportBody]]
) -> dict[UUID, list[str]]:
    """For each report: id, department, facts and text."""
    found = {report_id: _alone(facts, body) for report_id, _, facts, body in reports}
    finished = {f.id for _, _, facts, _ in reports for f in facts.of("completed")}
    if not finished:
        return found
    rows: list[dict[str, Any]] = await fetch_all(
        ctx.conn,
        "select id::text, status from app.tasks where tenant_id = %s and id = any(%s::uuid[])"
        " and status <> 'done'",
        (ctx.tenant_id, list(finished)),
    )
    opened = {row["id"] for row in rows}
    unfinished = {
        f.id: name
        for _, name, facts, _ in reports
        for group in ("in_progress", "outstanding")
        for f in facts.of(group)
    }
    for report_id, name, facts, _ in reports:
        for f in facts.of("completed"):
            if f.id in opened:
                found[report_id].append(f"Reported as finished, but open again now: {f.label}.")
            other = unfinished.get(f.id)
            if other and other != name:
                found[report_id].append(f"Finished here, but still open for {other}: {f.label}.")
    return found
