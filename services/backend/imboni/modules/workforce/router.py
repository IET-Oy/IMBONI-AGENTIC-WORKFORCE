from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile

from imboni.adapters.storage import Storage
from imboni.core.context import Workspace, WorkspaceContext, WorkspaceSession, require, session
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.entitlements.service import AI_REQUESTS_PER_DAY
from imboni.modules.intelligence import connections
from imboni.modules.intelligence.router import UsesAI
from imboni.modules.workforce import agents, departments, generator, portraits, studio, templates
from imboni.modules.workforce.agents import (
    Agent,
    AgentOrder,
    AgentStatus,
    AgentSummary,
    AgentVersion,
    CreateAgent,
    SetAgentStatus,
    UpdateAgent,
)
from imboni.modules.workforce.catalogue import Catalogue, catalogue
from imboni.modules.workforce.departments import (
    Added,
    Department,
    DepartmentDetail,
    SaveDepartment,
    UpdateDepartment,
)
from imboni.modules.workforce.generator import (
    DrawnPortrait,
    GenerateRequest,
    PortraitRequest,
    Proposal,
)
from imboni.modules.workforce.portraits import Crop
from imboni.modules.workforce.profile import AgentProfile
from imboni.modules.workforce.studio import (
    DraftRequest,
    Preview,
    ProfileDraft,
)
from imboni.modules.workforce.templates import SaveTemplate, Template

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["workforce"])
ManagesDepartments = Annotated[WorkspaceContext, Depends(require(Permission.DEPARTMENTS_MANAGE))]
ReadsAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_READ))]
ManagesAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_MANAGE))]
# Doesn't hold a database connection while an AI provider answers.
AgentSession = Annotated[WorkspaceSession, Depends(session(Permission.AGENTS_MANAGE))]


def _portraits(request: Request) -> Storage:
    storage: Storage = request.app.state.portraits
    return storage


Pictures = Annotated[Storage, Depends(_portraits)]


@router.get("/departments", operation_id="listDepartments")
async def list_departments(ctx: Workspace) -> list[Department]:
    return await departments.list_departments(ctx)


@router.post("/departments", status_code=201, operation_id="createDepartment")
async def create_department(body: SaveDepartment, ctx: ManagesDepartments) -> DepartmentDetail:
    return await departments.create(ctx, body)


@router.post("/departments/defaults", operation_id="addDefaultDepartments")
async def add_default_departments(ctx: ManagesDepartments) -> Added:
    return await departments.add_defaults(ctx)


@router.get("/departments/{department_id}", operation_id="getDepartment")
async def get_department(department_id: UUID, ctx: Workspace) -> DepartmentDetail:
    return await departments.get(ctx, department_id)


@router.put("/departments/{department_id}", operation_id="updateDepartment")
async def update_department(
    department_id: UUID, body: UpdateDepartment, ctx: ManagesDepartments
) -> DepartmentDetail:
    return await departments.update(ctx, department_id, body)


@router.get("/agents", operation_id="listAgents")
async def list_agents(
    ctx: ReadsAgents,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    department_id: UUID | None = None,
    status: AgentStatus | None = None,
    order: AgentOrder = "name",
) -> Page[AgentSummary]:
    return await agents.search(
        ctx, paging, query=q or None, department_id=department_id, status=status, order=order
    )


@router.post("/agents", status_code=201, operation_id="createAgent")
async def create_agent(body: CreateAgent, ctx: ManagesAgents) -> Agent:
    return await templates.create_agent(ctx, body)


@router.post("/agents/default-team", operation_id="addDefaultTeam")
async def add_default_team(ctx: ManagesAgents) -> Added:
    return await templates.add_default_team(ctx)


@router.get("/agents/{agent_id}", operation_id="getAgent")
async def get_agent(agent_id: UUID, ctx: ReadsAgents) -> Agent:
    return await agents.get(ctx, agent_id)


@router.put("/agents/{agent_id}", operation_id="updateAgent")
async def update_agent(agent_id: UUID, body: UpdateAgent, ctx: ManagesAgents) -> Agent:
    return await agents.update(ctx, agent_id, body)


@router.put("/agents/{agent_id}/status", operation_id="setAgentStatus")
async def set_agent_status(agent_id: UUID, body: SetAgentStatus, ctx: ManagesAgents) -> Agent:
    return await agents.set_status(ctx, agent_id, body)


