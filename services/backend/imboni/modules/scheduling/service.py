"""Everything that runs by itself, in one list with one record for each execution.

Reports, information requests and workflows keep their own settings. The database follows those, so
this list can't say anything else. Custom schedules are made and changed here."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.daily import settings as daily
from imboni.modules.daily import weeks
from imboni.modules.scheduling import plans
from imboni.modules.scheduling.plans import SaveSchedule, ScheduledTask, ScheduleEvent, ScheduleTime
from imboni.modules.tenancy import calendar
from imboni.modules.tenancy.calendar import Calendar
from imboni.modules.workforce import departments

Kind = Literal["daily_reports", "weekly_reports", "information", "workflow", "custom"]
Status = Literal["active", "paused", "inactive"]
RunStatus = Literal[
    "waiting", "running", "retrying", "succeeded", "failed", "skipped", "missed", "cancelled"
]
RunView = Literal["all", "going", "succeeded", "failed", "missed", "skipped"]
# Only a guard against mistakes. What the work costs is limited by the plan and the AI budgets.
MOST = 100


class LastRun(BaseModel):
    id: UUID
    status: RunStatus
    due_at: datetime


class ScheduleSummary(BaseModel):
    id: UUID
    kind: Kind
    name: str
    status: Status
    version: int
    when: str
    what: str
    next_at: datetime | None
    agent_id: UUID | None
    agent_name: str | None
    workflow_id: UUID | None
    owner_name: str | None
    # Why Imboni paused it by itself.
    pause_reason: str
    last_run: LastRun | None
    can_edit: bool


class ScheduleNumbers(BaseModel):
    """Of the last 30 days."""

    active: int
    going: int
    succeeded: int
    failed: int
    missed: int


class Schedules(BaseModel):
    timezone: str
    numbers: ScheduleNumbers
    items: list[ScheduleSummary]


class ScheduleVersion(BaseModel):
    number: int
    name: str
    when: str
    what: str
    created_by_name: str | None
    created_at: datetime


class ScheduleDetail(ScheduleSummary):
    # What to change. Only custom schedules have it.
    plan: SaveSchedule | None
    versions: list[ScheduleVersion]


class SetScheduleStatus(BaseModel):
    status: Status


class Delivery(BaseModel):
    """What became of the news about an execution."""

    told: int
    emails_waiting: int
    emails_sent: int
    emails_failed: int


class ScheduleRun(BaseModel):
    id: UUID
    schedule_id: UUID
    schedule_name: str
    kind: Kind
    version: int
    started_by: Literal["schedule", "event", "person"]
    agent_id: UUID | None
    agent_name: str | None
    timezone: str
    due_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    status: RunStatus
    retries: int
    # When it is tried again.
    next_try_at: datetime | None
    error: str
    result: str
    report_date: str | None
    report_period: Literal["day", "week"] | None
    workflow_run_id: UUID | None
    task_id: UUID | None
    execution_id: UUID | None
    report_id: UUID | None
    delivery: Delivery


class RunLog(BaseModel):
    status: RunStatus
    message: str
    created_at: datetime


class ScheduleRunDetail(ScheduleRun):
    when: str
    what: str
    log: list[RunLog]


_SELECT = """
    select s.*, a.display_name as agent_name,
      case when s.owner_id is not null
        then coalesce(nullif(u.full_name, ''), u.email, 'Former member') end as owner_name,
      (select min(w.due_at) from app.workflow_starts w where w.tenant_id = s.tenant_id
        and w.workflow_id = s.workflow_id and w.kind = 'schedule' and w.status = 'waiting')
        as workflow_next_at,
      (select jsonb_build_object('id', r.id, 'status', r.status, 'due_at', r.due_at)
        from app.schedule_runs r where r.tenant_id = s.tenant_id and r.schedule_id = s.id
        order by r.due_at desc, r.created_at desc limit 1) as last_run
    from app.schedules s left join app.agents a on a.id = s.agent_id
      left join app.users u on u.id = s.owner_id
    where s.tenant_id = %(tenant)s
