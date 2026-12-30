"""KPIs against their targets. Imboni counts some itself. For the rest, people record results
together with where they come from. A recorded result is never changed: a newer one for the same
day corrects it."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.performance import figures
from imboni.modules.performance.figures import Group, Reach
from imboni.modules.workforce import agents, departments
from imboni.modules.workforce.catalogue import KpiPeriod, MeasureCode
from imboni.modules.workforce.profile import Kpi

# running: a total that can still reach its target. not_comparable: the target isn't a number.
KpiState = Literal["on_target", "off_target", "running", "no_data", "not_comparable"]
_TOTALS: tuple[MeasureCode, ...] = ("tasks_completed", "ai_cost")


class KpiStatus(BaseModel):
    owner_type: Group
    owner_id: UUID
    owner_name: str
    kpi_id: UUID
    name: str
    target: str
    period: KpiPeriod
    period_start: date
    measure: MeasureCode | None
    goal: float | None
    direction: Literal["at_least", "at_most"]
    unit: str
    value: float | None
    state: KpiState
    note: str
    can_record: bool


class RecordKpiResult(BaseModel):
    department_id: UUID | None = None
    agent_id: UUID | None = None
    kpi_id: UUID
    value: Annotated[float, Field(ge=-1e12, le=1e12)]
    measured_on: date
    # Where the figure comes from, so that others can check it.
    source: Annotated[str, text(500, 2)]

    @model_validator(mode="after")
    def _one_owner(self) -> Self:
        if (self.department_id is None) == (self.agent_id is None):
            raise ValueError("Choose a department or an AI employee")
        return self


class KpiResult(BaseModel):
    id: UUID
    kpi_name: str
    value: float
    measured_on: date
    source: str
    recorded_by_name: str
    created_at: datetime


@dataclass(frozen=True)
class Owner:
    type: Group
    id: UUID
    name: str
    department_id: UUID | None
    kpis: list[Kpi]


def period_start(period: KpiPeriod, today: date) -> date:
    match period:
        case "daily":
            return today
        case "weekly":
            return today - timedelta(days=today.weekday())
        case "monthly":
            return today.replace(day=1)
        case "quarterly":
            return today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
        case "yearly":
            return today.replace(month=1, day=1)


async def owners(
    ctx: WorkspaceContext, department_id: UUID | None, agent_id: UUID | None
) -> list[Owner]:
    """The company: all departments. A department: itself and its AI employees."""
    rows = await fetch_all(
        ctx.conn,
        """
        select 'department' as type, id, name, id as department_id, config -> 'kpis' as kpis
        from app.departments where tenant_id = %(tenant)s and status = 'active'
          and %(agent)s::uuid is null and (%(department)s::uuid is null or id = %(department)s)
        union all
        select 'agent', id, display_name, department_id, config -> 'kpis'
        from app.agents where tenant_id = %(tenant)s and status <> 'archived'
          and (id = %(agent)s or (%(agent)s::uuid is null and department_id = %(department)s))
        order by 1 desc, 3
        """,
        {"tenant": ctx.tenant_id, "department": department_id, "agent": agent_id},
    )
    return [Owner(**{**row, "kpis": _kpis(row["kpis"])}) for row in rows if row["kpis"]]


def _kpis(saved: list[dict[str, Any]]) -> list[Kpi]:
    # The same way as when a profile is read, so that ids are the same.
    return departments.DepartmentConfig.model_validate({"kpis": saved}).kpis


def _judge(kpi: Kpi, value: float) -> tuple[KpiState, str]:
    if kpi.goal is None:
        return "not_comparable", "The target isn't a number, so a person has to judge it."
    met = value >= kpi.goal if kpi.direction == "at_least" else value <= kpi.goal
    if not met and kpi.direction == "at_least" and kpi.measure in _TOTALS:
        return "running", "The period isn't over, so this can still grow."
    return ("on_target" if met else "off_target"), ""


async def _latest(ctx: WorkspaceContext, found: list[Owner]) -> dict[tuple[UUID, UUID], Any]:
    rows = await fetch_all(
        ctx.conn,
        "select distinct on (coalesce(department_id, agent_id), kpi_id)"
        " coalesce(department_id, agent_id) as owner, kpi_id, value, measured_on, source"
        " from app.kpi_results where tenant_id = %s"
        " and (department_id = any(%s) or agent_id = any(%s))"
        " order by coalesce(department_id, agent_id), kpi_id, measured_on desc, created_at desc",
        (ctx.tenant_id, [o.id for o in found], [o.id for o in found]),
    )
    return {(row["owner"], row["kpi_id"]): row for row in rows}


async def status(
    ctx: WorkspaceContext,
    timezone: str,
    today: date,
    department_id: UUID | None,
    agent_id: UUID | None,
) -> list[KpiStatus]:
    """Each KPI over its own period that runs now."""
    found = await owners(ctx, department_id, agent_id)
    wanted = {(o.type, k.period) for o in found for k in o.kpis if k.measure}
    counted = {
        (kind, period): await figures.count(
            ctx, Reach(timezone, period_start(period, today), today), kind
        )
        for kind, period in wanted
    }
    recorded = await _latest(ctx, found)
    lines = []
    for owner in found:
        manage = (
            Permission.DEPARTMENTS_MANAGE
            if owner.type == "department"
            else Permission.AGENTS_MANAGE
        )
        for kpi in owner.kpis:
            assert kpi.id is not None  # noqa: S101 - set when it is read
            start = period_start(kpi.period, today)
            value: float | None = None
            state: KpiState = "no_data"
            if kpi.measure:
                counts = counted[owner.type, kpi.period].get(owner.id, {})
                value, sample, missing = figures.work_out(kpi.measure, counts)
                note = " ".join(missing)
                if value is not None:
                    state, judged = _judge(kpi, value)
                    about = figures.DEFINITIONS[kpi.measure].counted
                    note = f"Counted from {sample} {about}. {judged} {note}".strip()
                else:
                    note = f"Nothing to count yet in this period. {note}".strip()
            elif last := recorded.get((owner.id, kpi.id)):
                if last["measured_on"] >= start:
                    value = float(last["value"])
                    state, judged = _judge(kpi, value)
                    note = f"Recorded for {last['measured_on']}. Source: {last['source']} {judged}"
                else:
                    note = f"No result for this period. The last one is of {last['measured_on']}."
            else:
                note = "Nobody has recorded a result yet."
            lines.append(
                KpiStatus(
                    owner_type=owner.type,
                    owner_id=owner.id,
                    owner_name=owner.name,
                    kpi_id=kpi.id,
                    name=kpi.name,
                    target=kpi.target,
                    period=kpi.period,
                    period_start=start,
                    measure=kpi.measure,
                    goal=kpi.goal,
                    direction=kpi.direction,
                    unit=kpi.unit,
                    value=value,
                    state=state,
                    note=" ".join(note.split()),
                    can_record=kpi.measure is None and ctx.can_in(manage, owner.department_id),
                )
            )
    return lines


async def record(ctx: WorkspaceContext, body: RecordKpiResult) -> KpiResult:
    ctx = await lock_workspace(ctx)
    if body.department_id:
        ctx.require_in(Permission.DEPARTMENTS_MANAGE, body.department_id)
        place = await departments.get(ctx, body.department_id)
        name, kpis = place.name, place.kpis
    else:
        assert body.agent_id is not None  # noqa: S101 - checked by the model
        agent = await agents.get(ctx, body.agent_id)
        ctx.require_in(Permission.AGENTS_MANAGE, agent.department_id)
        name, kpis = agent.display_name, agent.kpis
    kpi = next((k for k in kpis if k.id == body.kpi_id), None)
    if kpi is None:
        raise AppError(404, "kpi_not_found", "This KPI no longer exists.")
    if kpi.measure:
        raise AppError(409, "kpi_measured", "Imboni counts this one itself.")
    today = await fetch_one(
        ctx.conn,
        "select (now() at time zone timezone)::date as day from app.company_settings"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    if today and body.measured_on > today["day"]:
        raise AppError(422, "in_the_future", "The date can't be in the future.")
    row = await fetch_one(
        ctx.conn,
        "insert into app.kpi_results (tenant_id, department_id, agent_id, kpi_id, kpi_name, value,"
        " measured_on, source, recorded_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " returning id",
        (
            ctx.tenant_id,
            body.department_id,
            body.agent_id,
            body.kpi_id,
            kpi.name,
            body.value,
            body.measured_on,
            body.source,
            ctx.user_id,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "kpi_result.recorded",
        target_type="kpi_result",
        target_id=row["id"],
        target_label=f"{name}: {kpi.name}",
        details={
            "value": body.value,
            "measured_on": str(body.measured_on),
            "source": body.source,
        },
    )
    saved = await fetch_one(
        ctx.conn, _RESULTS + " and k.id = %(id)s", {"tenant": ctx.tenant_id, "id": row["id"]}
    )
    return KpiResult.model_validate(saved)


_RESULTS = """
    select k.*, coalesce(nullif(u.full_name, ''), u.email, 'Former member') as recorded_by_name
    from app.kpi_results k left join app.users u on u.id = k.recorded_by
    where k.tenant_id = %(tenant)s
"""


async def history(
    ctx: WorkspaceContext, paging: PageParams, kpi_id: UUID, owner_id: UUID
) -> Page[KpiResult]:
    return await paginate(
        ctx.conn,
        KpiResult,
        _RESULTS + " and k.kpi_id = %(kpi)s and coalesce(k.department_id, k.agent_id) = %(owner)s",
        {"tenant": ctx.tenant_id, "kpi": kpi_id, "owner": owner_id},
        order="measured_on desc, created_at desc",
        paging=paging,
    )
