"""Moves an initiative on. Plain code: it follows the records and never asks a model anything.

It starts work whose dependencies have ended, hands results over, notices what failed or is
late, and calls the Chief when there is something to judge. It works as the person who asked
and holds the company's lock, so two engines can't do the same step twice."""

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from imboni.core.context import ActingAgent, WorkspaceContext, load_context
from imboni.core.db import Pool, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.coordination import issues, messages, plans, settings, state
from imboni.modules.coordination.messages import DataScope
from imboni.modules.coordination.service import set_item, skip
from imboni.modules.coordination.state import Item, LeadReason, Record
from imboni.modules.entitlements import service as entitlements
from imboni.modules.execution import lifecycle
from imboni.modules.execution.session import SystemScope
from imboni.modules.notifications.service import notify
from imboni.modules.tasks import service as tasks
from imboni.modules.workforce import agents

log = logging.getLogger("imboni.engine")
# How often it looks at deadlines and timeouts when nothing else happens.
LOOK_AGAIN = "5 minutes"


@dataclass(frozen=True)
class InitiativeClaim:
    """What app.engine_claim_initiative() hands out."""

    initiative_id: UUID
    tenant_id: UUID
    user_id: UUID


async def coordinate(pool: Pool, claim: InitiativeClaim) -> None:
    async with user_transaction(pool, claim.user_id) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        await conn.execute("select 1 from app.tenants where id = %s for update", (claim.tenant_id,))
        record = await state.load(scope, claim.initiative_id)
        if record is None:
            return
        if record.finished_at is None:
            ctx = await _as_requester(scope, claim.user_id)
            if ctx is None:
                await _lost_access(scope, record)
            else:
                await _Coordinator(ctx, record).move_on()
                return
        await _stop_runs(scope, record)
        await state.settle(scope, record.id, check_in=None)


async def _as_requester(scope: SystemScope, user_id: UUID) -> WorkspaceContext | None:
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
    needed = (Permission.EXECUTIONS_START, Permission.TASKS_CREATE, Permission.TASKS_READ)
    return ctx if all(ctx.can(p) for p in needed) else None


async def _lost_access(scope: SystemScope, record: Record) -> None:
    await state.change(
        scope,
        record.id,
        status="stopped",
        stop_reason="The person who asked for this may no longer start AI work.",
        finished_at=datetime.now().astimezone(),
        proposed_plan=None,
        lead_due=None,
        question_open=False,
    )
    await audit.record_system(
        scope,
        "initiative.stopped",
        target_type="initiative",
        target_id=record.id,
        target_label=record.title,
        details={"reason": "access_lost"},
    )


async def _stop_runs(scope: SystemScope, record: Record) -> None:
    """After the end of an initiative: stops what still runs and closes its open tasks."""
    rows = await scope.conn.execute(
        "select e.id from app.executions e join app.tasks t on t.id = e.task_id"
        " where e.tenant_id = %s and t.initiative_id = %s and e.parent_id is null"
        " and e.finished_at is null",
        (scope.tenant_id, record.id),
    )
    for row in await rows.fetchall():
        await lifecycle.request_cancel(scope, row["id"])
    await scope.conn.execute(
        "update app.tasks set status = case when %(done)s and id = %(lead)s then 'done'"
        " else 'cancelled' end, completed_at = case when %(done)s and id = %(lead)s then now() end"
        " where tenant_id = %(tenant)s and initiative_id = %(id)s"
        " and status in ('open', 'in_progress', 'blocked')",
        {
            "done": record.status == "done",
            "lead": record.lead_task_id,
            "tenant": scope.tenant_id,
            "id": record.id,
        },
    )