"""


async def _view(ctx: WorkspaceContext, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nexts: dict[str, datetime | None] = {}
    kinds = {row["kind"] for row in rows if row["status"] == "active"}
    if "daily_reports" in kinds:
        nexts["daily_reports"] = (await daily.get(ctx)).next_at
    if "weekly_reports" in kinds:
        nexts["weekly_reports"] = (await weeks.get_settings(ctx)).next_at
    if "information" in kinds:
        row = await fetch_one(
            ctx.conn,
            "select work_start from app.company_settings where tenant_id = %s",
            (ctx.tenant_id,),
        )
        assert row is not None  # noqa: S101 - every company has settings
        morning = calendar.Timing("day", f"{row['work_start']:%H:%M}", day_off="skip")
        days = await calendar.load(ctx)
        nexts["information"] = calendar.next_due(morning, datetime.now(UTC), days)
    return [
        {
            **row,
            "when": plans.when(row["kind"], row["definition"]),
            "what": plans.what(row["kind"], row["definition"]),
            "next_at": (
                nexts.get(row["kind"]) or row["workflow_next_at"] or row["next_at"]
                if row["status"] == "active"
                else None
            ),
            "can_edit": row["kind"] == "custom" and _may_edit(ctx, row["definition"]),
        }
        for row in rows
    ]


def _may_edit(ctx: WorkspaceContext, definition: dict[str, Any]) -> bool:
    return ctx.can_in(Permission.WORKFLOWS_MANAGE, _department(definition))


def _department(definition: dict[str, Any]) -> UUID | None:
    found = definition["action"].get("department_id")
    return UUID(found) if found else None


async def overview(ctx: WorkspaceContext) -> Schedules:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " order by s.kind = 'custom' desc, s.status <> 'active', lower(s.name)",
        {"tenant": ctx.tenant_id},
    )
    numbers = await fetch_one(
        ctx.conn,
        "select (select count(*) from app.schedules s where s.tenant_id = %(tenant)s"
        "   and s.status = 'active') as active,"
        " count(*) filter (where finished_at is null) as going,"
        " count(*) filter (where status = 'succeeded') as succeeded,"
        " count(*) filter (where status = 'failed') as failed,"
        " count(*) filter (where status = 'missed') as missed"
        " from app.schedule_runs where tenant_id = %(tenant)s"
        " and due_at > now() - interval '30 days'",
        {"tenant": ctx.tenant_id},
    )
    return Schedules.model_validate(
        {
            "timezone": (await calendar.load(ctx)).timezone,
            "numbers": numbers,
            "items": await _view(ctx, [dict(row) for row in rows]),
        }
    )


async def row_of(ctx: WorkspaceContext, schedule_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, _SELECT + " and s.id = %(id)s", {"tenant": ctx.tenant_id, "id": schedule_id}
    )
    if row is None:
        raise AppError(404, "schedule_not_found", "Schedule not found.")
    return dict(row)


async def get(ctx: WorkspaceContext, schedule_id: UUID) -> ScheduleDetail:
    row = (await _view(ctx, [await row_of(ctx, schedule_id)]))[0]
    versions = await fetch_all(
        ctx.conn,
        "select v.*, case when v.created_by is not null"
        " then coalesce(nullif(u.full_name, ''), u.email, 'Former member') end as created_by_name"
        " from app.schedule_versions v left join app.users u on u.id = v.created_by"
        " where v.tenant_id = %s and v.schedule_id = %s order by v.number desc limit 50",
        (ctx.tenant_id, schedule_id),
    )
    return ScheduleDetail.model_validate(
        {
            **row,
            "plan": row["definition"] if row["kind"] == "custom" else None,
            "versions": [
                {
                    **v,
                    "when": plans.when(row["kind"], v["definition"]),
                    "what": plans.what(row["kind"], v["definition"]),
                }
                for v in versions
            ],
        }
    )


# Custom schedules ------------------------------------------------------------------------------


async def _check(ctx: WorkspaceContext, plan: SaveSchedule) -> datetime | None:
    """Everything is checked again each time it runs. Returns when that is next."""
    missing = [p for p in plans.needs(plan) if not ctx.can(p)]
    if missing:
        raise not_allowed(f"Your own role doesn't allow this ({', '.join(sorted(missing))}).")
    department = plan.action.department_id if isinstance(plan.action, ScheduledTask) else None
    ctx.require_in(Permission.WORKFLOWS_MANAGE, department)
    if isinstance(plan.action, ScheduledTask):
        await departments.require_open(ctx, department)
        who = plan.action.assignee_agent_id or plan.action.assignee_member_id
        table = "agents" if plan.action.assignee_agent_id else "memberships"
        found = await fetch_one(
            ctx.conn,
            f"select 1 from app.{table} where id = %s and tenant_id = %s"  # noqa: S608 - one of two
            " and status = 'active'",
            (who, ctx.tenant_id),
        )
        if found is None:
            raise AppError(
                422, "invalid_reference", "Choose an active person or AI employee of this company."
            )
    people = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.memberships where tenant_id = %s and id = any(%s)"
        " and status = 'active'",
        (ctx.tenant_id, plan.tell),
    )
    if people is None or people["n"] != len(set(plan.tell)):
        raise AppError(422, "invalid_reference", "Choose active members of this company.")
    if isinstance(plan.trigger, ScheduleEvent):
        return None
    return next_time(plan, datetime.now(UTC), await calendar.load(ctx))


def next_time(plan: SaveSchedule, after: datetime, days: Calendar) -> datetime:
    assert isinstance(plan.trigger, ScheduleTime)  # noqa: S101 - the callers look first
    return calendar.next_due(plan.trigger.timing(), after, days)


def _columns(ctx: WorkspaceContext, plan: SaveSchedule, next_at: datetime | None) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "name": plan.name,
        "definition": Jsonb(plan.model_dump(mode="json")),
        "agent": plan.action.assignee_agent_id if isinstance(plan.action, ScheduledTask) else None,
        "event": plan.trigger.event if isinstance(plan.trigger, ScheduleEvent) else None,
        "next": next_at,
    }


async def create(ctx: WorkspaceContext, body: SaveSchedule) -> ScheduleDetail:
    ctx = await lock_workspace(ctx, Permission.WORKFLOWS_MANAGE)
    next_at = await _check(ctx, body)
    await _require_room(ctx)
    row = await fetch_one(
        ctx.conn,
        "insert into app.schedules (tenant_id, kind, name, definition, owner_id, agent_id,"
        " event_kind, next_at, check_at) values (%(tenant)s, 'custom', %(name)s, %(definition)s,"
        " %(user)s, %(agent)s, %(event)s, %(next)s, %(next)s) returning id",
        _columns(ctx, body, next_at),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await _save_version(ctx, row["id"], 1, body)
    await _record(ctx, "schedule.created", row["id"], body.name)
    return await get(ctx, row["id"])


async def _require_room(ctx: WorkspaceContext) -> None:
    row = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.schedules where tenant_id = %s and kind = 'custom'"
        " and status = 'active'",
        (ctx.tenant_id,),
    )
    if row and row["n"] >= MOST:
        raise AppError(409, "too_many_schedules", f"At most {MOST} schedules can be active.")


async def _save_version(
    ctx: WorkspaceContext, schedule_id: UUID, number: int, plan: SaveSchedule
) -> None:
    await ctx.conn.execute(
        "insert into app.schedule_versions (tenant_id, schedule_id, number, name, definition,"
        " created_by) values (%s, %s, %s, %s, %s, %s)",
        (
            ctx.tenant_id,
            schedule_id,
            number,
            plan.name,
            Jsonb(plan.model_dump(mode="json")),
            ctx.user_id,
        ),
    )


async def _editable(
    ctx: WorkspaceContext, schedule_id: UUID
) -> tuple[WorkspaceContext, dict[str, Any]]:
    ctx = await lock_workspace(ctx, Permission.WORKFLOWS_MANAGE)
    row = await row_of(ctx, schedule_id)
    if row["kind"] != "custom":
        raise AppError(
            409, "built_in", "This schedule follows its own settings. Change it on its own page."
        )
    if not _may_edit(ctx, row["definition"]):
        raise not_allowed()
    return ctx, row


async def update(ctx: WorkspaceContext, schedule_id: UUID, body: SaveSchedule) -> ScheduleDetail:
    """A new version. What is going on is finished by the old one. From now on it works for the
    person who changed it: nobody can write orders for someone else's rights."""
    ctx, row = await _editable(ctx, schedule_id)
    next_at = await _check(ctx, body)
    if row["status"] != "active":
        next_at = None
    await ctx.conn.execute(
        "update app.schedules set name = %(name)s, definition = %(definition)s,"
        " version = version + 1, owner_id = %(user)s, agent_id = %(agent)s,"
        " event_kind = %(event)s, next_at = %(next)s, check_at = %(next)s, replan = false,"
        " pause_reason = '' where id = %(id)s and tenant_id = %(tenant)s",
        {**_columns(ctx, body, next_at), "id": schedule_id},
    )
    await ctx.conn.execute(
        "update app.schedule_runs set status = 'skipped', finished_at = now(), check_at = null,"
        " error = 'The schedule was changed.' where tenant_id = %s and schedule_id = %s"
        " and finished_at is null and execution_id is null",
        (ctx.tenant_id, schedule_id),
    )
    await _save_version(ctx, schedule_id, row["version"] + 1, body)
    await _record(ctx, "schedule.updated", schedule_id, body.name, {"version": row["version"] + 1})
    return await get(ctx, schedule_id)


