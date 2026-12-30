"""Moves a workflow run on. Plain code that follows the saved graph.

One move happens in one transaction that holds the company's lock: note what has ended, leave
out what can't be reached any more, start what is ready. If the engine stops, the whole move is
undone and done again, so each task, question or AI run is made once.

Sending something outside can't be undone. So the step is saved as sending first, sent after
that, and recorded last. If the engine stops in between, a person decides what to do."""

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from imboni.adapters.webhooks import TIMEOUT, Delivery, Target, Webhooks
from imboni.core.context import WorkspaceContext, load_context
from imboni.core.db import Pool, fetch_all, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.coordination import messages
from imboni.modules.entitlements import service as entitlements
from imboni.modules.execution import lifecycle
from imboni.modules.execution.session import SystemScope
from imboni.modules.governance import service as governance
from imboni.modules.intelligence.routing import judge_complexity
from imboni.modules.intelligence.vault import Vault
from imboni.modules.notifications.service import notify
from imboni.modules.tasks import service as tasks
from imboni.modules.workflows import checks, connections, runs, values
from imboni.modules.workflows.graph import (
    AgentNode,
    ApprovalNode,
    ConditionNode,
    DelayNode,
    DelegateNode,
    Edge,
    EndNode,
    Graph,
    IntegrationNode,
    Node,
    NotifyNode,
    TaskNode,
    TransformNode,
    Trigger,
)
from imboni.modules.workforce import agents

log = logging.getLogger("imboni.engine")
SENDING_MINUTES = 3
SEND_ATTEMPTS = 3
APPROVAL_HOURS = 72
_FINAL = ("succeeded", "failed", "skipped", "cancelled")


@dataclass(frozen=True)
class RunClaim:
    """What app.engine_claim_workflow_run() hands out."""

    run_id: UUID
    tenant_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class Shipment:
    step_id: UUID
    attempt: int
    connection_id: UUID
    target: Target
    payload: dict[str, Any]


async def move(pool: Pool, claim: RunClaim, vault: Vault, webhooks: Webhooks) -> None:
    for shipment in await _move(pool, claim, vault):
        delivery = await webhooks.send(shipment.target, str(shipment.step_id), shipment.payload)
        await _note_delivery(pool, claim, shipment, delivery, webhooks.simulated)


async def as_requester(scope: SystemScope, user_id: UUID, workflow: str) -> WorkspaceContext | None:
    """The person a run works for, with the rights they have right now."""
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
    return replace(ctx, workflow=workflow) if ctx.can(Permission.WORKFLOWS_RUN) else None


async def _lock_run(scope: SystemScope, run_id: UUID) -> dict[str, Any]:
    """The company first and then the run, the same order as everywhere else."""
    await scope.conn.execute(
        "select 1 from app.tenants where id = %s for update", (scope.tenant_id,)
    )
    row = await fetch_one(
        scope.conn,
        "select r.*, w.name as workflow_name, v.graph from app.workflow_runs r"
        " join app.workflows w on w.id = r.workflow_id"
        " join app.workflow_versions v on v.id = r.version_id"
        " where r.id = %s and r.tenant_id = %s for update of r",
        (run_id, scope.tenant_id),
    )
    assert row is not None  # noqa: S101 - runs are never deleted
    return dict(row)


async def _move(pool: Pool, claim: RunClaim, vault: Vault) -> list[Shipment]:
    async with user_transaction(pool, claim.user_id) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        run = await _lock_run(scope, claim.run_id)
        if run["finished_at"] is None:
            ctx = await as_requester(scope, claim.user_id, run["workflow_name"])
            if ctx is not None:
                return await _Mover(ctx, run, vault).move_on()
            await _end(
                scope, run, "cancelled", "The person it worked for may no longer run workflows."
            )
        elif run["status"] == "cancelled":
            await _tidy(scope, run["id"])
        await _look_again(scope, run["id"])
        return []


