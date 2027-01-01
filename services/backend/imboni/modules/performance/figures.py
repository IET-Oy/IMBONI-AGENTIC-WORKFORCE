"""Figures counted from the company's own records.

Each comes with what it was counted from, how, and what is missing. Without records there is no
figure: never a zero and never a guess. Nothing here adds figures up to one score.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.modules.workforce.catalogue import MeasureCode
from imboni.modules.workforce.profile import MEASURE_UNITS

Group = Literal["department", "agent"]
MEASURES: tuple[MeasureCode, ...] = get_args(MeasureCode)


@dataclass(frozen=True)
class Definition:
    name: str
    better: Literal["higher", "lower"]
    how: str
    # What the count is of.
    counted: str


DEFINITIONS: dict[MeasureCode, Definition] = {
    "tasks_completed": Definition(
        "Tasks completed", "higher", "Tasks that were finished in this period.", "tasks finished"
    ),
    "on_time_rate": Definition(
        "Completed on time",
        "higher",
        "Of the finished tasks with a due date, the share finished on or before that date.",
        "finished tasks with a due date",
    ),
    "first_time_rate": Definition(
        "Accepted first time",
        "higher",
        "Of the finished tasks that someone had to approve, the share that was never sent back.",
        "finished tasks that needed approval",
    ),
    "rework_rate": Definition(
        "Rework",
        "lower",
        "Of the finished tasks, the share that was sent back or opened again at least once.",
        "finished tasks",
    ),
    "response_hours": Definition(
        "Response time",
        "lower",
        "For tasks created in this period, the middle value (median) of the time until work on"
        " them started. Nights and weekends count too.",
        "tasks that were started",
    ),
    "approval_hours": Definition(
        "Approval delay",
        "lower",
        "For requests decided in this period, the middle value (median) of the time from asking"
        " to the decision.",
        "decided requests",
    ),
    "failure_rate": Definition(
        "Failed AI work",
        "lower",
        "Of the AI work that ended in this period, the share that failed. Work that a person"
        " stopped isn't counted.",
        "pieces of AI work that ended",
    ),
    "ai_cost": Definition(
        "AI cost",
        "lower",
        "What the AI requests of this period cost, estimated from the providers' list prices.",
        "AI requests",
    ),
    "cost_per_task": Definition(
        "AI cost per completed task",
        "lower",
        "The AI cost of this period divided by the tasks completed in it. The cost of work that"
        " isn't finished yet is included.",
        "tasks finished",
    ),
}


class MeasureResult(BaseModel):
    code: MeasureCode
    name: str
    unit: str
    better: Literal["higher", "lower"]
    how: str
    counted: str
    # None: there is nothing to count it from.
    value: float | None
    sample: int
    missing: list[str]
    # The same for the period it is compared with.
    before: float | None = None
    before_sample: int | None = None


@dataclass(frozen=True)
class Reach:
    """Whose records, and from which days where the company is."""

    timezone: str
    since: date
    until: date
    department_id: UUID | None = None
    agent_id: UUID | None = None

    def params(self, ctx: WorkspaceContext) -> dict[str, Any]:
        return {
            "tenant": ctx.tenant_id,
            "tz": self.timezone,
            "since": self.since,
            "until": self.until,
            "department": self.department_id,
            "agent": self.agent_id,
        }


def within(column: str) -> str:
    return (
        f"{column} >= (%(since)s::date::timestamp at time zone %(tz)s)"
        f" and {column} < ((%(until)s::date + 1)::timestamp at time zone %(tz)s)"
    )


def reach(alias: str, agent_column: str = "agent_id") -> str:
    return (
        f"{alias}.tenant_id = %(tenant)s"
        f" and (%(department)s::uuid is null or {alias}.department_id = %(department)s)"
        f" and (%(agent)s::uuid is null or {alias}.{agent_column} = %(agent)s)"
    )


ON_TIME = "(t.completed_at at time zone %(tz)s)::date <= t.due_on"
Counts = dict[str, Any]


async def count(
    ctx: WorkspaceContext, where: Reach, by: Group | None = None
) -> dict[UUID | None, Counts]:
    """The raw counts, for everything in reach or for each department or AI employee."""

    def key(alias: str, agent_column: str = "agent_id") -> str:
        if by is None:
            return "null::uuid"
        return f"{alias}.{'department_id' if by == 'department' else agent_column}"

    # Every part of these comes from this file.
    queries = (
        f"""select {key("t", "assignee_agent_id")} as key, count(*) as completed,
              count(t.due_on) as with_due, count(*) filter (where {ON_TIME}) as on_time,
              count(*) filter (where t.requires_approval) as reviewed,
              count(*) filter (where t.requires_approval and t.rework_count = 0) as first_time,
              count(*) filter (where t.rework_count > 0) as reworked
            from app.tasks t
            where t.daily_report_id is null and {reach("t", "assignee_agent_id")}
              and t.status = 'done'
              and {within("t.completed_at")} group by 1""",  # noqa: S608
        f"""select {key("t", "assignee_agent_id")} as key, count(t.started_at) as started,
              percentile_cont(0.5) within group (
                order by extract(epoch from t.started_at - t.created_at) / 3600)
                filter (where t.started_at is not null) as response_hours,
              count(*) filter (where t.started_at is null and t.status = 'open') as not_started,
              count(*) filter (where t.started_at is null
                and t.status not in ('open', 'cancelled')) as start_unknown
            from app.tasks t
            where t.daily_report_id is null and {reach("t", "assignee_agent_id")}
              and {within("t.created_at")} group by 1""",  # noqa: S608
        f"""select {key("a")} as key, count(*) as decided,
              percentile_cont(0.5) within group (
                order by extract(epoch from a.decided_at - a.created_at) / 3600) as approval_hours
            from app.approvals a where {reach("a")} and a.decided_by is not null
              and {within("a.decided_at")} group by 1""",  # noqa: S608
        f"""select {key("a")} as key, count(*) as undecided from app.approvals a
            where {reach("a")} and a.status = 'pending' group by 1""",  # noqa: S608
        f"""select {key("e")} as key, count(*) filter (where e.status <> 'cancelled') as ended,
              count(*) filter (where e.status = 'failed') as failed,
              count(*) filter (where e.status = 'cancelled') as stopped
            from app.executions e where {reach("e")} and {within("e.finished_at")}
            group by 1""",  # noqa: S608
        f"""select {key("r")} as key, count(*) as requests,
              coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0) / 1e6 as cost,
              count(*) filter (where r.cost_micros is null) as cost_unknown,
              count(*) filter (where r.simulated) as simulated
            from app.ai_requests r where {reach("r")} and {within("r.created_at")}
            group by 1""",  # noqa: S608
    )
    found: dict[UUID | None, Counts] = {}
    for query in queries:
        for row in await fetch_all(ctx.conn, query, where.params(ctx)):
            found.setdefault(row["key"], {}).update(row)
    return found


def _share(part: int, whole: int) -> float | None:
    return 100 * part / whole if whole else None


def _some(number: int, one: str, many: str) -> list[str]:
    return [f"{number} {one if number == 1 else many}."] if number else []


def work_out(code: MeasureCode, counts: Counts) -> tuple[float | None, int, list[str]]:
    """The value, what it was counted from, and what is missing."""

    def n(name: str) -> int:
        return int(counts.get(name) or 0)

    completed, cost, requests = n("completed"), float(counts.get("cost") or 0), n("requests")
    unknown = _some(
        n("cost_unknown"),
        "request has no reported cost. The highest it could be is counted",
        "requests have no reported cost. The highest it could be is counted",
    ) + _some(
        n("simulated"),
        "request went to a test stand-in, so its cost isn't real",
        "requests went to a test stand-in, so their cost isn't real",
    )
    match code:
        case "tasks_completed":
            return float(completed), completed, []
        case "on_time_rate":
            without = completed - n("with_due")
            missing = _some(
                without, "finished task has no due date", "finished tasks have no due date"
            )
            return _share(n("on_time"), n("with_due")), n("with_due"), missing
        case "first_time_rate":
            without = completed - n("reviewed")
            missing = _some(
                without, "finished task needed no approval", "finished tasks needed no approval"
            )
            return _share(n("first_time"), n("reviewed")), n("reviewed"), missing
        case "rework_rate":
            return _share(n("reworked"), completed), completed, []
        case "response_hours":
            missing = _some(
                n("not_started"), "task hasn't been started yet", "tasks haven't been started yet"
            ) + _some(
                n("start_unknown"),
                "older task has no recorded start",
                "older tasks have no recorded start",
            )
            return _number(counts.get("response_hours")), n("started"), missing
        case "approval_hours":
            missing = _some(
                n("undecided"),
                "request still waits for a decision",
                "requests still wait for a decision",
            )
            return _number(counts.get("approval_hours")), n("decided"), missing
        case "failure_rate":
            missing = _some(n("stopped"), "was stopped by a person", "were stopped by a person")
            return _share(n("failed"), n("ended")), n("ended"), missing
        case "ai_cost":
            return cost if requests else None, requests, unknown
        case "cost_per_task":
            value = cost / completed if completed and requests else None
            return value, completed, unknown


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


def results(counts: Counts, before: Counts | None) -> list[MeasureResult]:
    found = []
    for code in MEASURES:
        known = DEFINITIONS[code]
        value, sample, missing = work_out(code, counts)
        earlier = work_out(code, before) if before is not None else None
        found.append(
            MeasureResult(
                code=code,
                name=known.name,
                unit=MEASURE_UNITS[code],
                better=known.better,
                how=known.how,
                counted=known.counted,
                value=value,
                sample=sample,
                missing=missing,
                before=earlier[0] if earlier else None,
                before_sample=earlier[1] if earlier else None,
            )
        )
    return found
