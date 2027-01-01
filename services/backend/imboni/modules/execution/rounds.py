"""Moves a day or a week of reports on. Plain code: it never asks a model anything.

It decides who has to report, collects the facts, starts the work, and says which reports are
missing and why. It works as the person the reports are for and holds the company's lock."""

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from imboni.core.context import (
    LOCK_COMPANY,
    WorkspaceContext,
    load_context,
    lock_workspace,
    not_allowed,
)
from imboni.core.db import Pool, fetch_all, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.daily import checks, reports, settings, weeks
from imboni.modules.daily.facts import Facts, add_security, collect
from imboni.modules.daily.reports import DailyReport, DayView, as_fact, label
from imboni.modules.daily.weeks import WeekView
from imboni.modules.daily.writing import ReportBody
from imboni.modules.entitlements import service as entitlements
from imboni.modules.execution import lifecycle
from imboni.modules.execution.session import SystemScope
from imboni.modules.intelligence import metering
from imboni.modules.intelligence.connections import AI
from imboni.modules.notifications.service import notify
from imboni.modules.performance import kpis
from imboni.modules.tenancy import ledger
from imboni.modules.workforce import agents

log = logging.getLogger("imboni.engine")
# How many it starts before it lets others have the company's lock.
AT_ONCE = 4
# How long the Chief of Staff has after the last report could come in.
BRIEFING_MINUTES = 30
NO_ACCESS = "The person the reports are for may no longer start AI work."


@dataclass(frozen=True)
class RoundClaim:
    """What app.engine_claim_report_round() hands out."""

    round_id: UUID
    tenant_id: UUID
    user_id: UUID


async def move_round(pool: Pool, claim: RoundClaim, ai: AI) -> None:
    async with user_transaction(pool, claim.user_id) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        await conn.execute(LOCK_COMPANY, (claim.tenant_id,))
        day = await fetch_one(
            conn,
            "select *, now() as now from app.report_rounds where id = %s and tenant_id = %s"
            " for update",
            (claim.round_id, claim.tenant_id),
        )
        assert day is not None  # noqa: S101 - days are never deleted
        await ledger.belongs_to(scope, await ledger.of_round(scope, claim.round_id))
        round_ = _Round(scope, dict(day), ai)
        await round_.move_on()


async def _as_recipient(scope: SystemScope, user_id: UUID) -> WorkspaceContext | None:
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
    return ctx if all(ctx.can(p) for p in settings.NEEDED) else None