async def set_status(
    ctx: WorkspaceContext, schedule_id: UUID, body: SetScheduleStatus
) -> ScheduleDetail:
    """Moments that pass while it is paused don't count as missed."""
    ctx, row = await _editable(ctx, schedule_id)
    if row["status"] == body.status:
        return await get(ctx, schedule_id)
    next_at = None
    if body.status == "active":
        next_at = await _check(ctx, SaveSchedule.model_validate(row["definition"]))
        await _require_room(ctx)
        await ctx.conn.execute(
            "update app.schedules set owner_id = %s where id = %s and tenant_id = %s",
            (ctx.user_id, schedule_id, ctx.tenant_id),
        )
    await stop(ctx, schedule_id, body.status, next_at=next_at)
    done = {"active": "resumed", "paused": "paused", "inactive": "deactivated"}[body.status]
    await _record(ctx, f"schedule.{done}", schedule_id, row["name"])
    return await get(ctx, schedule_id)


async def stop(
    scope: Scope,
    schedule_id: UUID,
    status: Status,
    *,
    next_at: datetime | None = None,
    reason: str = "",
) -> None:
    await scope.conn.execute(
        "update app.schedules set status = %s, next_at = %s, check_at = %s, replan = false,"
        " pause_reason = %s where id = %s and tenant_id = %s",
        (status, next_at, next_at, reason[:500], schedule_id, scope.tenant_id),
    )
    if status != "active":
        await scope.conn.execute(
            "update app.schedule_runs set status = 'skipped', finished_at = now(), check_at = null,"
            " error = 'The schedule was paused.' where tenant_id = %s and schedule_id = %s"
            " and status = 'waiting'",
            (scope.tenant_id, schedule_id),
        )


