from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.tasks import service
from imboni.modules.tasks.service import (
    AgentWork,
    SaveTask,
    SetTaskStatus,
    Task,
    TaskStatus,
    TaskView,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/tasks", tags=["tasks"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.TASKS_READ))]
Creates = Annotated[WorkspaceContext, Depends(require(Permission.TASKS_CREATE))]


@router.get("", operation_id="listTasks")
async def list_tasks(
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    view: TaskView = "active",
    status: TaskStatus | None = None,
    department_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> Page[Task]:
    return await service.search(
        ctx,
        paging,
        query=q or None,
        view=view,
        status=status,
        department_id=department_id,
        agent_id=agent_id,
    )


@router.post("", status_code=201, operation_id="createTask")
async def create_task(body: SaveTask, ctx: Creates) -> Task:
    return await service.create(ctx, body)


@router.get("/{task_id}", operation_id="getTask")
async def get_task(task_id: UUID, ctx: Reads) -> Task:
    return await service.get(ctx, task_id)


# Who may change a task depends on the task, so the service decides.
@router.put("/{task_id}", operation_id="updateTask")
async def update_task(task_id: UUID, body: SaveTask, ctx: Reads) -> Task:
    return await service.update(ctx, task_id, body)


@router.put("/{task_id}/status", operation_id="setTaskStatus")
async def set_task_status(task_id: UUID, body: SetTaskStatus, ctx: Reads) -> Task:
    return await service.set_status(ctx, task_id, body.status)


agent_router = APIRouter(prefix="/v1/workspaces/{workspace_id}/agents", tags=["tasks"])


@agent_router.get("/{agent_id}/work", operation_id="getAgentWork")
async def get_agent_work(agent_id: UUID, ctx: Reads) -> AgentWork:
    ctx.require(Permission.AGENTS_READ)
    return await service.agent_work(ctx, agent_id)