@router.post("/agents/{agent_id}/duplicate", status_code=201, operation_id="duplicateAgent")
async def duplicate_agent(agent_id: UUID, ctx: ManagesAgents) -> Agent:
    return await templates.duplicate(ctx, agent_id)


@router.post("/agents/{agent_id}/restore-default", operation_id="restoreAgentDefault")
async def restore_agent_default(agent_id: UUID, ctx: ManagesAgents) -> Agent:
    return await templates.restore_default(ctx, agent_id)


@router.get("/agents/{agent_id}/versions", operation_id="listAgentVersions")
async def list_agent_versions(
    agent_id: UUID, ctx: ReadsAgents, paging: Paging
) -> Page[AgentVersion]:
    return await agents.list_versions(ctx, agent_id, paging)


@router.post("/agents/{agent_id}/versions/{version}/restore", operation_id="restoreAgentVersion")
async def restore_agent_version(agent_id: UUID, version: int, ctx: ManagesAgents) -> Agent:
    return await agents.restore_version(ctx, agent_id, version)


@router.put("/agents/{agent_id}/portrait", operation_id="setAgentPortrait")
async def set_agent_portrait(
    agent_id: UUID,
    ctx: ManagesAgents,
    storage: Pictures,
    file: UploadFile,
    left: Annotated[float | None, Form()] = None,
    top: Annotated[float | None, Form()] = None,
    width: Annotated[float | None, Form()] = None,
) -> Agent:
    content = await file.read(portraits.MAX_BYTES + 1)
    if len(content) > portraits.MAX_BYTES:
        raise AppError(413, "file_too_large", "Pictures can be up to 5 MB.")
    crop = None
    if left is not None and top is not None and width is not None:
        if not (0 <= left <= 1 and 0 <= top <= 1 and 0 < width <= 1):
            raise AppError(422, "invalid_crop", "The crop is outside the picture.")
        crop = Crop(left=left, top=top, width=width)
    return await portraits.replace(ctx, storage, agent_id, content, crop)


@router.delete("/agents/{agent_id}/portrait", operation_id="removeAgentPortrait")
async def remove_agent_portrait(agent_id: UUID, ctx: ManagesAgents, storage: Pictures) -> Agent:
    return await portraits.remove(ctx, storage, agent_id)


@router.get(
    "/portraits/{portrait_id}",
    operation_id="getPortrait",
    response_class=Response,
    responses={200: {"content": {"image/webp": {}}}},
)
async def get_portrait(portrait_id: UUID, ctx: ReadsAgents, storage: Pictures) -> Response:
    return Response(
        await portraits.read(ctx, storage, portrait_id),
        media_type="image/webp",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.get("/agent-templates", operation_id="listAgentTemplates")
async def list_agent_templates(ctx: ReadsAgents) -> list[Template]:
    return await templates.list_templates(ctx)


@router.post("/agent-templates", status_code=201, operation_id="saveAgentTemplate")
async def save_agent_template(body: SaveTemplate, ctx: ManagesAgents) -> Template:
    return await templates.save_template(ctx, body)


@router.delete(
    "/agent-templates/{template_id}", status_code=204, operation_id="deleteAgentTemplate"
)
async def delete_agent_template(template_id: UUID, ctx: ManagesAgents, storage: Pictures) -> None:
    await templates.delete_template(ctx, storage, template_id)


@router.get("/agent-studio", operation_id="getAgentCatalogue")
async def get_agent_catalogue(ctx: ReadsAgents, ai: UsesAI) -> Catalogue:
    return catalogue(
        await connections.list_providers(ctx, ai), ai_requests_per_day=AI_REQUESTS_PER_DAY
    )


@router.post("/agent-studio/preview", operation_id="previewAgent")
async def preview_agent(body: AgentProfile, ctx: ManagesAgents) -> Preview:
    return await studio.preview(ctx, body)


@router.post("/agent-studio/draft", operation_id="draftAgentProfile")
async def draft_agent_profile(
    body: DraftRequest, session: AgentSession, ai: UsesAI
) -> ProfileDraft:
    return await studio.draft(session, ai, body)


@router.post("/agent-studio/proposals", status_code=201, operation_id="proposeAgent")
async def propose_agent(body: GenerateRequest, session: AgentSession, ai: UsesAI) -> Proposal:
    return await generator.propose(session, ai, body)


@router.post("/agent-studio/portrait", operation_id="drawPortrait")
async def draw_portrait(body: PortraitRequest, session: AgentSession, ai: UsesAI) -> DrawnPortrait:
    return await generator.portrait(session, ai, body)
