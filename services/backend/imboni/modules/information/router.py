from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.information import requests
from imboni.modules.information.requests import (
    AnswerRequest,
    CancelRequest,
    Counts,
    InformationRequest,
    Reassign,
    RequestDetail,
    Review,
)
from imboni.modules.records.service import Added
from imboni.modules.requirements import service as requirements
from imboni.modules.requirements.service import (
    InformationSettings,
    Requirement,
    SaveInformationSettings,
    SaveRequirement,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["information requests"])
ReadsAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_READ))]
ManagesAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_MANAGE))]
ManagesAI = Annotated[WorkspaceContext, Depends(require(Permission.AI_MANAGE))]


# People see what they were asked for. The query decides about the rest.
@router.get("/information-requests", operation_id="listInformationRequests")
async def list_requests(
    ctx: Workspace,
    paging: Paging,
    mine: bool = False,
    show: Literal["all", "waiting", "open", "overdue", "to_check", "closed"] = "all",
    department_id: UUID | None = None,
    task_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[InformationRequest]:
    return await requests.search(
        ctx,
        paging,
        mine=mine,
        show=show,
        department_id=department_id,
        task_id=task_id,
        query=q or None,
    )


@router.get("/information-requests/counts", operation_id="countInformationRequests")
async def count(ctx: Workspace) -> Counts:
    return await requests.counts(ctx)


@router.get("/information-requests/{request_id}", operation_id="getInformationRequest")
async def get_request(request_id: UUID, ctx: Workspace) -> RequestDetail:
    return await requests.detail(ctx, request_id)


@router.post("/information-requests/{request_id}/answer", operation_id="answerInformationRequest")
async def answer(request_id: UUID, body: AnswerRequest, ctx: Workspace) -> RequestDetail:
    return await requests.answer(ctx, request_id, body)


@router.post("/information-requests/{request_id}/review", operation_id="reviewInformationRequest")
async def review(request_id: UUID, body: Review, ctx: Workspace) -> RequestDetail:
    return await requests.review(ctx, request_id, body)


@router.post("/information-requests/{request_id}/cancel", operation_id="cancelInformationRequest")
async def cancel(request_id: UUID, body: CancelRequest, ctx: Workspace) -> RequestDetail:
    return await requests.cancel(ctx, request_id, body)


@router.post(
    "/information-requests/{request_id}/reassign", operation_id="reassignInformationRequest"
)
async def reassign(request_id: UUID, body: Reassign, ctx: Workspace) -> RequestDetail:
    return await requests.reassign(ctx, request_id, body)


@router.post("/information-requests/{request_id}/record", operation_id="confirmRecordChange")
async def confirm_record(request_id: UUID, ctx: Workspace) -> RequestDetail:
    return await requests.confirm_record(ctx, request_id)


@router.get("/information-settings", operation_id="getInformationSettings")
async def get_settings(ctx: ReadsAgents) -> InformationSettings:
    return await requirements.get_settings(ctx)


@router.put("/information-settings", operation_id="saveInformationSettings")
async def save_settings(body: SaveInformationSettings, ctx: ManagesAI) -> InformationSettings:
    return await requirements.save_settings(ctx, body)


@router.post("/information-settings/look", operation_id="lookForMissingInformation")
async def look(ctx: ManagesAgents) -> InformationSettings:
    return await requirements.look_now(ctx)


@router.get("/requirements", operation_id="listRequirements")
async def list_requirements(
    ctx: ReadsAgents, department_id: UUID | None = None
) -> list[Requirement]:
    return await requirements.search(ctx, department_id)


@router.post("/requirements", status_code=201, operation_id="createRequirement")
async def create_requirement(body: SaveRequirement, ctx: ManagesAgents) -> Requirement:
    return await requirements.create(ctx, body)


@router.post("/requirements/defaults", operation_id="addDefaultRequirements")
async def add_defaults(ctx: ManagesAgents) -> Added:
    return await requirements.add_defaults(ctx)


@router.put("/requirements/{requirement_id}", operation_id="updateRequirement")
async def update_requirement(
    requirement_id: UUID, body: SaveRequirement, ctx: ManagesAgents
) -> Requirement:
    return await requirements.update(ctx, requirement_id, body)