async def _end(
    scope: SystemScope | WorkspaceContext,
    run: dict[str, Any],
    status: Literal["succeeded", "failed", "cancelled"],
    message: str,
) -> None:
    await scope.conn.execute(
        "update app.workflow_runs set status = %s, message = %s, finished_at = now()"
        " where id = %s and tenant_id = %s",
        (status, message[:2000], run["id"], scope.tenant_id),
    )
    words = {"succeeded": "Finished", "failed": "Failed", "cancelled": "Stopped"}[status]
    level: Literal["info", "error"] = "error" if status == "failed" else "info"
    await runs.log(scope, run["id"], f"{words}. {message}".strip(), level=level)
    if status == "cancelled":
        await _tidy(scope, run["id"])
        return  # whoever stopped it is on record
    await audit.record_system(
        scope,
        "workflow.finished" if status == "succeeded" else "workflow.failed",
        target_type="workflow",
        target_id=run["workflow_id"],
        target_label=run["workflow_name"],
        details={"reason": message[:500]} if status == "failed" else None,
    )


async def _tidy(scope: SystemScope | WorkspaceContext, run_id: UUID) -> None:
    """After a stop: ends running work, withdraws questions and closes what nobody needs now."""
    await _stop_work(scope, run_id)
    await scope.conn.execute(
        # What is on its way outside can't be called back. Its answer is still recorded.
        "update app.workflow_steps set status = 'cancelled', finished_at = now()"
        " where tenant_id = %s and run_id = %s and status in ('pending', 'waiting')",
        (scope.tenant_id, run_id),
    )


async def _stop_work(scope: SystemScope | WorkspaceContext, run_id: UUID) -> None:
    waiting = await fetch_all(
        scope.conn,
        "select s.execution_id, s.task_id, e.finished_at is null as live from app.workflow_steps s"
        " left join app.executions e on e.id = s.execution_id"
        " where s.tenant_id = %s and s.run_id = %s and s.status = 'waiting'",
        (scope.tenant_id, run_id),
    )
    for step in waiting:
        if step["execution_id"] and step["live"]:
            await lifecycle.request_cancel(scope, step["execution_id"])
    await governance.withdraw_for_run(scope, run_id)
    # A question about one of its tasks goes back with the task.
    await scope.conn.execute(
        "update app.approvals set status = 'withdrawn', decided_at = now()"
        " where tenant_id = %s and status = 'pending' and task_id = any(%s)",
        (scope.tenant_id, [s["task_id"] for s in waiting if s["task_id"]]),
    )
    await scope.conn.execute(
        "update app.tasks set status = 'cancelled' where tenant_id = %s and id = any(%s)"
        " and status in ('open', 'in_progress', 'blocked', 'in_review')",
        (scope.tenant_id, [s["task_id"] for s in waiting if s["task_id"]]),
    )


async def _look_again(scope: SystemScope | WorkspaceContext, run_id: UUID) -> None:
    """Endings and decisions wake a run by themselves. Only time has to be looked at."""
    await scope.conn.execute(
        "update app.workflow_runs r set check_at = least("
        " (select min(s.wake_at) from app.workflow_steps s where s.tenant_id = r.tenant_id"
        "   and s.run_id = r.id and s.status in ('waiting', 'sending')"
        "   and (r.status <> 'paused' or s.status = 'sending')),"
        " case when r.finished_at is null then r.deadline end)"
        " where r.id = %s and r.tenant_id = %s",
        (run_id, scope.tenant_id),
    )


async def _set(scope: SystemScope | WorkspaceContext, step_id: UUID, **changes: Any) -> None:
    """The names come from this file, never from outside."""
    pairs = ", ".join(f"{name} = %({name})s" for name in changes)
    given = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in changes.items()}
    await scope.conn.execute(
        f"update app.workflow_steps set {pairs} where id = %(_id)s and tenant_id = %(_tenant)s",  # noqa: S608
        {**given, "_id": step_id, "_tenant": scope.tenant_id},
    )


def _now() -> datetime:
    return datetime.now().astimezone()


