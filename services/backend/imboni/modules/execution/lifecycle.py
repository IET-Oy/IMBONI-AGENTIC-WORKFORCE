"""How a run starts, waits, is tried again and ends. The only code that changes a run's status."""

import logging
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.modules.audit import service as audit
from imboni.modules.notifications.service import notify

log = logging.getLogger("imboni.engine")
Origin = Literal["system", "model", "person"]
LIVE = "('queued', 'running', 'waiting_approval', 'waiting_colleague')"
# Trying again from the last saved step can't change these.
FINAL_ERRORS = ("access_lost", "no_result", "ai_declined", "ai_answer_too_long")
_CLEAR = "lease_token = null, lease_until = null"


async def event(
    scope: Scope,
    execution_id: UUID,
    kind: str,
    message: str,
    *,
    origin: Origin = "system",
    details: dict[str, Any] | None = None,
) -> None:
    await scope.conn.execute(
        "insert into app.execution_events (tenant_id, execution_id, kind, origin, message, details)"
        " values (%s, %s, %s, %s, %s, %s)",
        (scope.tenant_id, execution_id, kind, origin, message[:2000], Jsonb(details or {})),
    )


async def insert(
    ctx: WorkspaceContext,
    *,
    task_id: UUID,
    agent_id: UUID,
    department_id: UUID | None,
    instruction: str,
    category: str,
    complexity: str,
    parent: dict[str, Any] | None = None,
    comment_id: UUID | None = None,
) -> UUID:
    """Call with the company locked and the plan's limit checked."""
    execution_id = uuid4()
    await ctx.conn.execute(
        "insert into app.executions (id, tenant_id, task_id, agent_id, department_id, parent_id,"
        " root_id, depth, requested_by, instruction, category, complexity, comment_id)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            execution_id,
            ctx.tenant_id,
            task_id,
            agent_id,
            department_id,
            parent and parent["id"],
            parent["root_id"] if parent else execution_id,
            parent["depth"] + 1 if parent else 0,
            ctx.user_id,
            instruction,
            category,
            complexity,
            comment_id,
        ),
    )
    return execution_id


async def _task(scope: Scope, execution_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        scope.conn,
        "select e.parent_id, e.requested_by, e.task_id, t.title, t.status, t.initiative_id,"
        " exists (select from app.daily_reports d where d.tenant_id = e.tenant_id"
        "   and d.execution_id = e.id) as is_report, a.display_name,"
        " exists (select from app.workflow_steps s where s.tenant_id = e.tenant_id"
        "   and s.task_id = e.task_id and s.kind in ('ai_agent', 'delegate')) as is_step"
        " from app.executions e join app.tasks t on t.id = e.task_id"
        " join app.agents a on a.id = e.agent_id where e.id = %s and e.tenant_id = %s",
        (execution_id, scope.tenant_id),
    )
    assert row is not None  # noqa: S101 - the caller holds this run
    return dict(row)


async def record(
    scope: Scope, execution_id: UUID, action: str, details: dict[str, Any] | None = None
) -> None:
    """In the company's audit log. What the AI employee wrote stays in the run."""
    task = await _task(scope, execution_id)
    values: dict[str, Any] = {
        "target_type": "run",
        "target_id": execution_id,
        "target_label": f"{task['display_name']}: {task['title']}",
        "details": details,
    }
    if isinstance(scope, WorkspaceContext):
        await audit.record(scope, action, **values)
    else:
        await audit.record_system(scope, action, **values)


async def _forget_steps(scope: Scope, execution_id: UUID) -> None:
    for table in ("execution_checkpoint_writes", "execution_checkpoints"):
        await scope.conn.execute(
            f"delete from app.{table} where execution_id = %s and tenant_id = %s",  # noqa: S608
            (execution_id, scope.tenant_id),
        )