class _Round:
    def __init__(self, scope: SystemScope, day: dict[str, Any], ai: AI) -> None:
        self.scope, self.day, self.ai = scope, day, ai
        self.now: datetime = day["now"]
        self.week: bool = day["period"] == "week"
        # What happened after this belongs to the next report, so nothing counts twice.
        self.cutoff: datetime = day["cutoff_at"] or day["opens_at"]
        # A week of the schedule keeps its times, also if everyone is ready before.
        self.by_the_clock = self.week and day["opened_by"] is None

    async def move_on(self) -> None:
        if not await self._rows():
            await self._expect()
        await self._look_at_runs()
        if self.day["closed_at"]:
            await self._check_again(None)  # a late report woke it
            if self.week and not self.day["delivered_at"]:
                await self._deliver()
            return
        ctx = await _as_recipient(self.scope, self.day["requested_for"])
        if ctx is None:
            for row in await self._rows("waiting"):
                await self._missing(row, NO_ACCESS)
        elif self.now < self.day["closes_at"] and await self._start_reports(ctx):
            await self._check_again(self.now)
            return
        if self.now >= self.day["closes_at"]:
            await self._time_is_up()
        open_ = [r for r in await self._rows("waiting", "writing") if r["kind"] != "briefing"]
        if open_:
            soon = self.now + timedelta(minutes=1)
            await self._check_again(min(soon, max(self.now, self.day["closes_at"])))
            return
        if self.by_the_clock and self.now < self.day["closes_at"]:
            await self._check_again(self.day["closes_at"])
            return
        if await self._brief(ctx):
            await self._check_again(self.now + timedelta(minutes=1))
            return
        if self.by_the_clock and self.now < self.day["deliver_at"]:
            await self._check_again(self.day["deliver_at"])
            return
        await self._close()

    # Rows -----------------------------------------------------------------------------------

    async def _rows(self, *status: str) -> list[dict[str, Any]]:
        rows = await fetch_all(
            self.scope.conn,
            "select * from app.daily_reports where tenant_id = %s and round_id = %s"
            " and (%s::text[] is null or status = any(%s))"
            # CYRA's first: the manager of its department builds on it.
            " order by kind desc, lower(department_name)",
            (self.scope.tenant_id, self.day["id"], list(status) or None, list(status)),
        )
        return [dict(row) for row in rows]

    async def _check_again(self, at: datetime | None) -> None:
        await self.scope.conn.execute(
            "update app.report_rounds set check_at = %s where id = %s and tenant_id = %s",
            (at, self.day["id"], self.scope.tenant_id),
        )

    async def _missing(self, row: dict[str, Any], why: str) -> None:
        await self.scope.conn.execute(
            "update app.daily_reports set status = 'missing', problem = %s"
            " where id = %s and tenant_id = %s",
            (why[:1000], row["id"], self.scope.tenant_id),
        )
        await audit.record_system(
            self.scope,
            "daily_report.missing",
            target_type="daily_report",
            target_id=row["id"],
            target_label=self._label(row),
            details={"reason": why[:500]},
        )

    def _label(self, row: dict[str, Any]) -> str:
        return label(
            row["kind"], row["department_name"], self.day["report_date"], self.day["period"]
        )

    async def _expect(self) -> None:
        """A line for every active department, whoever leads it, and for the Chief of Staff."""
        chief = await fetch_one(
            self.scope.conn,
            "select a.id as agent_id, a.display_name from app.agents a"
            " join app.coordination_settings s on s.tenant_id = a.tenant_id"
            " where a.tenant_id = %s and a.status = 'active' and case when s.chief_agent_id is null"
            " then a.template_code = 'chief' else a.id = s.chief_agent_id end"
            " order by a.created_at limit 1",
            (self.scope.tenant_id,),
        )
        places = await fetch_all(
            self.scope.conn,
            """
            select d.id, d.name, m.*, c.cyra_id, c.cyra_name from app.departments d
              left join lateral (
                -- Its manager: the AI employee that reports to nobody else in the department.
                select a.id as agent_id, a.display_name, a.status, a.created_at as since
                from app.agents a left join app.agents up on up.id = a.manager_agent_id
                  and up.department_id = a.department_id and up.status <> 'archived'
                  and up.id is distinct from %(chief)s
                where a.tenant_id = d.tenant_id and a.department_id = d.id
                  -- The Chief of Staff sums up. It doesn't report for a department.
                  and a.id is distinct from %(chief)s
                  and a.status <> 'archived' and up.id is null
                order by a.status = 'active' desc, a.template_code is null, a.created_at, a.id
                limit 1) m on true
              left join lateral (
                select a.id as cyra_id, a.display_name as cyra_name from app.agents a
                where a.tenant_id = d.tenant_id and a.department_id = d.id
                  and a.template_code = 'cyra' and a.status = 'active'
                  and a.id is distinct from m.agent_id order by a.created_at limit 1) c on true
            where d.tenant_id = %(tenant)s and d.status = 'active' order by lower(d.name)
            """,
            {"tenant": self.scope.tenant_id, "chief": chief and chief["agent_id"]},
        )
        for place in places:
            row = await self._add("department", place["id"], place["name"], place)
            if place["agent_id"] is None:
                await self._missing(row, "No AI employee leads this department.")
            elif place["status"] != "active":
                await self._missing(row, f"{place['display_name']} isn't active.")
            if place["cyra_id"]:
                cyra = {"agent_id": place["cyra_id"], "display_name": place["cyra_name"]}
                await self._add("internal", place["id"], place["name"], cyra)
        await self._add("briefing", None, "", dict(chief or {}))

    async def _add(
        self, kind: reports.Kind, department_id: UUID | None, name: str, who: dict[str, Any]
    ) -> dict[str, Any]:
        row = await fetch_one(
            self.scope.conn,
            "insert into app.daily_reports (tenant_id, round_id, kind, department_id,"
            " department_name, agent_id, agent_name) values (%s, %s, %s, %s, %s, %s, %s)"
            " returning *",
            (
                self.scope.tenant_id,
                self.day["id"],
                kind,
                department_id,
                name,
                who.get("agent_id"),
                who.get("display_name") or "",
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        return dict(row)

    # Runs -----------------------------------------------------------------------------------

    async def _look_at_runs(self) -> None:
        for row in await self._rows("writing"):
            run = await fetch_one(
                self.scope.conn,
                "select status, error_message from app.executions where id = %s and tenant_id = %s",
                (row["execution_id"], self.scope.tenant_id),
            )
            if run is None or run["status"] not in ("succeeded", "failed", "cancelled"):
                continue
            why = {
                "failed": run["error_message"] or "The work failed.",
                "cancelled": "A person stopped the work.",
            }.get(run["status"], "The work ended without a report.")
            await self._missing(row, why)

    async def _start_reports(self, ctx: WorkspaceContext) -> bool:
        """True if there are more to start at once."""
        going = [r for r in await self._rows("waiting", "writing") if r["kind"] == "internal"]
        halfway = self.day["opens_at"] + (self.day["closes_at"] - self.day["opens_at"]) / 2
        waits = {r["department_id"] for r in going} if self.now < halfway else set()
        started = 0
        for row in await self._rows("waiting"):
            if row["kind"] == "briefing":
                continue
            if row["kind"] == "department" and row["department_id"] in waits:
                continue
            if started == AT_ONCE:
                return True
            await self.start(ctx, row)
            started += 1
        return False

    async def start(self, ctx: WorkspaceContext, row: dict[str, Any]) -> None:
        try:
            async with ctx.conn.transaction():
                facts = await self._facts(ctx, row)
                await self._run(ctx, row, facts)
        except AppError as exc:
            await self._missing(row, exc.message)

    async def _run(self, ctx: WorkspaceContext, row: dict[str, Any], facts: Facts) -> None:
        agent = await agents.get_active(ctx, row["agent_id"])
        await metering.require_not_paused(ctx)
        await metering.require_provider(ctx, self.ai)
        await entitlements.require_ai_run(ctx)
        title = self._label(row)
        task_id = row["task_id"]
        if task_id is None:
            task_id = uuid4()
            await ctx.conn.execute(
                "insert into app.tasks (id, tenant_id, title, department_id, assignee_agent_id,"
                " created_by, daily_report_id) values (%s, %s, %s, %s, %s, %s, %s)",
                (
                    task_id,
                    ctx.tenant_id,
                    title,
                    row["department_id"],
                    agent.id,
                    ctx.user_id,
                    row["id"],
                ),
            )
        execution_id = await lifecycle.insert(
            ctx,
            task_id=task_id,
            agent_id=agent.id,
            department_id=agent.department_id,
            instruction="",
            category="summary",
            complexity="complex" if self.week and row["kind"] == "briefing" else "standard",
        )
        await lifecycle.event(ctx, execution_id, "requested", f"Asked for: {title}")
        await ctx.conn.execute(
            "update app.daily_reports set status = 'writing', problem = '', execution_id = %s,"
            " task_id = %s, agent_name = %s, facts = %s where id = %s and tenant_id = %s",
            (
                execution_id,
                task_id,
                agent.display_name,
                facts.model_dump_json(),
                row["id"],
                ctx.tenant_id,
            ),
        )

    # Facts ----------------------------------------------------------------------------------

    async def _since(self) -> datetime:
        """From the last day of reports, so nothing between two reports is lost, up to a week.
        A week starts where the one before it stopped, or else on its Monday."""
        before = await fetch_one(
            self.scope.conn,
            "select max(coalesce(cutoff_at, opens_at)) as at,"
            " (%(on)s::date - 6)::timestamp at time zone %(tz)s as monday from app.report_rounds"
            " where tenant_id = %(tenant)s and period = %(period)s and report_date < %(on)s"
            " and not early",
            {
                "tenant": self.scope.tenant_id,
                "on": self.day["report_date"],
                "period": self.day["period"],
                "tz": self.day["timezone"],
            },
        )
        if self.week and before:
            monday: datetime = before["monday"]
            at = before["at"]
            return at if at and monday - timedelta(days=1) <= at else monday
        opens: datetime = self.day["opens_at"]
        last = before["at"] if before else None
        return max(last, opens - timedelta(days=7)) if last else opens - timedelta(days=1)

    async def _facts(self, ctx: WorkspaceContext, row: dict[str, Any]) -> Facts:
        internal = row["kind"] == "internal"
        facts = await collect(
            ctx,
            row["department_id"],
            await self._since(),
            self.cutoff,
            self.day["timezone"],
            row["agent_id"] if internal else None,
        )
        cyra = next(
            (
                r
                for r in await self._rows()
                if r["kind"] == "internal" and r["department_id"] == row["department_id"]
            ),
            None,
        )
        if cyra:
            await add_security(ctx, facts)
        if cyra and not internal:
            if cyra["status"] == "submitted":
                own = as_fact(cyra, 1)
                facts.add(
                    "internal",
                    [{**own.model_dump(), "label": f"Internal report of {cyra['agent_name']}"}],
                )
            else:
                why = cyra["problem"] or "it isn't finished"
                facts.gaps.append(f"Security: no internal report of {cyra['agent_name']}: {why}")
        if self.week and not internal:
            on = self.day["report_date"]
            facts.add("dailies", await weeks.dailies(ctx, row["department_id"], on))
            facts.add("followups", await weeks.followups(ctx, row["department_id"], self.cutoff))
        if self.week and (said := self._not_over()):
            facts.gaps.append(said)
        return facts

    def _not_over(self) -> str:
        """Said in every report of a week that was written before Sunday had ended."""
        end = self.day["report_date"] + timedelta(days=1)
        zone = ZoneInfo(self.day["timezone"])
        if self.cutoff >= datetime.combine(end, time(), zone) - timedelta(minutes=1):
            return ""
        return (
            f"The facts stop on {self.cutoff.astimezone(zone):%Y-%m-%d at %H:%M}. What happens"
            " until the end of Sunday isn't known yet and belongs to the next weekly report."
        )

    # The end --------------------------------------------------------------------------------

    async def _time_is_up(self) -> None:
        for row in await self._rows("waiting", "writing"):
            if row["kind"] == "briefing":
                continue
            if row["status"] == "waiting":
                await self._missing(
                    row, "It wasn't asked for in time, because the engine stood still."
                )
            else:
                # The work goes on. If it still ends with a report, that one counts as late.
                await self._missing(row, "It wasn't submitted in time.")

    async def _brief(self, ctx: WorkspaceContext | None) -> bool:
        """True while the Chief of Staff works on the briefing."""
        row = next(r for r in await self._rows() if r["kind"] == "briefing")
        if row["status"] == "writing":
            limit = max(self.day["closes_at"], self.day["opens_at"])
            until = limit + timedelta(minutes=BRIEFING_MINUTES)
            if self.now < (self.day["deliver_at"] if self.week else until):
                return True
            await self._missing(row, "It wasn't submitted in time.")
        if row["status"] != "waiting":
            return False
        written = [r for r in await self._rows("submitted") if r["kind"] == "department"]
        if ctx is None:
            await self._missing(row, NO_ACCESS)
        elif row["agent_id"] is None:
            await self._missing(row, "The company has no active Chief of Staff.")
        elif not written:
            await self._missing(
                row, "No department submitted a report, so there is nothing to sum up."
            )
        else:
            try:
                async with ctx.conn.transaction():
                    facts = await (self._whole if self.week else self._overview)(ctx, written)
                    await self._run(ctx, row, facts)
            except AppError as exc:
                await self._missing(row, exc.message)
            else:
                return True
        return False

    async def _overview(self, ctx: WorkspaceContext, written: list[dict[str, Any]]) -> Facts:
        facts = Facts(since=self.day["opens_at"], until=self.now, timezone=self.day["timezone"])
        found = [as_fact(row, n) for n, row in enumerate(written, 1)]
        facts.add("reports", [f.model_dump() for f in found])
        await self._notice(ctx, facts, written)
        facts.gaps += [
            f"The report of {r['department_name']} is missing: {r['problem']}"
            for r in await self._rows("missing")
            if r["kind"] == "department"
        ]
        return facts

    async def _whole(self, ctx: WorkspaceContext, written: list[dict[str, Any]]) -> Facts:
        """For the executive report: every department, those without a report too, and what
        Imboni counted for the whole company."""
        zone = self.day["timezone"]
        facts = Facts(since=await self._since(), until=self.cutoff, timezone=zone)
        for n, row in enumerate(written, 1):
            weeks.add_report(facts, row, n)
        there = {row["id"] for row in written}
        facts.add(
            "absent",
            [
                {
                    "type": "daily_report",
                    "id": r["id"],
                    "label": r["department_name"],
                    "detail": r["problem"] or "It hasn't been submitted.",
                    "status": "missing",
                }
                for r in await self._rows()
                if r["kind"] == "department" and r["id"] not in there
            ],
        )
        last_day = self.cutoff.astimezone(ZoneInfo(zone)).date()
        lines = await kpis.status(ctx, zone, last_day, None, None)
        await weeks.add_company(ctx, facts, dict(Counter(line.state for line in lines)))
        await weeks.add_waiting(ctx, facts)
        await self._notice(ctx, facts, written)
        if said := self._not_over():
            facts.gaps.append(said)
        return facts

    async def _notice(
        self, ctx: WorkspaceContext, facts: Facts, written: list[dict[str, Any]]
    ) -> None:
        """Where a report doesn't fit the records or another one."""
        noticed = await checks.compare(
            ctx,
            [
                (r["id"], r["department_name"], Facts(**r["facts"]), ReportBody(**r["body"]))
                for r in written
            ],
        )
        for row in written:
            facts.gaps += [f"{row['department_name']}: {said}" for said in noticed[row["id"]]]

    async def _close(self) -> None:
        await self.scope.conn.execute(
            "update app.report_rounds set closed_at = now(), check_at = null"
            " where id = %s and tenant_id = %s",
            (self.day["id"], self.scope.tenant_id),
        )
        if self.week:
            await self._deliver()
            return
        rows = [r for r in await self._rows() if r["kind"] == "department"]
        missing = [r["department_name"] for r in rows if r["status"] == "missing"]
        there = len(rows) - len(missing)
        title = f"Daily reports of {self.day['report_date']}: {there} of {len(rows)} are here"
        if missing:
            title += f". Missing: {', '.join(missing)}"
        await notify(self.scope, self.day["requested_for"], "daily_reports", title)

    async def _deliver(self) -> None:
        """Tells the CEO that the executive report is there, or why it isn't."""
        rows = await self._rows()
        chief = next(r for r in rows if r["kind"] == "briefing")
        ready = chief["status"] == "submitted"
        if self.day["closed_at"] and not ready:
            return  # said already
        places = [r for r in rows if r["kind"] == "department"]
        there = sum(r["status"] == "submitted" for r in places)
        title = f"Weekly Executive Report, week to {self.day['report_date']}"
        title += f": {there} of {len(places)} departments reported"
        if not ready:
            title += f". The executive report itself is missing. {chief['problem']}"
        await notify(self.scope, self.day["requested_for"], "weekly_report", title[:300])
        if ready:
            await self.scope.conn.execute(
                "update app.report_rounds set delivered_at = now()"
                " where id = %s and tenant_id = %s",
                (self.day["id"], self.scope.tenant_id),
            )


# For people ---------------------------------------------------------------------------------


async def _asks(ctx: WorkspaceContext, ai: AI) -> tuple[WorkspaceContext, UUID]:
    """Who the reports are for, if this person may ask for them now."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    recipient = await fetch_one(ctx.conn, "select app.report_recipient(%s) as id", (ctx.tenant_id,))
    if not (ctx.is_owner or (recipient and recipient["id"] == ctx.user_id)):
        raise not_allowed("Only the person the reports are for, or an owner, can do this.")
    assert recipient is not None  # noqa: S101 - a scalar select returns a row
    await metering.require_not_paused(ctx)
    await metering.require_provider(ctx, ai)
    team = await fetch_one(
        ctx.conn,
        "select 1 from app.agents a join app.departments d on d.id = a.department_id"
        " where a.tenant_id = %s and a.status = 'active' and d.status = 'active' limit 1",
        (ctx.tenant_id,),
    )
    if team is None:
        raise AppError(409, "no_managers", "Activate a department's AI employee first.")
    return ctx, recipient["id"]


async def ask_now(ctx: WorkspaceContext, ai: AI) -> DayView:
    """Opens today's reports before their time. At the weekend, those of the last working day."""
    ctx, recipient = await _asks(ctx, ai)
    place = await fetch_one(
        ctx.conn,
        "select c.timezone, s.grace_minutes, (now() at time zone c.timezone)::date as today"
        " from app.company_settings c join app.daily_report_settings s on s.tenant_id = c.tenant_id"
        " where c.tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert place is not None  # noqa: S101 - every company has settings
    on = last_working_day(place["today"])
    row = await fetch_one(
        ctx.conn,
        "insert into app.report_rounds (tenant_id, report_date, timezone, requested_for, opened_by,"
        " opens_at, closes_at) values (%s, %s, %s, %s, %s, now(),"
        " now() + make_interval(mins => %s)) on conflict do nothing"
        " returning id",
        (
            ctx.tenant_id,
            on,
            place["timezone"],
            recipient,
            ctx.user_id,
            place["grace_minutes"],
        ),
    )
    if row is None:
        raise AppError(409, "already_asked", f"The reports of {on} have been asked for already.")
    await audit.record(
        ctx,
        "daily_reports.asked",
        target_type="report_round",
        target_id=row["id"],
        target_label=f"Daily reports, {on}",
    )
    found = await reports.day(ctx, on)
    assert found is not None  # noqa: S101 - just made
    return found


async def ask_for_week(ctx: WorkspaceContext, ai: AI) -> WeekView:
    """Opens this week's reports before their time. The usual ones of that week still follow."""
    ctx, recipient = await _asks(ctx, ai)
    plan = await weeks.get_settings(ctx)
    if plan.ask_for is None:
        raise AppError(
            409, "already_asked", "The reports of this week have been asked for already."
        )
    row = await fetch_one(
        ctx.conn,
        "insert into app.report_rounds (tenant_id, period, report_date, timezone, requested_for,"
        " opened_by, early, opens_at, cutoff_at, closes_at, deliver_at)"
        " select tenant_id, 'week', %(on)s, %(tz)s, %(for)s, %(by)s, %(early)s, now(),"
        " app.report_week_cutoff(%(on)s, %(tz)s, now()), now() + (consolidate_time - report_time),"
        " now() + (deliver_time - report_time) from app.weekly_report_settings"
        " where tenant_id = %(tenant)s on conflict do nothing returning id",
        {
            "tenant": ctx.tenant_id,
            "on": plan.ask_for,
            "tz": plan.timezone,
            "for": recipient,
            "by": ctx.user_id,
            "early": plan.ask_is_early,
        },
    )
    if row is None:
        raise AppError(
            409, "already_asked", "The reports of this week have been asked for already."
        )
    await audit.record(
        ctx,
        "daily_reports.asked",
        target_type="report_round",
        target_id=row["id"],
        target_label=f"Weekly reports, week to {plan.ask_for}",
    )
    found = await weeks.week(ctx, row["id"])
    assert found is not None  # noqa: S101 - just made
    return found


async def ask_executive_again(ctx: WorkspaceContext, ai: AI, round_id: UUID) -> WeekView:
    """If the executive report is missing. It then covers what is there now, also late reports."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    view = await weeks.week(ctx, round_id)
    if view is None or view.executive is None or not view.executive.can_ask_again:
        raise AppError(409, "cannot_ask_again", "This report can't be asked for again.")
    day, row = await _again(ctx, view.executive.report_id)
    again = _Round(SystemScope(ctx.conn, ctx.tenant_id), day, ai)
    written = [r for r in await again._rows("submitted") if r["kind"] == "department"]  # noqa: SLF001
    await again._run(ctx, row, await again._whole(ctx, written))  # noqa: SLF001 - same file
    await audit.record(
        ctx,
        "daily_report.asked_again",
        target_type="daily_report",
        target_id=row["id"],
        target_label=again._label(row),  # noqa: SLF001 - same file
    )
    found = await weeks.week(ctx, round_id)
    assert found is not None  # noqa: S101 - just read
    return found


def last_working_day(today: date) -> date:
    return today - timedelta(days=max(0, today.isoweekday() - 5))


async def _again(ctx: WorkspaceContext, report_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    """Its round and its line, unless it is still being written."""
    row = await fetch_one(
        ctx.conn,
        "select d.*, e.finished_at is null and e.id is not null as going from app.daily_reports d"
        " left join app.executions e on e.id = d.execution_id"
        " where d.id = %s and d.tenant_id = %s for update of d",
        (report_id, ctx.tenant_id),
    )
    day = await fetch_one(
        ctx.conn,
        "select r.*, now() as now from app.report_rounds r join app.daily_reports d"
        " on d.round_id = r.id where d.id = %s and d.tenant_id = %s",
        (report_id, ctx.tenant_id),
    )
    assert row is not None and day is not None  # noqa: S101 - just read
    if row["going"]:
        raise AppError(409, "already_running", "It is still being written.")
    return dict(day), dict(row)


async def ask_again(ctx: WorkspaceContext, ai: AI, report_id: UUID) -> DailyReport:
    """For a report that is missing. If it comes, it is marked as late."""
    ctx = await lock_workspace(ctx, Permission.EXECUTIONS_START)
    report = await reports.get(ctx, report_id)
    if not report.can_ask_again:
        raise AppError(409, "cannot_ask_again", "This report can't be asked for again.")
    day, row = await _again(ctx, report_id)
    again = _Round(SystemScope(ctx.conn, ctx.tenant_id), day, ai)
    await again._run(ctx, row, await again._facts(ctx, row))  # noqa: SLF001 - same file
    await audit.record(
        ctx,
        "daily_report.asked_again",
        target_type="daily_report",
        target_id=report_id,
        target_label=again._label(row),  # noqa: SLF001 - same file
    )
    return await reports.get(ctx, report_id)