class _Coordinator:
    def __init__(self, ctx: WorkspaceContext, record: Record) -> None:
        self.ctx, self.record = ctx, record

    async def move_on(self) -> None:
        chief = await agents.get(self.ctx, self.record.chief_agent_id)
        # The audit log says that the Chief did this, for the person who asked.
        self.ctx = replace(self.ctx, agent=ActingAgent(chief.id, chief.display_name))
        self.limits = await settings.get(self.ctx)
        await self._after_chief()
        # Ended work can free other work, which can end at once if a person did it already.
        while await self._after_work():
            pass
        await self._start_ready()
        await self._maybe_report()
        await self._start_chief()
        # Work with a deadline or a time limit has to be looked at again; the rest wakes us.
        going = any(not i.finished for i in await self._items())
        status = await state.settle(
            self.ctx, self.record.id, check_in=LOOK_AGAIN if going else None
        )
        if status != self.record.status and status == "active" and self.record.round:
            log.info("initiative %s goes on", self.record.id)

    async def _items(self) -> list[Item]:
        return await state.items(self.ctx, self.record.id)

    async def _reload(self) -> None:
        record = await state.load(self.ctx, self.record.id)
        assert record is not None  # noqa: S101 - it was just locked
        self.record = record

    async def _tell(self, kind: Any, title: str) -> None:
        await notify(self.ctx, self.record.requested_by, kind, title, initiative_id=self.record.id)

    async def _run(self, execution_id: UUID) -> dict[str, Any]:
        row = await fetch_one(
            self.ctx.conn,
            "select status, result, error_message, created_at from app.executions"
            " where id = %s and tenant_id = %s",
            (execution_id, self.ctx.tenant_id),
        )
        assert row is not None  # noqa: S101 - a foreign key keeps it
        return dict(row)

    # The Chief ------------------------------------------------------------------------------

    async def _after_chief(self) -> None:
        record = self.record
        if record.lead_execution_id is None:
            return
        run = await self._run(record.lead_execution_id)
        if run["status"] not in ("succeeded", "failed", "cancelled"):
            return
        assert self.ctx.agent is not None  # noqa: S101 - set by move_on
        chief = self.ctx.agent
        await state.change(self.ctx, record.id, lead_execution_id=None, lead_reason=None)
        if run["status"] != "succeeded":
            why = run["error_message"] or "The work was stopped."
            await messages.mark(
                self.ctx,
                "failed",
                task_id=record.lead_task_id,
                kinds=("instruction",),
                was=("received",),
            )
            await self._stuck(f"{chief.name} couldn't go on", f"{why} Write to {chief.name} again.")
            return
        result = run["result"]
        asked = await messages.mark(
            self.ctx,
            "answered",
            task_id=record.lead_task_id,
            kinds=("instruction",),
            was=("received",),
        )
        questions = "\n".join(f"- {q}" for q in result["open_questions"])
        said = "\n\n".join(filter(None, [result["summary"], result["answer"], questions]))
        await messages.send(
            self.ctx,
            "reply",
            said,
            initiative_id=record.id,
            task_id=record.lead_task_id,
            sender=chief.id,
            recipient=None,
            execution_id=record.lead_execution_id,
            reply_to_id=asked,
        )
        report = await fetch_one(
            self.ctx.conn,
            "select 1 from app.executive_reports where tenant_id = %s and execution_id = %s"
            " and review = 'waiting'",
            (self.ctx.tenant_id, record.lead_execution_id),
        )
        if record.proposed_plan and await self._start_alone(chief):
            pass
        elif record.proposed_plan:
            await self._tell("plan_ready", f"{chief.name} proposes a plan: {record.title}")
        elif report:
            await self._tell("report_ready", f"The report is ready: {record.title}")
        elif result["outcome"] == "needs_person":
            await state.change(self.ctx, record.id, question_open=True)
            await self._tell("chief_question", f"{chief.name} needs an answer: {record.title}")
        elif record.lead_reason == "report":
            await self._stuck(
                f"{chief.name} ended without a report",
                f"All work has ended, but there is no report. Ask {chief.name} for it again.",
            )
        else:
            await self._tell("chief_replied", f"{chief.name} answered: {record.title}")
        await self._reload()

    async def _start_alone(self, chief: ActingAgent) -> bool:
        """Only a Chief that may act by itself starts its own plan. Its work then never has more
        freedom than the Chief: see gateway.rights()."""
        agent = await agents.get(self.ctx, chief.id)
        if agent.limits.level("internal_work") != "controlled_autonomous":
            return False
        try:
            async with self.ctx.conn.transaction():
                count = await plans.start(self.ctx, self.record, by_person=False)
        except AppError:
            return False  # a person looks at it instead
        await audit.record(
            self.ctx,
            "initiative.plan_started",
            target_type="initiative",
            target_id=self.record.id,
            target_label=self.record.title,
            details={"version": self.record.plan_version, "work_items": count},
        )
        return True

    async def _stuck(self, title: str, details: str) -> None:
        await issues.raise_one(self.ctx, self.record.id, "blocked", title, details, severity="high")
        await state.change(self.ctx, self.record.id, question_open=True)
        await self._tell("issue_raised", f"{title}: {self.record.title}")
        await self._reload()

    async def _maybe_report(self) -> None:
        await self._reload()
        record, work = self.record, await self._items()
        if (
            not work
            or any(not i.finished for i in work)
            or record.proposed_plan
            or record.question_open
            or record.lead_due
            or record.lead_execution_id
        ):
            return
        last = max(i.finished_at for i in work if i.finished_at)
        already = await fetch_one(
            self.ctx.conn,
            "select 1 from app.executive_reports where tenant_id = %s and initiative_id = %s"
            " and created_at >= %s",
            (self.ctx.tenant_id, record.id, last),
        )
        if already is None:
            await state.change(self.ctx, record.id, lead_due="report")
            await self._reload()

    async def _start_chief(self) -> None:
        record = self.record
        if record.lead_due is None or record.lead_execution_id is not None:
            return
        reason: LeadReason = record.lead_due
        try:
            chief = await agents.get_active(self.ctx, record.chief_agent_id)
            await entitlements.require_ai_run(self.ctx)
        except AppError as exc:
            await state.change(self.ctx, record.id, lead_due=None)
            name = self.ctx.agent.name if self.ctx.agent else "The Chief of Staff"
            await self._stuck(f"{name} couldn't start", exc.message)
            return
        run_id = await self._begin(
            record.lead_task_id,
            chief,
            "All work has ended. Bring the results together."
            if reason == "report"
            else "Deal with the last message in your conversation.",
            complexity="complex",
            category="planning",
        )
        await messages.mark(
            self.ctx,
            "received",
            task_id=record.lead_task_id,
            kinds=("instruction",),
            was=("sent",),
            execution_id=run_id,
        )
        await state.change(
            self.ctx, record.id, lead_due=None, lead_reason=reason, lead_execution_id=run_id
        )

    async def _begin(
        self,
        task_id: UUID,
        agent: agents.Agent,
        instruction: str,
        *,
        complexity: str,
        category: str,
    ) -> UUID:
        run_id = await lifecycle.insert(
            self.ctx,
            task_id=task_id,
            agent_id=agent.id,
            department_id=agent.department_id,
            instruction=instruction,
            category=category,
            complexity=complexity,
        )
        await lifecycle.event(self.ctx, run_id, "requested", "Started as part of an initiative")
        await tasks.record_status(self.ctx, task_id, "in_progress")
        return run_id

    # The work --------------------------------------------------------------------------------

    async def _after_work(self) -> bool:
        """True if something changed that can free other work."""
        freed = False
        for item in await self._items():
            if item.finished:
                continue
            if item.task_status == "cancelled":
                await skip(self.ctx, self.record, item, "")
                await issues.close(
                    self.ctx, self.record.id, "The task was cancelled.", item_id=item.id
                )
                freed = True
                continue
            if item.task_status == "done":
                await self._deliver(item, None)
                freed = True
                continue
            run_id = item.newest_run_id
            if run_id and run_id != item.execution_id and (await self._live(run_id)):
                # A person started work on this task directly. That counts just the same.
                await set_item(self.ctx, item.id, status="working", execution_id=run_id)
                await issues.close(self.ctx, self.record.id, "Work goes on.", item_id=item.id)
            elif item.status == "working" and item.execution_id:
                if await self._after_run(item, item.execution_id):
                    freed = True
                    continue
            await self._note_late(item)
        return freed

    async def _live(self, run_id: UUID) -> bool:
        return (await self._run(run_id))["status"] not in ("succeeded", "failed", "cancelled")

    async def _after_run(self, item: Item, run_id: UUID) -> bool:
        run = await self._run(run_id)
        owner = item.owner_name or "The owner"
        if run["status"] == "succeeded":
            result = run["result"]
            if result["outcome"] == "completed":
                await self._deliver(item, run_id)
                return True
            questions = "\n".join(f"- {q}" for q in result["open_questions"])
            await self._block(
                item,
                "question",
                f"{owner} needs an answer: {item.title}",
                f"{result['summary']}\n{questions}".strip(),
            )
        elif run["status"] in ("failed", "cancelled"):
            why = run["error_message"] or "The work was stopped."
            await self._block(item, "blocked", f"{owner} couldn't finish: {item.title}", why)
        elif item.started_at and datetime.now().astimezone() - item.started_at > timedelta(
            hours=self.limits.item_hours
        ):
            await lifecycle.request_cancel(self.ctx, run_id)
            await self._block(
                item,
                "blocked",
                f"{owner} took too long: {item.title}",
                f"It was stopped after {self.limits.item_hours} hours, your company's limit.",
            )
        return False

    async def _block(self, item: Item, kind: Any, title: str, details: str) -> None:
        await set_item(self.ctx, item.id, status="blocked")
        await tasks.record_status(self.ctx, item.task_id, "blocked")
        await messages.mark(
            self.ctx,
            "failed" if kind == "blocked" else "received",
            task_id=item.task_id,
            kinds=("assignment", "guidance"),
            was=("sent", "received"),
        )
        by = item.agent_id if kind == "question" else None
        await issues.raise_one(
            self.ctx,
            self.record.id,
            kind,
            title,
            details,
            item_id=item.id,
            severity="high",
            about=[item.key],
            raised_by=by,
        )
        await self._tell("issue_raised", title)

    async def _deliver(self, item: Item, run_id: UUID | None) -> None:
        await set_item(
            self.ctx,
            item.id,
            status="delivered",
            finished_at=datetime.now().astimezone(),
            execution_id=run_id,
        )
        asked = await messages.mark(
            self.ctx,
            "answered",
            task_id=item.task_id,
            kinds=("assignment", "handover", "guidance"),
            was=("sent", "received", "failed"),
        )
        await issues.close(self.ctx, self.record.id, "The work was finished.", item_id=item.id)
        await tasks.record_status(self.ctx, item.task_id, "done")
        if run_id and item.agent_id and item.agent_id != self.record.chief_agent_id:
            result = (await self._run(run_id))["result"]
            await messages.send(
                self.ctx,
                "result",
                result["summary"],
                initiative_id=self.record.id,
                parent_task_id=self.record.lead_task_id,
                task_id=item.task_id,
                sender=item.agent_id,
                recipient=self.record.chief_agent_id,
                context=result["answer"],
                execution_id=run_id,
                reply_to_id=asked,
            )

    async def _note_late(self, item: Item) -> None:
        if not item.is_late or item.late_at is not None:
            return
        await set_item(self.ctx, item.id, late_at=datetime.now().astimezone())
        title = f"Late: {item.title}"
        await issues.raise_one(
            self.ctx,
            self.record.id,
            "late",
            title,
            f"{item.owner_name or 'Nobody'} had until {item.due_on}.",
            item_id=item.id,
            about=[item.key],
        )
        await self._tell("issue_raised", title)

    async def _start_ready(self) -> None:
        work = await self._items()
        for item in work:
            if state.ready(item, work):
                await self._start_item(item, {i.key: i for i in work})

    async def _start_item(self, item: Item, work: dict[str, Item]) -> None:
        now = datetime.now().astimezone()
        if item.agent_id is None and item.owner_name:
            # A person took it over. It goes on when they mark the task as done.
            await set_item(self.ctx, item.id, status="working", started_at=now)
            return
        try:
            if item.agent_id is None:
                raise AppError(409, "no_owner", "Nobody owns this task. Assign it, then go on.")
            if item.agent_id == self.record.chief_agent_id:
                raise AppError(409, "wrong_owner", "Assign it to a department's AI employee.")
            agent = await agents.get_active(self.ctx, item.agent_id)
            await entitlements.require_ai_run(self.ctx)
        except AppError as exc:
            await self._block(item, "blocked", f"Couldn't start: {item.title}", exc.message)
            return
        await self._hand_over(item, work)
        run_id = await self._begin(
            item.task_id,
            agent,
            "Do your part, as asked above.",
            complexity="standard",
            category="general",
        )
        await messages.mark(
            self.ctx,
            "received",
            task_id=item.task_id,
            kinds=("assignment", "handover", "guidance"),
            was=("sent", "failed"),
            execution_id=run_id,
        )
        await set_item(self.ctx, item.id, status="working", execution_id=run_id, started_at=now)

    async def _hand_over(self, item: Item, work: dict[str, Item]) -> None:
        """Passes on the results this work builds on, and nothing else."""
        have = await messages.inbox(self.ctx, item.task_id, item.agent_id or UUID(int=0))
        if not any(m.kind == "assignment" for m in have):
            await self._assign_again(item)
        if any(m.kind == "handover" for m in have):
            return
        for key in item.depends_on:
            before = work[key]
            if before.status == "skipped":
                text = "This was left out. Work without it, and say what is missing because of it."
            elif before.summary:
                text = f"{before.summary}\n\n{before.answer or ''}".strip()
            else:
                text = "A person finished this. There is no written result."
            chief = self.record.chief_agent_id
            sender = before.agent_id if before.agent_id != item.agent_id else chief
            await messages.send(
                self.ctx,
                "handover",
                before.title,
                initiative_id=self.record.id,
                parent_task_id=self.record.lead_task_id,
                task_id=item.task_id,
                sender=sender or chief,
                recipient=item.agent_id,
                context=text,
                scope=DataScope(results_of=[key]),
            )

    async def _assign_again(self, item: Item) -> None:
        """Another AI employee took over the task, so it gets the same assignment."""
        first = await fetch_one(
            self.ctx.conn,
            "select * from app.collaboration_messages where tenant_id = %s and task_id = %s"
            " and kind = 'assignment' and parent_task_id = %s order by created_at limit 1",
            (self.ctx.tenant_id, item.task_id, self.record.lead_task_id),
        )
        if first is None or item.agent_id == self.record.chief_agent_id:
            return
        await messages.send(
            self.ctx,
            "assignment",
            first["instruction"],
            initiative_id=self.record.id,
            parent_task_id=self.record.lead_task_id,
            task_id=item.task_id,
            sender=self.record.chief_agent_id,
            recipient=item.agent_id,
            context=first["context"],
            deliverable=first["deliverable"],
            due_on=item.due_on,
            priority=first["priority"],
            scope=DataScope.model_validate(first["data_scope"]),
        )
