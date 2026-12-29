from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.governance import service
from imboni.modules.governance.service import (
    Approval,
    ApprovalStatus,
    DecideApproval,
    RequestApproval,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/approvals", tags=["governance"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_READ))]
Requests = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_REQUEST))]
Decides = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_DECIDE))]


@router.get("", operation_id="listApprovals")
async def list_approvals(
    ctx: Reads, paging: Paging, status: ApprovalStatus | None = None, for_me: bool = False
) -> Page[Approval]:
    return await service.search(ctx, paging, status=status, for_me=for_me)


@router.post("", status_code=201, operation_id="requestApproval")
async def request_approval(body: RequestApproval, ctx: Requests) -> Approval:
    return await service.request(ctx, body)


@router.get("/{approval_id}", operation_id="getApproval")
async def get_approval(approval_id: UUID, ctx: Reads) -> Approval:
    return await service.get(ctx, approval_id)


@router.post("/{approval_id}/decision", operation_id="decideApproval")
async def decide_approval(approval_id: UUID, body: DecideApproval, ctx: Decides) -> Approval:
    return await service.decide(ctx, approval_id, body)


@router.post("/{approval_id}/withdraw", operation_id="withdrawApproval")
async def withdraw_approval(approval_id: UUID, ctx: Requests) -> Approval:
    return await service.withdraw(ctx, approval_id)
