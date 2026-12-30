from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.tasks import details, projects, service
from imboni.modules.tasks.details import AddComment, AddDocument, TaskDetail
from imboni.modules.tasks.projects import Project, ProjectStatus, SaveProject
from imboni.modules.tasks.service import (
    AgentWork,
    SaveTask,
    SetProgress,
    SetTaskStatus,
    Task,
    TaskStatus,
    TaskView,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/tasks", tags=["tasks"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.TASKS_READ))]
Creates = Annotated[WorkspaceContext, Depends(require(Permission.TASKS_CREATE))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.TASKS_MANAGE))]


@router.get("", operation_id="listTasks")
async def list_tasks(
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    view: TaskView = "active",
    status: TaskStatus | None = None,
    department_id: UUID | None = None,
    agent_id: UUID | None = None,
    project_id: UUID | None = None,
) -> Page[Task]:
    return await service.search(
        ctx,
        paging,
        query=q or None,
        view=view,
        status=status,
        department_id=department_id,
        agent_id=agent_id,
        project_id=project_id,
    )


@router.post("", status_code=201, operation_id="createTask")
async def create_task(body: SaveTask, ctx: Creates) -> Task:
    return await service.create(ctx, body)


@router.get("/{task_id}", operation_id="getTask")
async def get_task(task_id: UUID, ctx: Reads) -> TaskDetail:
    return await details.get(ctx, task_id)


# Who may change a task depends on the task, so the service decides.
@router.put("/{task_id}", operation_id="updateTask")
async def update_task(task_id: UUID, body: SaveTask, ctx: Reads) -> Task:
    return await service.update(ctx, task_id, body)


@router.put("/{task_id}/status", operation_id="setTaskStatus")
async def set_task_status(task_id: UUID, body: SetTaskStatus, ctx: Reads) -> Task:
    return await service.set_status(ctx, task_id, body.status)


@router.put("/{task_id}/progress", operation_id="setTaskProgress")
async def set_task_progress(task_id: UUID, body: SetProgress, ctx: Reads) -> Task:
    return await service.set_progress(ctx, task_id, body.progress)


@router.post("/{task_id}/comments", status_code=201, operation_id="addTaskComment")
async def add_task_comment(task_id: UUID, body: AddComment, ctx: Creates) -> TaskDetail:
    ctx.require(Permission.TASKS_READ)
    await details.comment(ctx, task_id, body)
    return await details.get(ctx, task_id)


@router.post("/{task_id}/documents", status_code=201, operation_id="addTaskDocument")
async def add_task_document(task_id: UUID, body: AddDocument, ctx: Reads) -> TaskDetail:
    return await details.add_document(ctx, task_id, body)


@router.delete("/{task_id}/documents/{document_id}", operation_id="removeTaskDocument")
async def remove_task_document(task_id: UUID, document_id: UUID, ctx: Reads) -> TaskDetail:
    return await details.remove_document(ctx, task_id, document_id)


agent_router = APIRouter(prefix="/v1/workspaces/{workspace_id}/agents", tags=["tasks"])


@agent_router.get("/{agent_id}/work", operation_id="getAgentWork")
async def get_agent_work(agent_id: UUID, ctx: Reads) -> AgentWork:
    ctx.require(Permission.AGENTS_READ)
    return await service.agent_work(ctx, agent_id)


project_router = APIRouter(prefix="/v1/workspaces/{workspace_id}/projects", tags=["projects"])


@project_router.get("", operation_id="listProjects")
async def list_projects(
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: ProjectStatus | None = None,
) -> Page[Project]:
    return await projects.search(ctx, paging, query=q or None, status=status)


@project_router.post("", status_code=201, operation_id="createProject")
async def create_project(body: SaveProject, ctx: Manages) -> Project:
    return await projects.create(ctx, body)


@project_router.get("/{project_id}", operation_id="getProject")
async def get_project(project_id: UUID, ctx: Reads) -> Project:
    return await projects.get(ctx, project_id)


@project_router.put("/{project_id}", operation_id="updateProject")
async def update_project(project_id: UUID, body: SaveProject, ctx: Manages) -> Project:
    return await projects.update(ctx, project_id, body)