async def _close_open_parts(scope: Scope, execution_id: UUID) -> None:
    """Withdraws questions nobody needs to answer now, and stops work passed to colleagues."""
    await scope.conn.execute(
        "update app.approvals set status = 'withdrawn', decided_at = now()"
        " where tenant_id = %s and execution_id = %s and status = 'pending'",
        (scope.tenant_id, execution_id),
    )
    await scope.conn.execute(
        "with closed as (update app.information_requests q set status = 'cancelled',"
        " closed_at = now(), note = 'The work that needed it ended.'"
        " where q.tenant_id = %(tenant)s and q.execution_id = %(run)s and q.blocks"
        " and q.closed_at is null and not exists (select from app.tool_calls c"
        "   where c.tenant_id = q.tenant_id and c.document_request_id = q.id"
        "   and c.status = 'waiting_approval' and c.execution_id <> %(run)s)"
        " returning q.id, q.tenant_id)"
        " insert into app.information_events (tenant_id, request_id, kind, text)"
        " select tenant_id, id, 'cancelled', 'The work that needed it ended.' from closed",
        {"tenant": scope.tenant_id, "run": execution_id},
    )
    await scope.conn.execute(
        "update app.tool_calls set status = 'refused', finished_at = now(),"
        ' output = \'{"message": "The work ended before this happened."}\''
        " where tenant_id = %s and execution_id = %s"
        " and status in ('waiting_approval', 'waiting_colleague')",
        (scope.tenant_id, execution_id),
    )
    children = await fetch_all(
        scope.conn,
        "select id from app.executions where tenant_id = %s and parent_id = %s"  # noqa: S608
        f" and status in {LIVE}",
        (scope.tenant_id, execution_id),
    )
    for child in children:
        await request_cancel(scope, child["id"])


async def request_cancel(scope: Scope, execution_id: UUID) -> None:
    """Call with the company locked. Running work stops at its engine's next check."""
    row = await fetch_one(
        scope.conn,
        "update app.executions set cancel_requested_at = coalesce(cancel_requested_at, now())"
        " where id = %s and tenant_id = %s returning status",
        (execution_id, scope.tenant_id),
    )
    if row and row["status"] in ("queued", "waiting_approval", "waiting_colleague"):
        await cancelled(scope, execution_id)


async def cancelled(scope: Scope, execution_id: UUID) -> None:
    await scope.conn.execute(
        f"update app.executions set status = 'cancelled', finished_at = now(), {_CLEAR}"  # noqa: S608
        " where id = %s and tenant_id = %s",
        (execution_id, scope.tenant_id),
    )
    await event(scope, execution_id, "cancelled", "Stopped by a person")
    await _close_open_parts(scope, execution_id)
    await _forget_steps(scope, execution_id)


async def failed(scope: Scope, execution_id: UUID, code: str, message: str) -> None:
    """Ends the run and passes it to a person: the task is marked blocked and they are told."""
    await scope.conn.execute(
        "update app.executions set status = 'failed', finished_at = now(), error_code = %s,"  # noqa: S608
        f" error_message = %s, {_CLEAR} where id = %s and tenant_id = %s",
        (code, message, execution_id, scope.tenant_id),
    )
    await event(scope, execution_id, "failed", message, details={"code": code})
    await record(scope, execution_id, "run.failed", {"reason": message[:500]})
    await _close_open_parts(scope, execution_id)
    task = await _task(scope, execution_id)
    if task["parent_id"]:
        return  # the colleague that asked decides what to do next
    if task["status"] in ("open", "in_progress"):
        await scope.conn.execute(
            "update app.tasks set status = 'blocked' where id = %s and tenant_id = %s",
            (task["task_id"], scope.tenant_id),
        )
        await audit.record_system(
            scope,
            "task.status_changed",
            target_type="task",
            target_id=task["task_id"],
            target_label=task["title"],
            details={"from": task["status"], "to": "blocked"},
        )
    if task["initiative_id"] or task["is_step"] or task["is_report"]:
        return  # the coordinator, the workflow or the day of reports tells people
    await notify(
        scope,
        task["requested_by"],
        "run_failed",
        f"{task['display_name']} couldn't finish: {task['title']}",
        execution_id,
    )