async def run_now(ctx: WorkspaceContext, schedule_id: UUID) -> ScheduleRunDetail:
    ctx, row = await _editable(ctx, schedule_id)
    plan = SaveSchedule.model_validate(row["definition"])
    if isinstance(plan.trigger, ScheduleEvent):
        raise AppError(409, "needs_event", "This one waits for something to happen.")
    if row["status"] != "active":
        raise AppError(409, "not_active", "Resume the schedule first.")
    if await going_on(ctx, schedule_id):
        raise AppError(409, "going_on", "It is running already.")
    made = await fetch_one(
        ctx.conn,
        "insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, agent_id,"
        " timezone, due_at, status, check_at) values (%s, %s, %s, 'person', %s, %s, now(),"
        " 'waiting', now()) returning id",
        (
            ctx.tenant_id,
            schedule_id,
            row["version"],
            row["agent_id"],
            (await calendar.load(ctx)).timezone,
        ),
    )
    assert made is not None  # noqa: S101 - insert returning always returns a row
    await _record(ctx, "schedule.started", schedule_id, row["name"])
    return await get_run(ctx, made["id"])


async def going_on(scope: Scope, schedule_id: UUID) -> bool:
    row = await fetch_one(
        scope.conn,
        "select 1 from app.schedule_runs where tenant_id = %s and schedule_id = %s"
        " and finished_at is null limit 1",
        (scope.tenant_id, schedule_id),
    )
    return row is not None


