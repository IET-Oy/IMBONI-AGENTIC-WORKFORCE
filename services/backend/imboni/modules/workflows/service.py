"""Workflows as people build them: a draft, saved versions that never change, and which version
is active. Starting and following runs is in runs.py."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.tenancy import calendar
from imboni.modules.workflows import checks, graph
from imboni.modules.workflows.graph import Graph, Problem, ScheduleNode
from imboni.modules.workflows.schedule import next_due
from imboni.modules.workforce import departments

WorkflowStatus = Literal["draft", "active", "inactive", "archived"]
TriggerKind = Literal["start", "schedule", "event"]


class WorkflowSettings(BaseModel):
    name: Annotated[str, text(120, 2)]
    description: Annotated[str, text(1000)] = ""
    department_id: UUID | None = None
    # A run that takes longer, or costs more on AI, stops.
    run_hours: Annotated[int, Field(ge=1, le=2160)] = 168
    budget_micros: Annotated[int, Field(ge=1000, le=1_000_000_000)] = 5_000_000


class SaveDraft(WorkflowSettings):
    graph: Graph
    # The revision this change is based on, so two people can't undo each other's work.
    revision: int


class SaveVersion(BaseModel):
    revision: int
    note: Annotated[str, text(300)] = ""


class Activate(BaseModel):
    version_id: UUID


class SetWorkflowStatus(BaseModel):
    status: Literal["inactive", "archived"]


class CheckGraph(BaseModel):
    graph: Graph


class WorkflowSummary(BaseModel):
    id: UUID
    name: str
    description: str
    department_id: UUID | None
    department_name: str | None
    status: WorkflowStatus
    trigger: TriggerKind | None
    active_version: int | None
    activated_by_name: str | None
    next_due_at: datetime | None
    runs: int
    live_runs: int
    failed_runs: int
    last_run_at: datetime | None
    updated_at: datetime
    can_edit: bool
    can_start: bool


class StartedBy(BaseModel):
    """What became of a schedule or an event that could start it."""

    kind: Literal["schedule", "event"]
    due_at: datetime
    status: Literal["waiting", "started", "skipped"]
    reason: str
    run_id: UUID | None


class WorkflowVersion(BaseModel):
    id: UUID
    number: int
    note: str
    created_by_name: str
    created_at: datetime
    is_active: bool
    graph: Graph


class Workflow(WorkflowSummary):
    run_hours: int
    budget_micros: int
    revision: int
    draft: Graph
    problems: list[Problem]
    versions: list[WorkflowVersion]
    # The draft differs from the newest version.
    has_changes: bool
    # What a person fills in to start the active version.
    fields: list[graph.InputField]
    starts: list[StartedBy]


_SELECT = """
    select w.*, d.name as department_name, v.number as active_version,
      case when w.activated_by is not null
        then coalesce(nullif(u.full_name, ''), u.email, 'Former member') end as activated_by_name,
      (select min(s.due_at) from app.workflow_starts s where s.tenant_id = w.tenant_id
        and s.workflow_id = w.id and s.kind = 'schedule' and s.status = 'waiting') as next_due_at,
      r.runs, r.live_runs, r.failed_runs, r.last_run_at,
      %(manage)s and w.status <> 'archived' and (not %(scoped)s
        or w.department_id is not distinct from %(my_department)s and w.department_id is not null)
        as can_edit,
      %(run)s and w.status = 'active' and w.trigger = 'start' as can_start
    from app.workflows w left join app.departments d on d.id = w.department_id
      left join app.workflow_versions v on v.id = w.active_version_id
      left join app.users u on u.id = w.activated_by
      cross join lateral (select count(*) as runs,
          count(*) filter (where x.finished_at is null) as live_runs,
          count(*) filter (where x.status = 'failed') as failed_runs,
          max(x.created_at) as last_run_at
        from app.workflow_runs x where x.tenant_id = w.tenant_id and x.workflow_id = w.id) r
    where w.tenant_id = %(tenant)s
      -- Without the right to see workflows, only the ones this person can start.
      and (%(read)s or %(run)s and w.status = 'active' and w.trigger = 'start')