async def try_again(
    scope: Scope, execution_id: UUID, code: str, message: str, first_wait: float
) -> None:
    """After a temporary failure. Saved steps stay, so nothing done is done twice."""
    row = await fetch_one(
        scope.conn,
        "select attempt, max_attempts from app.executions where id = %s and tenant_id = %s",
        (execution_id, scope.tenant_id),
    )
    assert row is not None  # noqa: S101 - the caller holds this run
    if row["attempt"] + 1 >= row["max_attempts"]:
        await failed(scope, execution_id, code, message)
        return
    wait = first_wait * 4 ** row["attempt"]
    await scope.conn.execute(
        "update app.executions set status = 'queued', attempt = attempt + 1,"  # noqa: S608
        f" available_at = now() + make_interval(secs => %s), {_CLEAR}"
        " where id = %s and tenant_id = %s",
        (wait, execution_id, scope.tenant_id),
    )
    await event(
        scope,
        execution_id,
        "retrying",
        f"{message} It will be tried again.",
        details={"code": code, "in_seconds": round(wait), "attempt": row["attempt"] + 2},
    )


async def requeue(ctx: WorkspaceContext, execution_id: UUID) -> None:
    """After a failure, at a person's word. Goes on from the last saved step."""
    await ctx.conn.execute(
        "update app.executions set status = 'queued', finished_at = null, error_code = null,"
        " error_message = null, attempt = 0, available_at = now(), cancel_requested_at = null"
        " where id = %s and tenant_id = %s",
        (execution_id, ctx.tenant_id),
    )
    await event(
        ctx, execution_id, "requested", "Asked to go on from the last saved step", origin="person"
    )


async def release(scope: Scope, execution_id: UUID) -> None:
    """Puts the run back unchanged: the engine is stopping, or AI work is paused."""
    await scope.conn.execute(
        f"update app.executions set status = 'queued', {_CLEAR} where id = %s and tenant_id = %s",  # noqa: S608
        (execution_id, scope.tenant_id),
    )


async def wait(scope: Scope, execution_id: UUID) -> None:
    """Call with the run locked. If the answer came meanwhile, the run goes straight on."""
    row = await fetch_one(
        scope.conn,
        "select exists (select from app.tool_calls c join app.approvals a on a.id = c.approval_id"  # noqa: S608
        " where c.execution_id = %(run)s and c.tenant_id = %(tenant)s"
        " and c.status = 'waiting_approval' and a.status = 'pending') or"
        " exists (select from app.tool_calls c"
        " join app.information_requests q on q.id = c.document_request_id"
        " where c.execution_id = %(run)s and c.tenant_id = %(tenant)s"
        # A file that was given can only be used once it has been read and checked.
        " and c.status = 'waiting_approval' and q.closed_at is null) as person,"
        " exists (select from app.tool_calls c join app.executions e on e.id = c.child_execution_id"
        " where c.execution_id = %(run)s and c.tenant_id = %(tenant)s"
        f" and c.status = 'waiting_colleague' and e.status in {LIVE}) as colleague",
        {"run": execution_id, "tenant": scope.tenant_id},
    )
    assert row is not None  # noqa: S101 - a select without a table returns a row
    status = "queued"
    if row["person"] or row["colleague"]:
        status = "waiting_approval" if row["person"] else "waiting_colleague"
    await scope.conn.execute(
        f"update app.executions set status = %s, {_CLEAR} where id = %s and tenant_id = %s",  # noqa: S608
        (status, execution_id, scope.tenant_id),
    )


async def succeeded(ctx: WorkspaceContext, execution_id: UUID, result: dict[str, Any]) -> None:
    await ctx.conn.execute(
        "update app.executions set status = 'succeeded', finished_at = now(), result = %s,"  # noqa: S608
        f" error_code = null, error_message = null, {_CLEAR} where id = %s and tenant_id = %s",
        (Jsonb(result), execution_id, ctx.tenant_id),
    )
    await event(ctx, execution_id, "finished", "Finished and checked the result")
    await record(ctx, execution_id, "run.finished", {"outcome": result["outcome"]})
    await _close_open_parts(ctx, execution_id)
    await _forget_steps(ctx, execution_id)
    task = await _task(ctx, execution_id)
    if task["parent_id"] or task["initiative_id"] or task["is_step"] or task["is_report"]:
        return
    done = result["outcome"] == "completed"
    await notify(
        ctx,
        task["requested_by"],
        "run_succeeded" if done else "run_needs_person",
        f"{task['display_name']} {'finished' if done else 'needs you for'}: {task['title']}",
        execution_id,
    )