async def _record(
    ctx: WorkspaceContext,
    action: str,
    schedule_id: UUID,
    name: str,
    details: dict[str, Any] | None = None,
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="schedule",
        target_id=schedule_id,
        target_label=name,
        details=details,
    )


# Executions --------------------------------------------------------------------------------------

_RUNS = """
    select r.*, v.name as schedule_name, v.definition, s.kind, a.display_name as agent_name,
      case when r.status = 'retrying' then r.check_at end as next_try_at,
      to_char(o.report_date, 'YYYY-MM-DD') as report_date, o.period as report_period,
      d.delivery
    from app.schedule_runs r join app.schedules s on s.id = r.schedule_id
      join app.schedule_versions v on v.schedule_id = r.schedule_id and v.number = r.version
      left join app.agents a on a.id = r.agent_id
      left join app.report_rounds o on o.id = r.report_round_id
      cross join lateral (select app.schedule_delivery(r.tenant_id, r.id) as delivery) d
    where r.tenant_id = %(tenant)s
"""
_VIEWS: dict[str, list[str]] = {
    "going": ["waiting", "running", "retrying"],
    "succeeded": ["succeeded"],
    "failed": ["failed", "cancelled"],
    "missed": ["missed"],
    "skipped": ["skipped"],
}


async def search_runs(
    ctx: WorkspaceContext, paging: PageParams, *, view: RunView, schedule_id: UUID | None
) -> Page[ScheduleRun]:
    return await paginate(
        ctx.conn,
        ScheduleRun,
        _RUNS + " and (%(schedule)s::uuid is null or r.schedule_id = %(schedule)s)"
        " and (%(status)s::text[] is null or r.status = any(%(status)s))",
        {"tenant": ctx.tenant_id, "schedule": schedule_id, "status": _VIEWS.get(view)},
        order="due_at desc, created_at desc, id",
        paging=paging,
    )


async def get_run(ctx: WorkspaceContext, run_id: UUID) -> ScheduleRunDetail:
    row = await fetch_one(
        ctx.conn, _RUNS + " and r.id = %(id)s", {"tenant": ctx.tenant_id, "id": run_id}
    )
    if row is None:
        raise AppError(404, "schedule_run_not_found", "This execution was not found.")
    log = await fetch_all(
        ctx.conn,
        "select status, message, created_at from app.schedule_run_logs"
        " where tenant_id = %s and run_id = %s order by id limit 200",
        (ctx.tenant_id, run_id),
    )
    return ScheduleRunDetail.model_validate(
        {
            **row,
            "when": plans.when(row["kind"], row["definition"]),
            "what": plans.what(row["kind"], row["definition"]),
            "log": log,
        }
    )
