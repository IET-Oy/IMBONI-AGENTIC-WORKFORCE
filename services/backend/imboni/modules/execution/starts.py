"""Starts workflows whose schedule is due or whose event happened. Each occasion is one record
that starts at most one run, or says why it didn't."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from imboni.core.context import LOCK_COMPANY, WorkspaceContext
from imboni.core.db import Pool, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.execution.flows import as_requester
from imboni.modules.execution.session import SystemScope
from imboni.modules.tenancy import calendar
from imboni.modules.workflows import runs, service
from imboni.modules.workflows.graph import EVENT_FIELDS, Graph, ScheduleNode


@dataclass(frozen=True)
class StartClaim:
    """What app.engine_claim_workflow_start() hands out."""

    start_id: UUID
    tenant_id: UUID
    user_id: UUID


async def begin(pool: Pool, claim: StartClaim) -> None:
    async with user_transaction(pool, claim.user_id) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        await conn.execute(LOCK_COMPANY, (claim.tenant_id,))
        row = await fetch_one(
            conn,
            "select s.*, w.name, w.active_version_id, w.budget_micros, w.run_hours, w.event_kind,"
            " w.status as workflow_status, w.activated_by, v.graph from app.workflow_starts s"
            " join app.workflows w on w.id = s.workflow_id"
            " join app.workflow_versions v on v.id = w.active_version_id"
            " where s.id = %s and s.tenant_id = %s and s.status = 'waiting' for update of s",
            (claim.start_id, claim.tenant_id),
        )
        if row is None or row["workflow_status"] != "active":
            return  # switched off meanwhile
        ctx = (
            await as_requester(scope, claim.user_id, row["name"])
            if row["activated_by"] == claim.user_id
            else None
        )
        if ctx is None:
            if row["activated_by"] != claim.user_id:
                return  # activated again by someone else just now; the next claim is theirs
            reason = "The person who activated it may no longer run workflows."
            await _close(scope, claim.start_id, "skipped", reason)
            await service.switch_off_for(scope, row["workflow_id"], row["name"], reason)
            return
        try:
            async with conn.transaction():
                run_id = await _start(ctx, dict(row))
        except AppError as exc:
            await _close(scope, claim.start_id, "skipped", exc.message)
        else:
            await _close(scope, claim.start_id, "started", "", run_id)
        trigger = Graph.model_validate(row["graph"]).trigger()
        if isinstance(trigger, ScheduleNode):
            await service.plan_next(ctx, row["workflow_id"], trigger)


async def _close(
    scope: SystemScope, start_id: UUID, status: str, reason: str, run_id: UUID | None = None
) -> None:
    await scope.conn.execute(
        "update app.workflow_starts set status = %s, reason = %s, run_id = %s, check_at = null"
        " where id = %s and tenant_id = %s",
        (status, reason[:500], run_id, start_id, scope.tenant_id),
    )


async def _start(ctx: WorkspaceContext, row: dict[str, Any]) -> UUID:
    workflow = {**row, "id": row["workflow_id"]}
    if row["kind"] == "schedule":
        timezone = (await calendar.load(ctx)).timezone
        due = await fetch_one(
            ctx.conn,
            "select to_char(%(due)s at time zone %(zone)s, 'YYYY-MM-DD') as date,"
            " to_char(%(due)s at time zone %(zone)s, 'HH24:MI') as time",
            {"due": row["due_at"], "zone": timezone},
        )
        return await runs.insert(ctx, workflow, dict(due or {}), origin="schedule")
    about = await subject(ctx, row["event_kind"], row["subject_id"])
    return await runs.insert(
        ctx, workflow, about, origin="event", source_run_id=row["source_run_id"]
    )


_SUBJECTS = {
    "task": (
        Permission.TASKS_READ,
        "select t.id::text, t.title, t.description, t.priority, t.due_on::text,"
        " d.name as department, coalesce(a.display_name, nullif(u.full_name, ''), u.email)"
        "   as assignee from app.tasks t left join app.departments d on d.id = t.department_id"
        " left join app.agents a on a.id = t.assignee_agent_id"
        " left join app.memberships m on m.id = t.assignee_member_id"
        " left join app.users u on u.id = m.user_id where t.tenant_id = %s and t.id = %s",
    ),
    "document": (
        Permission.DOCUMENTS_READ,
        "select id::text, name from app.documents where tenant_id = %s and id = %s",
    ),
    "approval": (
        Permission.APPROVALS_READ,
        "select id::text, title, status as decision, decision_note as note from app.approvals"
        " where tenant_id = %s and id = %s",
    ),
}


async def subject(ctx: WorkspaceContext, event: str, subject_id: UUID) -> dict[str, Any]:
    """Only what the person who activated the workflow may see."""
    kind = event.split(".")[0]
    permission, query = _SUBJECTS[kind]
    if not ctx.can(permission):
        raise AppError(
            403, "not_allowed", "The person who activated it may not see what this is about."
        )
    row = await fetch_one(ctx.conn, query, (ctx.tenant_id, subject_id))
    if row is None:
        raise AppError(404, "gone", "What this was about has been deleted.")
    return {key: row[key] or "" for key in EVENT_FIELDS[kind]}
