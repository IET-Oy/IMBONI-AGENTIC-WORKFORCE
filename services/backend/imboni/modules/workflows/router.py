from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.intelligence.router import UsesAI
from imboni.modules.workflows import connections, runs, service
from imboni.modules.workflows.connections import Connection, NewConnection, SaveConnection
from imboni.modules.workflows.graph import Problem
from imboni.modules.workflows.runs import (
    Overview,
    RunView,
    StartWorkflow,
    WorkflowRun,
    WorkflowRunDetail,
)
from imboni.modules.workflows.service import (
    Activate,
    CheckGraph,
    SaveDraft,
    SaveVersion,
    SetWorkflowStatus,
    Workflow,
    WorkflowSettings,
    WorkflowStatus,
    WorkflowSummary,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["workflows"])
Runs = Annotated[WorkspaceContext, Depends(require(Permission.WORKFLOWS_RUN))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.WORKFLOWS_MANAGE))]
Connects = Annotated[WorkspaceContext, Depends(require(Permission.INTEGRATIONS_MANAGE))]


# The query decides what someone may see: all of them, or only those they can start.
@router.get("/workflows", operation_id="listWorkflows")
async def list_workflows(
    ctx: Workspace,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: WorkflowStatus | None = None,
) -> Page[WorkflowSummary]:
    return await service.search(ctx, paging, query=q or None, status=status)


@router.post("/workflows", status_code=201, operation_id="createWorkflow")
async def create_workflow(body: WorkflowSettings, ctx: Manages) -> Workflow:
    return await service.create(ctx, body)


@router.post("/workflows/check", operation_id="checkWorkflow")
async def check_workflow(body: CheckGraph, ctx: Manages) -> list[Problem]:
    return await service.check(ctx, body)


@router.get("/workflows/{workflow_id}", operation_id="getWorkflow")
async def get_workflow(workflow_id: UUID, ctx: Workspace) -> Workflow:
    return await service.get(ctx, workflow_id)


@router.put("/workflows/{workflow_id}", operation_id="saveWorkflow")
async def save_workflow(workflow_id: UUID, body: SaveDraft, ctx: Manages) -> Workflow:
    return await service.save_draft(ctx, workflow_id, body)


@router.post("/workflows/{workflow_id}/versions", operation_id="saveWorkflowVersion")
async def save_workflow_version(workflow_id: UUID, body: SaveVersion, ctx: Manages) -> Workflow:
    return await service.save_version(ctx, workflow_id, body)


@router.post("/workflows/{workflow_id}/activate", operation_id="activateWorkflow")
async def activate_workflow(workflow_id: UUID, body: Activate, ctx: Manages) -> Workflow:
    return await service.activate(ctx, workflow_id, body)


@router.put("/workflows/{workflow_id}/status", operation_id="setWorkflowStatus")
async def set_workflow_status(workflow_id: UUID, body: SetWorkflowStatus, ctx: Manages) -> Workflow:
    return await service.set_status(ctx, workflow_id, body)


@router.post("/workflows/{workflow_id}/runs", status_code=201, operation_id="startWorkflow")
async def start_workflow(workflow_id: UUID, body: StartWorkflow, ctx: Runs) -> WorkflowRunDetail:
    return await runs.get(ctx, await runs.start(ctx, workflow_id, body))


@router.get("/workflow-overview", operation_id="getWorkflowOverview")
async def get_workflow_overview(
    ctx: Workspace, days: Annotated[int, Query(ge=1, le=90)] = 14
) -> Overview:
    return await runs.overview(ctx, days)


@router.get("/workflow-runs", operation_id="listWorkflowRuns")
async def list_workflow_runs(
    ctx: Workspace, paging: Paging, view: RunView = "all", workflow_id: UUID | None = None
) -> Page[WorkflowRun]:
    return await runs.search(ctx, paging, view=view, workflow_id=workflow_id)


@router.get("/workflow-runs/{workflow_run_id}", operation_id="getWorkflowRun")
async def get_workflow_run(workflow_run_id: UUID, ctx: Workspace) -> WorkflowRunDetail:
    return await runs.get(ctx, workflow_run_id)


# Who may control a run depends on the run, so the service decides.
@router.post("/workflow-runs/{workflow_run_id}/pause", operation_id="pauseWorkflowRun")
async def pause_workflow_run(workflow_run_id: UUID, ctx: Workspace) -> WorkflowRunDetail:
    return await runs.pause(ctx, workflow_run_id)


@router.post("/workflow-runs/{workflow_run_id}/resume", operation_id="resumeWorkflowRun")
async def resume_workflow_run(workflow_run_id: UUID, ctx: Workspace) -> WorkflowRunDetail:
    return await runs.resume(ctx, workflow_run_id)


@router.post("/workflow-runs/{workflow_run_id}/cancel", operation_id="cancelWorkflowRun")
async def cancel_workflow_run(workflow_run_id: UUID, ctx: Workspace) -> WorkflowRunDetail:
    return await runs.cancel(ctx, workflow_run_id)


@router.post("/workflow-runs/{workflow_run_id}/retry", operation_id="retryWorkflowRun")
async def retry_workflow_run(workflow_run_id: UUID, ctx: Workspace) -> WorkflowRunDetail:
    return await runs.retry(ctx, workflow_run_id)


# Names and hosts only. People who build workflows have to choose one.
@router.get("/connections", operation_id="listConnections")
async def list_connections(ctx: Workspace) -> list[Connection]:
    if not ctx.can(Permission.WORKFLOWS_MANAGE):
        ctx.require(Permission.INTEGRATIONS_MANAGE)
    return await connections.list_all(ctx)


@router.post("/connections", status_code=201, operation_id="createConnection")
async def create_connection(body: SaveConnection, ctx: Connects, ai: UsesAI) -> NewConnection:
    return await connections.create(ctx, ai, body)


@router.put("/connections/{connection_id}", operation_id="updateConnection")
async def update_connection(
    connection_id: UUID, body: SaveConnection, ctx: Connects, ai: UsesAI
) -> Connection:
    return await connections.update(ctx, ai, connection_id, body)


@router.delete("/connections/{connection_id}", status_code=204, operation_id="deleteConnection")
async def delete_connection(connection_id: UUID, ctx: Connects) -> None:
    await connections.delete(ctx, connection_id)