class _Mover:
    def __init__(self, ctx: WorkspaceContext, run: dict[str, Any], vault: Vault) -> None:
        self.ctx, self.run, self.vault = ctx, run, vault
        self.graph = Graph.model_validate(run["graph"])
        self.nodes = {n.id: n for n in self.graph.nodes}
        self.incoming = self.graph.incoming()
        self.steps: dict[str, dict[str, Any]] = {}
        self.shipments: list[Shipment] = []

    async def move_on(self) -> list[Shipment]:
        await self._load()
        if self.run["deadline"] <= _now():
            await self._out_of_time()
            return []
        for step in list(self.steps.values()):
            if step["status"] in ("waiting", "sending"):
                await self._guard(step, self._after)
        if self.run["status"] == "running":
            # A step that ends at once can free the next one.
            while await self._start_ready():
                pass
            await self._maybe_end()
        await _look_again(self.ctx, self.run["id"])
        return self.shipments

    async def _load(self) -> None:
        rows = await fetch_all(
            self.ctx.conn,
            "select * from app.workflow_steps where tenant_id = %s and run_id = %s",
            (self.ctx.tenant_id, self.run["id"]),
        )
        self.steps = {row["node_id"]: dict(row) for row in rows}

    async def _change(self, step: dict[str, Any], **changes: Any) -> None:
        await _set(self.ctx, step["id"], **changes)
        step.update(changes)

    async def _log(
        self,
        step: dict[str, Any],
        message: str,
        level: Literal["info", "warning", "error"] = "info",
    ) -> None:
        await runs.log(
            self.ctx,
            self.run["id"],
            f"{step['name']}: {message}",
            step_id=step["id"],
            level=level,
        )

    async def _guard(self, step: dict[str, Any], action: Any) -> None:
        """If a step can't be done, its own changes are undone and the reason is kept."""
        before = dict(step)
        try:
            async with self.ctx.conn.transaction():
                await action(step)
        except AppError as exc:
            step.clear()
            step.update(before)
            await self._fail(step, exc.message)

    async def _succeed(
        self, step: dict[str, Any], output: dict[str, Any], *, port: str = "next", said: str = ""
    ) -> None:
        await self._change(
            step,
            status="succeeded",
            output=output,
            port=port,
            wake_at=None,
            error=None,
            finished_at=_now(),
        )
        await self._log(step, said or "done")

    async def _fail(self, step: dict[str, Any], message: str) -> None:
        await self._change(
            step,
            status="failed",
            error=message[:2000],
            wake_at=None,
            started_at=step["started_at"] or _now(),
            finished_at=_now(),
        )
        await self._log(step, message, "error")
        await self._tell(
            self.run["requested_by"],
            "workflow_failed",
            f"A step failed: {step['name']} ({self.run['workflow_name']})",
        )

    async def _tell(self, user_id: UUID, kind: Any, title: str) -> None:
        await notify(self.ctx, user_id, kind, title, workflow_run_id=self.run["id"])

    async def _ask_people(self, approval_id: UUID, department_id: UUID | None, title: str) -> None:
        """The department's manager or the owners, and the person it works for, if they may."""
        first = await tasks.leaders(self.ctx, department_id) | {self.run["requested_by"]}
        for user_id in await governance.people_to_ask(self.ctx, approval_id, first):
            await self._tell(user_id, "workflow_waiting", f"Decision needed: {title}")

    # The end ------------------------------------------------------------------------------------

    async def _out_of_time(self) -> None:
        await _stop_work(self.ctx, self.run["id"])
        for step in self.steps.values():
            if step["status"] == "waiting":
                await self._fail(step, "The run took longer than the workflow allows.")
        await _end(self.ctx, self.run, "failed", "It took longer than the workflow allows.")
        await _look_again(self.ctx, self.run["id"])

    async def _maybe_end(self) -> None:
        states = [s["status"] for s in self.steps.values()]
        if "waiting" in states or "sending" in states:
            return
        if "failed" in states:
            names = ", ".join(s["name"] for s in self.steps.values() if s["status"] == "failed")
            await _end(self.ctx, self.run, "failed", f"Not done: {names}.")
            return
        ends = [
            (n, self.steps[n.id])
            for n in self.graph.nodes
            if isinstance(n, EndNode) and self.steps[n.id]["status"] == "succeeded"
        ]
        said = " ".join(filter(None, [s["output"].get("message", "") for _, s in ends]))
        if any(n.outcome == "failure" for n, _ in ends):
            await _end(self.ctx, self.run, "failed", said or "It reached an End marked as failed.")
            await self._tell(
                self.run["requested_by"],
                "workflow_failed",
                f"Ended as failed: {self.run['workflow_name']}",
            )
        else:
            await _end(self.ctx, self.run, "succeeded", said)

    # Which way it goes --------------------------------------------------------------------------

    def _way(self, edge: Edge) -> bool | None:
        """Was this line taken? None: not known yet."""
        source = self.steps[edge.source]
        if source["status"] == "succeeded":
            return bool(source["port"] == edge.port)
        return False if source["status"] in ("skipped", "cancelled") else None

    async def _start_ready(self) -> bool:
        changed = False
        for node in self.graph.nodes:
            step = self.steps[node.id]
            if step["status"] != "pending":
                continue
            ways = [self._way(edge) for edge in self.incoming[node.id]]
            if None in ways:
                continue
            changed = True
            if ways and not any(ways):
                await self._change(step, status="skipped", finished_at=_now())
                continue
            await self._change(step, started_at=step["started_at"] or _now())
            await self._guard(step, self._start)
        return changed

    def _known(self) -> dict[str, dict[str, Any]]:
        known = {i: s["output"] or {} for i, s in self.steps.items() if s["status"] == "succeeded"}
        known["run"] = {
            "id": str(self.run["id"]),
            "date": str(self.run["created_at"].date()),
            "workflow": self.run["workflow_name"],
        }
        return known

    def _fill(self, template: str, most: int = values.LONGEST) -> str:
        return values.fill(template, self._known(), most)

    # Starting a step ----------------------------------------------------------------------------

    async def _start(self, step: dict[str, Any]) -> None:
        node: Node = self.nodes[step["node_id"]]
        if missing := [p for p in checks.NEEDS.get(node.type, ()) if not self.ctx.can(p)]:
            raise AppError(
                403,
                "not_allowed",
                f"The person it works for may no longer do this ({', '.join(missing)}).",
            )
        match node:
            case ConditionNode():
                await self._decide(step, node)
            case TransformNode():
                await self._transform(step, node)
            case AgentNode() | DelegateNode():
                await self._start_agent(step, node)
            case TaskNode():
                await self._create_task(step, node)
            case ApprovalNode():
                await self._ask(step, node)
            case IntegrationNode():
                await self._prepare(step, node)
            case NotifyNode():
                await self._notify(step, node)
            case DelayNode():
                due = _now() + timedelta(**{node.unit: node.amount})
                await self._change(step, status="waiting", wake_at=due)
                await self._log(step, f"waits {node.amount} {node.unit}")
            case EndNode():
                await self._succeed(step, {"message": self._fill(node.message, 2000)})
            case _:
                assert isinstance(node, Trigger)  # noqa: S101 - the only kinds left
                await self._succeed(step, self.run["input"], said="started the run")

    async def _decide(self, step: dict[str, Any], node: ConditionNode) -> None:
        looked = [(self._fill(r.value), r.operator, self._fill(r.compare)) for r in node.rules]
        found = [values.holds(a, operator, b) for a, operator, b in looked]
        yes = all(found) if node.match == "all" else any(found)
        shown = [
            {"value": a[:500], "operator": o, "compare": b[:500], "holds": f}
            for (a, o, b), f in zip(looked, found, strict=True)
        ]
        await self._change(step, input={"rules": shown})
        word = "yes" if yes else "no"
        await self._succeed(step, {"result": word}, port=word, said=f"the answer is {word}")

    async def _transform(self, step: dict[str, Any], node: TransformNode) -> None:
        known, made = self._known(), dict[str, str]()
        known[node.id] = made
        for change in node.steps:
            made[change.key] = values.change(
                change.operation,
                values.fill(change.value, known),
                values.fill(change.argument, known),
            )[: values.LONGEST]
        await self._succeed(step, dict(made))

    async def _due_on(self, days: int | None) -> Any:
        if days is None:
            return None
        row = await fetch_one(
            self.ctx.conn,
            "select (now() at time zone timezone)::date + %s::int as day"
            " from app.company_settings where tenant_id = %s",
            (days, self.ctx.tenant_id),
        )
        return row and row["day"]

    async def _start_agent(self, step: dict[str, Any], node: AgentNode | DelegateNode) -> None:
        assert node.agent_id is not None  # noqa: S101 - checked before activation
        if step["task_id"]:
            task = await tasks.get(self.ctx, step["task_id"])
            if task.status == "done":
                await self._done_by_person(step, task)
                return
            if await self._go_on(step):
                return
        agent = await agents.get_active(self.ctx, node.agent_id)
        await entitlements.require_ai_run(self.ctx)
        instruction = self._fill(node.instruction, 5000)
        if not instruction:
            raise AppError(422, "empty_instruction", "There is nothing to do: the text is empty.")
        sender, asked = None, "Do this task. It is one step of a workflow."
        if isinstance(node, DelegateNode):
            assert node.from_agent_id is not None  # noqa: S101 - checked before activation
            sender = await agents.get_active(self.ctx, node.from_agent_id)
            if agent.id not in agents.colleagues(sender):
                raise AppError(
                    409,
                    "not_a_colleague",
                    f"{sender.display_name} and {agent.display_name} no longer work together.",
                )
            asked = f"{sender.display_name} passes this task on to you."
            if wanted := self._fill(node.deliverable, 1000):
                asked += f" What a good result is: {wanted}"
        due_on = await self._due_on(node.due_in_days)
        task_id = step["task_id"]
        if task_id is None:
            task = await tasks.create(
                self.ctx,
                tasks.SaveTask(
                    title=node.name if len(node.name) > 1 else f"Step {node.name}",
                    description=instruction,
                    due_on=due_on,
                    department_id=agent.department_id,
                    assignee_agent_id=agent.id,
                ),
                workflow_run_id=self.run["id"],
            )
            task_id = task.id
        run_id = await lifecycle.insert(
            self.ctx,
            task_id=task_id,
            agent_id=agent.id,
            department_id=agent.department_id,
            instruction=asked,
            category="general",
            complexity=judge_complexity("general", instruction),
        )
        await lifecycle.event(self.ctx, run_id, "requested", "Started by a workflow")
        await self._change(
            step,
            status="waiting",
            input={"instruction": instruction, "ai_employee": agent.display_name},
            task_id=task_id,
            execution_id=run_id,
            delegated_by=sender and sender.id,
        )
        await tasks.record_status(self.ctx, task_id, "in_progress")
        if sender:
            await messages.send(
                self.ctx,
                "assignment",
                instruction,
                task_id=task_id,
                sender=sender.id,
                recipient=agent.id,
                deliverable=self._fill(node.deliverable, 1000)
                if isinstance(node, DelegateNode)
                else "",
                due_on=due_on,
                execution_id=run_id,
            )
        await self._log(step, f"{agent.display_name} (AI) starts")

    async def _go_on(self, step: dict[str, Any]) -> bool:
        """Work that failed goes on from its last saved step, if that can help."""
        row = await fetch_one(
            self.ctx.conn,
            "select status, error_code from app.executions where id = %s and tenant_id = %s",
            (step["execution_id"], self.ctx.tenant_id),
        )
        if row is None or row["status"] != "failed":
            return False
        if row["error_code"] in lifecycle.FINAL_ERRORS:
            return False
        await lifecycle.requeue(self.ctx, step["execution_id"])
        await tasks.record_status(self.ctx, step["task_id"], "in_progress")
        await self._change(step, status="waiting")
        await self._log(step, "goes on from the last saved step")
        return True

    async def _done_by_person(self, step: dict[str, Any], task: tasks.Task) -> None:
        await self._succeed(
            step,
            {"summary": f"A person finished “{task.title}”.", "answer": ""},
            said="a person finished it",
        )

    async def _create_task(self, step: dict[str, Any], node: TaskNode) -> None:
        if step["task_id"] is None:
            task = await tasks.create(
                self.ctx,
                tasks.SaveTask(
                    title=self._fill(node.title, 200),
                    description=self._fill(node.description, 5000),
                    priority=node.priority,
                    due_on=await self._due_on(node.due_in_days),
                    department_id=node.department_id,
                    project_id=node.project_id,
                    assignee_member_id=node.assignee_member_id,
                    assignee_agent_id=node.assignee_agent_id,
                    requires_approval=node.requires_approval,
                ),
                workflow_run_id=self.run["id"],
            )
            await self._change(step, task_id=task.id, input={"title": task.title})
        else:
            task = await tasks.get(self.ctx, step["task_id"])
        if node.wait and task.status not in ("done", "cancelled"):
            await self._change(step, status="waiting")
            await self._log(step, "waits until the task has ended")
        else:
            await self._task_ended(step, task)

    async def _task_ended(self, step: dict[str, Any], task: tasks.Task) -> None:
        output = {"id": str(task.id), "title": task.title, "status": task.status}
        said = "the task is " + task.status.replace("_", " ")
        await self._succeed(step, output, said=said)

    async def _ask(self, step: dict[str, Any], node: ApprovalNode) -> None:
        title = self._fill(node.title, 200)
        details = self._fill(node.details, 5000)
        if len(title) < 2:
            raise AppError(422, "empty_question", "The question is empty.")
        may = not node.someone_else
        approval_id = await governance.ask_for_run(
            self.ctx,
            self.run["id"],
            title=title,
            details=details,
            department_id=node.department_id,
            requester_may_decide=may,
            hours=node.wait_hours,
            action_type=node.action_type,
        )
        await self._change(
            step,
            status="waiting",
            approval_id=approval_id,
            input={"question": title, "details": details},
        )
        await self._log(step, "waits for a person's decision")
        await self._ask_people(approval_id, node.department_id, title)

    async def _notify(self, step: dict[str, Any], node: NotifyNode) -> None:
        message = self._fill(node.message, 280)
        if not message:
            raise AppError(422, "empty_message", "The message is empty.")
        if node.to == "requester":
            people = {self.run["requested_by"]}
        elif node.to == "department_manager":
            people = await tasks.leaders(self.ctx, node.department_id)
        else:
            row = await fetch_one(
                self.ctx.conn,
                "select user_id from app.memberships where id = %s and tenant_id = %s"
                " and status = 'active'",
                (node.member_id, self.ctx.tenant_id),
            )
            if row is None:
                raise AppError(409, "person_left", "That person is no longer active here.")
            people = {row["user_id"]}
        for user_id in people:
            await self._tell(user_id, "workflow_message", message)
        await self._change(step, input={"message": message})
        await self._succeed(step, {}, said=f"told {len(people)} in Imboni")

    # Sending outside ------------------------------------------------------------------------------

    async def _prepare(self, step: dict[str, Any], node: IntegrationNode) -> None:
        assert node.connection_id is not None  # noqa: S101 - checked before activation
        connection = await connections.usable(self.ctx, node.connection_id)
        data = {f.key: self._fill(f.value) for f in node.payload}
        content = {"connection": connection["name"], "host": connection["host"], "data": data}
        await self._change(step, input=content, approval_id=None)
        if not connection["requires_approval"]:
            await self._ship(step, connection)
            return
        title = f"Send to {connection['name']}: {step['name']}"
        approval_id = await governance.ask_for_run(
            self.ctx,
            self.run["id"],
            title=title,
            details="This is sent exactly as shown if you approve it.",
            department_id=None,
            requester_may_decide=True,
            hours=APPROVAL_HOURS,
            action_type="external_message",
            arguments=content,
            fingerprint=connections.fingerprint(connection, step["id"], data),
        )
        await self._change(step, status="waiting", approval_id=approval_id)
        await self._log(step, "waits for a person to approve what is sent")
        await self._ask_people(approval_id, None, title)

    async def _ship(self, step: dict[str, Any], connection: dict[str, Any]) -> None:
        payload = {
            "workflow": self.run["workflow_name"],
            "run_id": str(self.run["id"]),
            "step": step["name"],
            "data": step["input"]["data"],
        }
        target = connections.open_target(self.ctx.tenant_id, self.vault, connection)
        # Longer than sending can take, so another engine doesn't call it lost too early.
        wake_at = _now() + timedelta(minutes=SENDING_MINUTES)
        await self._change(step, status="sending", attempt=step["attempt"] + 1, wake_at=wake_at)
        self.shipments.append(
            Shipment(step["id"], step["attempt"], connection["id"], target, payload)
        )

    async def _after_sending(self, step: dict[str, Any], node: IntegrationNode) -> None:
        if step["status"] == "sending":
            if step["wake_at"] <= _now():
                raise AppError(
                    409,
                    "not_known",
                    "The engine stopped while sending, so we don't know whether it arrived."
                    " Check the other side before you try again.",
                )
            return
        assert node.connection_id is not None  # noqa: S101 - checked before activation
        again = step["attempt"] > 0
        if again and (step["wake_at"] > _now() or self.run["status"] != "running"):
            return
        if step["approval_id"]:
            approval = await self._approval(step)
            if approval["status"] == "pending" or self.run["status"] != "running":
                return  # nothing leaves the company while the run is paused
            connection = await connections.usable(self.ctx, node.connection_id)
            allowed = connections.fingerprint(connection, step["id"], step["input"]["data"])
            if not again:
                verdict = await governance.use(self.ctx, step["approval_id"], allowed)
                if verdict.outcome != "approved":
                    raise AppError(409, "not_approved", verdict.message)
            elif bytes(approval["action_hash"]) != allowed:
                raise AppError(
                    409, "changed", "The connection changed after the approval. Try again."
                )
        else:
            connection = await connections.usable(self.ctx, node.connection_id)
            if connection["requires_approval"]:
                raise AppError(409, "changed", "This connection now needs approval. Try again.")
        await self._ship(step, connection)

    async def _approval(self, step: dict[str, Any]) -> dict[str, Any]:
        row = await fetch_one(
            self.ctx.conn,
            "select a.status, a.decision_note, a.action_hash,"
            " coalesce(nullif(u.full_name, ''), u.email, '') as decided_by"
            " from app.approvals a left join app.users u on u.id = a.decided_by"
            " where a.id = %s and a.tenant_id = %s",
            (step["approval_id"], self.ctx.tenant_id),
        )
        assert row is not None  # noqa: S101 - a foreign key keeps it
        return dict(row)

    # After waiting --------------------------------------------------------------------------------

    async def _after(self, step: dict[str, Any]) -> None:
        node = self.nodes[step["node_id"]]
        match node:
            case AgentNode() | DelegateNode():
                await self._after_agent(step)
            case TaskNode():
                task = await tasks.get(self.ctx, step["task_id"])
                if task.status in ("done", "cancelled"):
                    await self._task_ended(step, task)
            case ApprovalNode():
                await self._after_approval(step)
            case IntegrationNode():
                await self._after_sending(step, node)
            case DelayNode() if step["wake_at"] <= _now() and self.run["status"] == "running":
                await self._succeed(step, {}, said="the wait is over")

    async def _after_approval(self, step: dict[str, Any]) -> None:
        approval = await self._approval(step)
        status = approval["status"]
        if status == "pending":
            return
        if status == "withdrawn":
            raise AppError(409, "withdrawn", "The question was withdrawn.")
        yes = status == "approved"
        note = approval["decision_note"] or ("" if status != "expired" else "No answer in time.")
        await self._succeed(
            step,
            {"decision": status, "note": note, "decided_by": approval["decided_by"]},
            port="approved" if yes else "rejected",
            said=f"{status}" + (f" by {approval['decided_by']}" if approval["decided_by"] else ""),
        )

    async def _after_agent(self, step: dict[str, Any]) -> None:
        run = await fetch_one(
            self.ctx.conn,
            "select e.status, e.result, e.error_message, a.display_name from app.executions e"
            " join app.agents a on a.id = e.agent_id where e.id = %s and e.tenant_id = %s",
            (step["execution_id"], self.ctx.tenant_id),
        )
        assert run is not None  # noqa: S101 - a foreign key keeps it
        task = await tasks.get(self.ctx, step["task_id"])
        ended = run["status"] in ("succeeded", "failed", "cancelled")
        if task.status in ("done", "cancelled"):
            # A person closed the task by hand. That counts more than the AI work.
            if not ended:
                await lifecycle.request_cancel(self.ctx, step["execution_id"])
            await self._close_request(step, "failed")
            if task.status == "cancelled":
                raise AppError(409, "task_cancelled", "A person cancelled the task.")
            await self._done_by_person(step, task)
            return
        if not ended:
            return
        result, name = run["result"] or {}, run["display_name"]
        if run["status"] == "succeeded" and result["outcome"] == "completed":
            await tasks.record_status(self.ctx, task.id, "done")
            await self._close_request(step, "answered")
            output = {"summary": result["summary"], "answer": result["answer"]}
            await self._succeed(step, output, said=f"{name} (AI) finished")
            return
        await self._close_request(step, "failed")
        if run["status"] == "succeeded":
            questions = " ".join(result["open_questions"])
            why = f"{name} needs an answer: {result['summary']} {questions}".strip()
            why = f"{why[:1800]} Answer in a comment on the task, then try again."
        else:
            why = f"{name} couldn't finish. {run['error_message'] or 'The work was stopped.'}"
        # The task stays open for a person, so this is kept although the step fails.
        await tasks.record_status(self.ctx, task.id, "blocked")
        await self._fail(step, why)

    async def _close_request(self, step: dict[str, Any], status: Any) -> None:
        if step["delegated_by"]:
            await messages.close_request(self.ctx, step["execution_id"], status)


