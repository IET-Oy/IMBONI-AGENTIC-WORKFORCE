from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.permissions import Permission
from imboni.modules.roles import service
from imboni.modules.roles.service import PermissionInfo, Role, SaveRole

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["roles"])
CanManage = Annotated[WorkspaceContext, Depends(require(Permission.ROLES_MANAGE))]


@router.get("/permissions", operation_id="listPermissions")
async def list_permissions(ctx: Workspace) -> list[PermissionInfo]:
    return await service.list_permissions(ctx)


@router.get("/roles", operation_id="listRoles")
async def list_roles(ctx: Workspace) -> list[Role]:
    return await service.list_roles(ctx)


@router.post("/roles", status_code=201, operation_id="createRole")
async def create_role(body: SaveRole, ctx: CanManage) -> Role:
    return await service.create(ctx, body)


@router.put("/roles/{role_id}", operation_id="updateRole")
async def update_role(role_id: UUID, body: SaveRole, ctx: CanManage) -> Role:
    return await service.update(ctx, role_id, body)


@router.delete("/roles/{role_id}", status_code=204, operation_id="deleteRole")
async def delete_role(role_id: UUID, ctx: CanManage) -> None:
    await service.delete(ctx, role_id)
