from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.workforce import agents, departments
from imboni.modules.workforce.agents import Agent, AgentStatus, SaveAgent
from imboni.modules.workforce.departments import Department, SaveDepartment

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["workforce"])
ManagesDepartments = Annotated[WorkspaceContext, Depends(require(Permission.DEPARTMENTS_MANAGE))]
ReadsAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_READ))]
ManagesAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_MANAGE))]


@router.get("/departments", operation_id="listDepartments")
async def list_departments(ctx: Workspace) -> list[Department]:
    return await departments.list_departments(ctx)


@router.post("/departments", status_code=201, operation_id="createDepartment")
async def create_department(body: SaveDepartment, ctx: ManagesDepartments) -> Department:
    return await departments.create(ctx, body)


@router.put("/departments/{department_id}", operation_id="updateDepartment")
async def update_department(
    department_id: UUID, body: SaveDepartment, ctx: ManagesDepartments
) -> Department:
    return await departments.update(ctx, department_id, body)


@router.get("/agents", operation_id="listAgents")
async def list_agents(
    ctx: ReadsAgents,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    department_id: UUID | None = None,
    status: AgentStatus | None = None,
) -> Page[Agent]:
    return await agents.search(
        ctx, paging, query=q or None, department_id=department_id, status=status
    )


@router.post("/agents", status_code=201, operation_id="createAgent")
async def create_agent(body: SaveAgent, ctx: ManagesAgents) -> Agent:
    return await agents.create(ctx, body)


@router.get("/agents/{agent_id}", operation_id="getAgent")
async def get_agent(agent_id: UUID, ctx: ReadsAgents) -> Agent:
    return await agents.get(ctx, agent_id)


@router.put("/agents/{agent_id}", operation_id="updateAgent")
async def update_agent(agent_id: UUID, body: SaveAgent, ctx: ManagesAgents) -> Agent:
    return await agents.update(ctx, agent_id, body)