async def _note_delivery(
    pool: Pool, claim: RunClaim, shipment: Shipment, delivery: Delivery, simulated: bool
) -> None:
    """What became of it. Also after the run was stopped: it did happen."""
    async with user_transaction(pool, claim.user_id) as conn:
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        run = await _lock_run(scope, claim.run_id)
        step = await fetch_one(
            conn,
            "select * from app.workflow_steps where id = %s and tenant_id = %s",
            (shipment.step_id, scope.tenant_id),
        )
        assert step is not None  # noqa: S101 - steps are never deleted
        if step["status"] != "sending" or step["attempt"] != shipment.attempt:
            return
        arrived = delivery.outcome == "delivered"
        await conn.execute(
            "update app.webhook_connections set last_used_at = now(), last_error = %s"
            " where id = %s and tenant_id = %s",
            (None if arrived else delivery.message[:500], shipment.connection_id, scope.tenant_id),
        )
        if arrived:
            output = {
                "status": str(delivery.status),
                "response": delivery.answer,
                "simulated": simulated,
            }
            await _set(
                scope,
                step["id"],
                status="succeeded",
                port="next",
                output=output,
                wake_at=None,
                error=None,
                finished_at=_now(),
            )
            said, level = f"delivered (code {delivery.status})", "info"
        elif (
            delivery.worth_repeating
            and shipment.attempt < SEND_ATTEMPTS
            and run["finished_at"] is None
        ):
            wait = timedelta(minutes=4 ** (shipment.attempt - 1))
            await _set(scope, step["id"], status="waiting", wake_at=_now() + wait)
            said, level = f"{delivery.message} It will be tried again.", "warning"
        else:
            await _set(
                scope,
                step["id"],
                status="failed",
                error=delivery.message,
                wake_at=None,
                finished_at=_now(),
            )
            await notify(
                scope,
                run["requested_by"],
                "workflow_failed",
                f"A step failed: {step['name']} ({run['workflow_name']})",
                workflow_run_id=run["id"],
            )
            said, level = delivery.message, "error"
        await runs.log(
            scope,
            run["id"],
            f"{step['name']}: {said}",
            step_id=step["id"],
            level=level,  # type: ignore[arg-type]
        )
        if run["finished_at"] is None:
            await conn.execute(
                "update app.workflow_runs set check_at = now() where id = %s and tenant_id = %s",
                (run["id"], scope.tenant_id),
            )
        else:
            await _look_again(scope, run["id"])


assert SENDING_MINUTES * 60 > TIMEOUT * 4  # noqa: S101 - see _ship
