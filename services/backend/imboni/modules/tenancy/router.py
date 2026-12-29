from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from imboni.core.context import UserConnection, Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission, Role
from imboni.modules.tenancy import invitations, members, workspaces
from imboni.modules.tenancy.schemas import (
    CreatedInvitation,
    CreateInvitation,
    CreateWorkspace,
    Invitation,
    InvitationPreview,
    InvitationStatus,
    InvitationToken,
    Member,
    MemberStatus,
    UpdateMember,
    WorkspaceDetail,
    WorkspaceRef,
    WorkspaceSettings,
)

router = APIRouter(prefix="/v1", tags=["workspace"])

CanUpdate = Annotated[WorkspaceContext, Depends(require(Permission.WORKSPACE_UPDATE))]
CanRead = Annotated[WorkspaceContext, Depends(require(Permission.MEMBERS_READ))]
CanManage = Annotated[WorkspaceContext, Depends(require(Permission.MEMBERS_MANAGE))]


@router.post("/workspaces", status_code=201, operation_id="createWorkspace")
async def create_workspace(body: CreateWorkspace, conn: UserConnection) -> WorkspaceRef:
    return WorkspaceRef(workspace_id=await workspaces.create(conn, body))


@router.get("/workspaces/{workspace_id}", operation_id="getWorkspace")
async def get_workspace(ctx: Workspace) -> WorkspaceDetail:
    return await workspaces.detail(ctx)


@router.put("/workspaces/{workspace_id}", operation_id="updateWorkspace")
async def update_workspace(body: WorkspaceSettings, ctx: CanUpdate) -> WorkspaceDetail:
    return await workspaces.update(ctx, body)


@router.get("/workspaces/{workspace_id}/members", operation_id="listMembers")
async def list_members(
    ctx: CanRead,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Role | None = None,
    status: MemberStatus | None = None,
    sort: members.MemberSort = "name",
) -> Page[Member]:
    return await members.search(ctx, paging, query=q or None, role=role, status=status, sort=sort)


@router.patch("/workspaces/{workspace_id}/members/{member_id}", operation_id="updateMember")
async def update_member(member_id: UUID, body: UpdateMember, ctx: CanManage) -> Member:
    return await members.update(ctx, member_id, body)


@router.delete(
    "/workspaces/{workspace_id}/members/{member_id}", status_code=204, operation_id="removeMember"
)
async def remove_member(member_id: UUID, ctx: Workspace) -> None:
    await members.remove(ctx, member_id)


@router.get("/workspaces/{workspace_id}/invitations", operation_id="listInvitations")
async def list_invitations(
    ctx: CanManage, paging: Paging, status: InvitationStatus | None = None
) -> Page[Invitation]:
    return await invitations.search(ctx, paging, status=status)


@router.post(
    "/workspaces/{workspace_id}/invitations", status_code=201, operation_id="createInvitation"
)
async def create_invitation(
    body: CreateInvitation, ctx: CanManage, request: Request
) -> CreatedInvitation:
    return await invitations.create(ctx, body, request.app.state.settings.web_origin)


@router.post(
    "/workspaces/{workspace_id}/invitations/{invitation_id}/revoke",
    status_code=204,
    operation_id="revokeInvitation",
)
async def revoke_invitation(invitation_id: UUID, ctx: CanManage) -> None:
    await invitations.revoke(ctx, invitation_id)


@router.post("/invitations/preview", operation_id="previewInvitation")
async def preview_invitation(body: InvitationToken, conn: UserConnection) -> InvitationPreview:
    return await invitations.preview(conn, body.token)


@router.post("/invitations/accept", operation_id="acceptInvitation")
async def accept_invitation(body: InvitationToken, conn: UserConnection) -> WorkspaceRef:
    return WorkspaceRef(workspace_id=await invitations.accept(conn, body.token))