"""


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "manage": ctx.can(Permission.WORKFLOWS_MANAGE),
        "read": ctx.can(Permission.WORKFLOWS_READ) or ctx.can(Permission.WORKFLOWS_MANAGE),
        "run": ctx.can(Permission.WORKFLOWS_RUN),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    status: WorkflowStatus | None,
) -> Page[WorkflowSummary]:
    return await paginate(
        ctx.conn,
        WorkflowSummary,
        _SELECT + " and (%(query)s::text is null or strpos(lower(w.name), lower(%(query)s)) > 0)"
        " and (w.status = %(status)s or %(status)s::text is null and w.status <> 'archived')",
        {**_params(ctx), "query": query, "status": status},
        order="status = 'active' desc, updated_at desc, id",
        paging=paging,
    )


async def row_of(ctx: WorkspaceContext, workflow_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn, _SELECT + " and w.id = %(id)s", {**_params(ctx), "id": workflow_id}
    )
    if row is None:
        raise AppError(404, "workflow_not_found", "Workflow not found.")
    return dict(row)


async def get(ctx: WorkspaceContext, workflow_id: UUID) -> Workflow:
    row = await row_of(ctx, workflow_id)
    sees_all = _params(ctx)["read"]
    versions = await fetch_all(
        ctx.conn,
        "select v.id, v.number, v.note, v.created_at, v.graph,"
        " v.id is not distinct from %s as is_active,"
        " coalesce(nullif(u.full_name, ''), u.email, 'Former member') as created_by_name"
        " from app.workflow_versions v left join app.users u on u.id = v.created_by"
        " where v.tenant_id = %s and v.workflow_id = %s order by v.number desc limit 50",
        (row["active_version_id"], ctx.tenant_id, workflow_id),
    )
    starts = await fetch_all(
        ctx.conn,
        "select kind, due_at, status, reason, run_id from app.workflow_starts"
        " where tenant_id = %s and workflow_id = %s order by created_at desc limit 20",
        (ctx.tenant_id, workflow_id),
    )
    draft = Graph.model_validate(row["draft"])
    newest = Graph.model_validate(versions[0]["graph"]) if versions else None
    active = next((v for v in versions if v["is_active"]), None)
    trigger = active and Graph.model_validate(active["graph"]).trigger()
    return Workflow.model_validate(
        {
            **row,
            # Someone who may only start it doesn't see how it is built.
            "draft": draft if sees_all else Graph(),
            "versions": versions if sees_all else [],
            "starts": starts if sees_all else [],
            "problems": await checks.problems(ctx, draft) if row["can_edit"] else [],
            "has_changes": newest != draft,
            "fields": trigger.fields if isinstance(trigger, graph.StartNode) else [],
        }
    )


async def check(ctx: WorkspaceContext, body: CheckGraph) -> list[Problem]:
    return await checks.problems(ctx, body.graph)


def _new_graph() -> Graph:
    return Graph.model_validate(
        {
            "nodes": [
                {"id": "start", "type": "start", "name": "Start", "x": 0, "y": 0},
                {"id": "end", "type": "end", "name": "End", "x": 0, "y": 130},
            ],
            "edges": [{"source": "start", "target": "end"}],
        }
    )


async def create(ctx: WorkspaceContext, body: WorkflowSettings) -> Workflow:
    await departments.require_open(ctx, body.department_id)
    ctx.require_in(Permission.WORKFLOWS_MANAGE, body.department_id)
    row = await fetch_one(
        ctx.conn,
        "insert into app.workflows (tenant_id, name, description, department_id, run_hours,"
        " budget_micros, draft, created_by) values (%(tenant)s, %(name)s, %(description)s,"
        " %(department_id)s, %(run_hours)s, %(budget_micros)s, %(draft)s, %(user)s) returning id",
        {
            **body.model_dump(),
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "draft": Jsonb(_new_graph().model_dump(mode="json")),
        },
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await record(ctx, "workflow.created", row["id"], body.name)
    return await get(ctx, row["id"])


async def _editable(
    ctx: WorkspaceContext, workflow_id: UUID, revision: int | None = None
) -> tuple[WorkspaceContext, dict[str, Any]]:
    ctx = await lock_workspace(ctx, Permission.WORKFLOWS_MANAGE)
    row = await row_of(ctx, workflow_id)
    if row["status"] == "archived":
        raise AppError(409, "workflow_archived", "This workflow is archived.")
    if not row["can_edit"]:
        raise not_allowed()
    if revision is not None and row["revision"] != revision:
        raise AppError(
            409, "changed_meanwhile", "Someone else changed this workflow. Load it again first."
        )
    return ctx, row


async def save_draft(ctx: WorkspaceContext, workflow_id: UUID, body: SaveDraft) -> Workflow:
    """Changes nothing that runs: runs follow a saved version."""
    ctx, row = await _editable(ctx, workflow_id, body.revision)
    if body.department_id != row["department_id"]:
        await departments.require_open(ctx, body.department_id)
        ctx.require_in(Permission.WORKFLOWS_MANAGE, body.department_id)
    await ctx.conn.execute(
        "update app.workflows set name = %(name)s, description = %(description)s,"
        " department_id = %(department_id)s, run_hours = %(run_hours)s,"
        " budget_micros = %(budget_micros)s, draft = %(draft)s, revision = revision + 1"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {
            **body.model_dump(exclude={"graph"}),
            "draft": Jsonb(body.graph.model_dump(mode="json")),
            "id": workflow_id,
            "tenant": ctx.tenant_id,
        },
    )
    after = await get(ctx, workflow_id)
    before = WorkflowSummary.model_validate(row)
    changes = audit.changes(before, after, ("name", "description", "department_name"))
    for key in ("run_hours", "budget_micros"):
        if row[key] != getattr(after, key):
            changes[key] = {"from": row[key], "to": getattr(after, key)}
    if changes:
        await record(ctx, "workflow.updated", workflow_id, after.name, changes)
    return after


async def save_version(ctx: WorkspaceContext, workflow_id: UUID, body: SaveVersion) -> Workflow:
    ctx, row = await _editable(ctx, workflow_id, body.revision)
    new = await fetch_one(
        ctx.conn,
        "insert into app.workflow_versions (tenant_id, workflow_id, number, graph, note,"
        " created_by) select %(tenant)s, %(id)s, coalesce(max(number), 0) + 1, %(graph)s,"
        " %(note)s, %(user)s from app.workflow_versions"
        " where tenant_id = %(tenant)s and workflow_id = %(id)s returning number",
        {
            "tenant": ctx.tenant_id,
            "id": workflow_id,
            "graph": Jsonb(row["draft"]),
            "note": body.note,
            "user": ctx.user_id,
        },
    )
    assert new is not None  # noqa: S101 - insert returning always returns a row
    await record(
        ctx, "workflow.version_saved", workflow_id, row["name"], {"version": new["number"]}
    )
    return await get(ctx, workflow_id)


async def activate(ctx: WorkspaceContext, workflow_id: UUID, body: Activate) -> Workflow:
    """From now on its schedule or event starts it, for the person who activates it."""
    ctx, row = await _editable(ctx, workflow_id)
    version = await fetch_one(
        ctx.conn,
        "select number, graph from app.workflow_versions"
        " where id = %s and tenant_id = %s and workflow_id = %s",
        (body.version_id, ctx.tenant_id, workflow_id),
    )
    if version is None:
        raise AppError(404, "version_not_found", "Version not found.")
    chosen = Graph.model_validate(version["graph"])
    if found := await checks.problems(ctx, chosen):
        names = {n.id: n.name for n in chosen.nodes}
        first = f"{names.get(found[0].node_id or '', 'Workflow')}: {found[0].message}"
        raise AppError(
            422, "workflow_has_problems", f"Version {version['number']} can't run yet. {first}"
        )
    if row["status"] != "active":
        await entitlements.require_free_workflow(ctx)
    trigger = chosen.trigger()
    await ctx.conn.execute(
        "update app.workflows set status = 'active', active_version_id = %s, activated_by = %s,"
        " activated_at = now(), trigger = %s, event_kind = %s where id = %s and tenant_id = %s",
        (
            body.version_id,
            ctx.user_id,
            trigger.type,
            trigger.event if isinstance(trigger, graph.EventNode) else None,
            workflow_id,
            ctx.tenant_id,
        ),
    )
    await drop_waiting(ctx, workflow_id)
    if isinstance(trigger, ScheduleNode):
        await plan_next(ctx, workflow_id, trigger)
    await record(
        ctx, "workflow.activated", workflow_id, row["name"], {"version": version["number"]}
    )
    return await get(ctx, workflow_id)


async def set_status(ctx: WorkspaceContext, workflow_id: UUID, body: SetWorkflowStatus) -> Workflow:
    """Nothing new starts. Runs that are going on are finished, unless someone stops them."""
    ctx, row = await _editable(ctx, workflow_id)
    if row["status"] == body.status:
        return await get(ctx, workflow_id)
    if body.status == "inactive" and row["status"] != "active":
        raise AppError(409, "not_active", "This workflow isn't active.")
    if body.status == "archived" and row["live_runs"]:
        raise AppError(409, "runs_going_on", "Stop its runs, or let them end, before archiving.")
    await _switch_off(ctx, workflow_id, body.status)
    action = "workflow.deactivated" if body.status == "inactive" else "workflow.archived"
    await record(ctx, action, workflow_id, row["name"])
    return await get(ctx, workflow_id)


async def _switch_off(scope: Scope, workflow_id: UUID, status: WorkflowStatus) -> None:
    await scope.conn.execute(
        "update app.workflows set status = %s where id = %s and tenant_id = %s",
        (status, workflow_id, scope.tenant_id),
    )
    await drop_waiting(scope, workflow_id)


async def switch_off_for(scope: Scope, workflow_id: UUID, name: str, reason: str) -> None:
    """The engine does this if the person it would work for has lost access."""
    await _switch_off(scope, workflow_id, "inactive")
    await audit.record_system(
        scope,
        "workflow.deactivated",
        target_type="workflow",
        target_id=workflow_id,
        target_label=name,
        details={"reason": reason},
    )


async def drop_waiting(scope: Scope, workflow_id: UUID) -> None:
    await scope.conn.execute(
        "delete from app.workflow_starts where tenant_id = %s and workflow_id = %s"
        " and status = 'waiting'",
        (scope.tenant_id, workflow_id),
    )


async def plan_next(ctx: WorkspaceContext, workflow_id: UUID, node: ScheduleNode) -> None:
    due = next_due(node, datetime.now(UTC), await calendar.load(ctx))
    await ctx.conn.execute(
        "insert into app.workflow_starts (tenant_id, workflow_id, kind, due_at, check_at)"
        " values (%s, %s, 'schedule', %s, %s)",
        (ctx.tenant_id, workflow_id, due, due),
    )


async def record(
    ctx: WorkspaceContext,
    action: str,
    workflow_id: UUID,
    name: str,
    details: dict[str, Any] | None = None,
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="workflow",
        target_id=workflow_id,
        target_label=name,
        details=details,
    )
