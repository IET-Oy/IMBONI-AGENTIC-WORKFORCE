"""Runs the schedules that people made themselves.

Planning and running are two steps. Planning writes down what is due, once for each moment, and
works out the next one. Running does one of those. What it made and the note that it was made are
saved in the same transaction, so a second try finds it and never makes it twice."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from imboni.core.context import LOCK_COMPANY, WorkspaceContext, load_context
from imboni.core.db import Pool, fetch_all, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.modules.audit import service as audit
from imboni.modules.execution import service as execution
from imboni.modules.execution import starts
from imboni.modules.execution.flows import as_requester
from imboni.modules.execution.session import SystemScope
from imboni.modules.intelligence.connections import AI
from imboni.modules.notifications.service import notify
from imboni.modules.reporting import service as reporting
from imboni.modules.scheduling import plans, service
from imboni.modules.scheduling.plans import (
    SaveSchedule,
    ScheduledReport,
    ScheduledTask,
    ScheduleEvent,
)
from imboni.modules.tasks import service as tasks
from imboni.modules.tenancy import calendar, ledger
from imboni.modules.tenancy.calendar import Calendar
from imboni.modules.workflows import service as workflows
from imboni.modules.workflows.graph import Graph, ScheduleNode

# Later than this counts as missed, and the schedule says what to do then.
LATE = timedelta(minutes=15)
# Problems that can be gone in a few minutes. Anything else fails at once.
_PASSING = (409, 423, 429, 502, 503)
_MOST_MISSED = 100


@dataclass(frozen=True)
class ScheduleClaim:
    """What app.engine_claim_schedule() hands out."""

    schedule_id: UUID
    tenant_id: UUID
    user_id: UUID | None


@dataclass(frozen=True)
class ScheduleRunClaim:
    """What app.engine_claim_schedule_run() hands out."""

    run_id: UUID
    tenant_id: UUID
    user_id: UUID


# Planning ------------------------------------------------------------------------------------


async def plan(pool: Pool, claim: ScheduleClaim) -> None:
    async with user_transaction(pool, claim.user_id or UUID(int=0)) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        await conn.execute(LOCK_COMPANY, (claim.tenant_id,))
        row = await fetch_one(
            conn,
            "select *, now() as now from app.schedules where id = %s and tenant_id = %s for update",
            (claim.schedule_id, claim.tenant_id),
        )
        if row is None or row["status"] != "active":
            return
        if row["kind"] == "workflow":
            await _plan_workflow(scope, claim, dict(row))
            await _next(scope, row["id"], None)
        elif row["next_at"]:
            await _plan_custom(scope, dict(row))


async def _next(scope: SystemScope, schedule_id: UUID, at: datetime | None) -> None:
    await scope.conn.execute(
        "update app.schedules set next_at = %s, check_at = %s, replan = false"
        " where id = %s and tenant_id = %s",
        (at, at, schedule_id, scope.tenant_id),
    )


async def _plan_workflow(scope: SystemScope, claim: ScheduleClaim, row: dict[str, Any]) -> None:
    """The calendar changed. What is due already still happens, and plans the next one itself."""
    found = await fetch_one(
        scope.conn,
        "select w.name, w.activated_by, v.graph, exists (select from app.workflow_starts s"
        "   where s.tenant_id = w.tenant_id and s.workflow_id = w.id and s.status = 'waiting'"
        "   and s.kind = 'schedule' and s.due_at <= now()) as due"
        " from app.workflows w join app.workflow_versions v on v.id = w.active_version_id"
        " where w.tenant_id = %s and w.id = %s and w.status = 'active'",
        (scope.tenant_id, row["workflow_id"]),
    )
    if found is None or found["due"] or claim.user_id is None:
        return
    trigger = Graph.model_validate(found["graph"]).trigger()
    if found["activated_by"] != claim.user_id or not isinstance(trigger, ScheduleNode):
        return
    ctx = await as_requester(scope, claim.user_id, found["name"])
    if ctx is None:
        return  # its next start finds that out and switches it off
    try:
        async with scope.conn.transaction():
            await workflows.drop_waiting(scope, row["workflow_id"])
            await workflows.plan_next(ctx, row["workflow_id"], trigger)
    except AppError as exc:
        await workflows.switch_off_for(scope, row["workflow_id"], found["name"], exc.message)


async def _plan_custom(scope: SystemScope, row: dict[str, Any]) -> None:
    plan_ = SaveSchedule.model_validate(row["definition"])
    days = await calendar.load(scope)
    now: datetime = row["now"]
    due: datetime = row["next_at"]
    try:
        if due <= now:
            await _write_down(scope, row, plan_, _passed(plan_, due, now, days), days.timezone)
        await _next(scope, row["id"], service.next_time(plan_, now, days))
    except AppError as exc:
        await _pause(scope, row, exc.message)


def _passed(plan_: SaveSchedule, due: datetime, now: datetime, days: Calendar) -> list[datetime]:
    """Every moment up to now, oldest first. More than one only if Imboni stood still."""
    found = [due]
    while len(found) < 1000:
        following = service.next_time(plan_, found[-1], days)
        if following > now:
            break
        found.append(following)
    return found[-_MOST_MISSED:]


async def _write_down(
    scope: SystemScope,
    row: dict[str, Any],
    plan_: SaveSchedule,
    moments: list[datetime],
    timezone: str,
) -> None:
    *missed, last = moments
    status, error = "waiting", ""
    if plan_.if_missed == "skip" and row["now"] - last > LATE:
        missed.append(last)
    elif await service.going_on(scope, row["id"]):
        status, error = "skipped", "The one before was still going on."
    records = [(at, "missed", "Imboni's engine stood still at this time.") for at in missed]
    if last not in missed:
        records.append((last, status, error))
    for at, as_, why in records:
        await scope.conn.execute(
            "insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, agent_id,"
            " timezone, due_at, status, error, check_at, finished_at) values (%(tenant)s, %(id)s,"
            " %(version)s, 'schedule', %(agent)s, %(zone)s, %(at)s, %(status)s, %(why)s,"
            " case when %(status)s = 'waiting' then now() end,"
            " case when %(status)s <> 'waiting' then now() end) on conflict do nothing",
            {
                "tenant": scope.tenant_id,
                "id": row["id"],
                "version": row["version"],
                "agent": row["agent_id"],
                "zone": timezone,
                "at": at,
                "status": as_,
                "why": why,
            },
        )


async def _pause(scope: SystemScope, schedule: dict[str, Any], reason: str) -> None:
    """Something only a person can put right, so somebody who can is told."""
    await service.stop(scope, schedule["id"], "paused", reason=reason)
    await audit.record_system(
        scope,
        "schedule.paused",
        target_type="schedule",
        target_id=schedule["id"],
        target_label=schedule["name"],
        details={"reason": reason},
    )


# Running ---------------------------------------------------------------------------------------


async def run(pool: Pool, claim: ScheduleRunClaim, ai: AI) -> None:
    async with user_transaction(pool, claim.user_id) as conn:
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        await conn.execute(LOCK_COMPANY, (claim.tenant_id,))
        row = await fetch_one(
            conn,
            "select r.*, now() as now, v.definition, s.name, s.owner_id, s.status as is_now"
            " from app.schedule_runs r join app.schedules s on s.id = r.schedule_id"
            " join app.schedule_versions v on v.schedule_id = r.schedule_id"
            "   and v.number = r.version"
            " where r.id = %s and r.tenant_id = %s for update of r",
            (claim.run_id, claim.tenant_id),
        )
        if row is None or row["finished_at"] or row["owner_id"] != claim.user_id:
            return  # somebody else took it over just now; the next claim is theirs
        await ledger.belongs_to(scope, row["id"])
        await _Run(scope, dict(row), ai).move_on()


async def _as_owner(scope: SystemScope, user_id: UUID, plan_: SaveSchedule) -> Any:
    """The person it works for, with the rights they have right now."""
    active = await fetch_one(
        scope.conn,
        "select 1 from app.memberships m join app.users u on u.id = m.user_id"
        " where m.tenant_id = %s and m.user_id = %s and m.status = 'active'"
        " and u.status = 'active'",
        (scope.tenant_id, user_id),
    )
    if active is None:
        return None
    ctx = await load_context(scope.conn, scope.tenant_id, user_id)
    return ctx if all(ctx.can(p) for p in plans.needs(plan_)) else None


class _Run:
    def __init__(self, scope: SystemScope, row: dict[str, Any], ai: AI) -> None:
        self.scope, self.row, self.ai = scope, row, ai
        self.plan = SaveSchedule.model_validate(row["definition"])

    async def move_on(self) -> None:
        row = self.row
        ctx: WorkspaceContext | None = await _as_owner(self.scope, row["owner_id"], self.plan)
        if ctx is None:
            reason = "The person it works for may no longer do this."
            await self._fail(reason)
            await _pause(self.scope, {"id": row["schedule_id"], "name": row["name"]}, reason)
            return
        try:
            async with self.scope.conn.transaction():
                if row["execution_id"]:
                    await self._follow(ctx)
                else:
                    await self._start(ctx)
        except AppError as exc:
            await self._failed(exc.message, again=exc.status in _PASSING)

    async def _set(self, **values: Any) -> None:
        columns = ", ".join(f"{name} = %({name})s" for name in values)
        await self.scope.conn.execute(
            f"update app.schedule_runs set {columns}"  # noqa: S608 - names from this file
            " where id = %(id)s and tenant_id = %(tenant)s",
            {**values, "id": self.row["id"], "tenant": self.scope.tenant_id},
        )

    async def _start(self, ctx: WorkspaceContext) -> None:
        now = self.row["now"]
        action = self.plan.action
        await self._set(status="running", started_at=self.row["started_at"] or now, error="")
        if isinstance(action, ScheduledTask):
            await self._make_task(ctx, action)
        elif isinstance(action, ScheduledReport):
            await self._make_report(ctx, action)
        else:
            await self._check_agents(ctx)

    async def _done(self, result: str) -> None:
        await self._set(
            status="succeeded", finished_at=self.row["now"], check_at=None, error="", result=result
        )

    # What it can do ---------------------------------------------------------------------------

    async def _make_task(self, ctx: WorkspaceContext, action: ScheduledTask) -> None:
        days = await calendar.load(ctx)
        description = action.description
        if isinstance(self.plan.trigger, ScheduleEvent):
            about = await starts.subject(ctx, self.plan.trigger.event, self.row["subject_id"])
            said = "\n".join(f"{k}: {v}" for k, v in about.items() if v and k != "id")
            description = f"{description}\n\nThis is about:\n{said}".strip()[:5000]
        due = None
        if action.due_in_days is not None:
            due = days.working(_today(days) + timedelta(days=action.due_in_days))
        task = await tasks.create(
            ctx,
            tasks.SaveTask(
                title=action.title,
                description=description,
                priority=action.priority,
                department_id=action.department_id,
                assignee_member_id=action.assignee_member_id,
                assignee_agent_id=action.assignee_agent_id,
                due_on=due,
            ),
            schedule_run_id=self.row["id"],
        )
        await self._set(task_id=task.id)
        if action.assignee_member_id:
            await self._done("Made the task and told the person")
            return
        work = await execution.start(ctx, self.ai, task.id, execution.StartRun())
        await self._set(
            execution_id=work.id,
            check_at=self.row["now"] + timedelta(hours=1),
            result="The AI employee is at work",
        )

    async def _make_report(self, ctx: WorkspaceContext, action: ScheduledReport) -> None:
        days = await calendar.load(ctx)
        start, end = last_whole(action.period, _today(days))
        report = await reporting.create(
            ctx, reporting.CreateReport(period_start=start, period_end=end)
        )
        await self._set(report_id=report.id)
        title = f"{self.row['name']}: {start} to {end}"
        for user_id in await self._people(ctx):
            await notify(ctx, user_id, "custom_report", title, report_id=report.id)
        await self._done(f"Made the report for {start} to {end}")

    async def _check_agents(self, ctx: WorkspaceContext) -> None:
        """Facts from the records only."""
        ready = self.ai.providers.simulated or await fetch_one(
            ctx.conn,
            "select 1 from app.ai_connections where tenant_id = %s limit 1",
            (ctx.tenant_id,),
        )
        rows = await fetch_all(
            ctx.conn,
            """
            select a.display_name as name, d.status = 'active' as open, x.failed, x.ended
            from app.agents a left join app.departments d on d.id = a.department_id
              cross join lateral (select count(*) filter (where e.status = 'failed') as failed,
                  count(*) filter (where e.finished_at is not null) as ended
                from app.executions e where e.tenant_id = a.tenant_id and e.agent_id = a.id
                  and e.created_at > now() - interval '7 days') x
            where a.tenant_id = %s and a.status = 'active' order by lower(a.display_name)
            """,
            (ctx.tenant_id,),
        )
        troubled = [
            r["name"] for r in rows if r["open"] is False or r["failed"] * 2 > r["ended"] > 0
        ]
        problems = [] if ready else ["No AI provider is connected."]
        if troubled:
            names = ", ".join(troubled[:5]) + (" and others" if len(troubled) > 5 else "")
            problems.append(f"Need a look: {names}.")
        if not problems:
            await self._done(f"Checked {len(rows)} AI employees. Nothing needs you.")
            return
        for user_id in await self._people(ctx):
            await notify(ctx, user_id, "agents_attention", " ".join(problems))
        await self._done(" ".join(problems))

    async def _people(self, ctx: WorkspaceContext) -> list[UUID]:
        if not self.plan.tell:
            return [ctx.user_id]
        rows = await fetch_all(
            ctx.conn,
            "select user_id from app.memberships where tenant_id = %s and id = any(%s)"
            " and status = 'active'",
            (ctx.tenant_id, self.plan.tell),
        )
        return [row["user_id"] for row in rows] or [ctx.user_id]

    # After the AI employee started ---------------------------------------------------------------

    async def _follow(self, ctx: WorkspaceContext) -> None:
        row = self.row
        work = await execution.get(ctx, row["execution_id"])
        if row["status"] == "retrying" and work.status == "failed":
            # Goes on from its last saved step. Nothing that was done is done again.
            await execution.retry(ctx, self.ai, work.id)
            await self._set(status="running", check_at=row["now"] + timedelta(hours=1), error="")
        elif work.status == "succeeded":
            await self._done("The AI employee finished the work")
        elif work.status == "cancelled":
            await self._set(
                status="cancelled",
                finished_at=row["now"],
                check_at=None,
                error="Somebody stopped the work.",
                result="",
            )
        elif work.status == "failed":
            await self._failed(work.error_message or "The work failed.", again=work.can_retry)
        else:
            await self._set(status="running", check_at=row["now"] + timedelta(hours=1))

    async def _failed(self, message: str, *, again: bool) -> None:
        tries = self.row["retries"]
        if not again or tries >= self.plan.max_retries:
            await self._fail(message)
            return
        await self.scope.conn.execute(
            "update app.schedule_runs set status = 'retrying', retries = %(tries)s,"
            " error = %(error)s, started_at = coalesce(started_at, now()),"
            " check_at = now() + app.schedule_wait(%(tries)s)"
            " where id = %(id)s and tenant_id = %(tenant)s",
            {
                "tries": tries + 1,
                "error": message[:500],
                "id": self.row["id"],
                "tenant": self.scope.tenant_id,
            },
        )

    async def _fail(self, message: str) -> None:
        await self._set(
            status="failed",
            finished_at=self.row["now"],
            check_at=None,
            error=message[:500],
            result="",
        )
        # If the person has left, the owners of the company hear about it instead.
        for person in await fetch_all(
            self.scope.conn,
            "select user_id from app.memberships where tenant_id = %(tenant)s"
            " and user_id = %(owner)s and status = 'active'"
            " union all select l.user_id from app.task_leaders(%(tenant)s, null) l"
            " where not exists (select from app.memberships where tenant_id = %(tenant)s"
            "   and user_id = %(owner)s and status = 'active')",
            {"tenant": self.scope.tenant_id, "owner": self.row["owner_id"]},
        ):
            await notify(
                self.scope, person["user_id"], "schedule_failed", f"Failed: {self.row['name']}"
            )


def _today(days: Calendar) -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(days.timezone)).date()


def last_whole(period: plans.Period, today: date) -> tuple[date, date]:
    """The last day, week, month or quarter that is over."""
    if period == "day":
        return today - timedelta(days=1), today - timedelta(days=1)
    if period == "week":
        monday = today - timedelta(days=today.weekday())
        return monday - timedelta(days=7), monday - timedelta(days=1)
    months = 1 if period == "month" else 3
    first = today.replace(day=1, month=(today.month - 1) // months * months + 1)
    end = first - timedelta(days=1)
    return end.replace(day=1, month=end.month - months + 1), end
