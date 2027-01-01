from typing import Annotated

from fastapi import APIRouter, Depends

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.delivery import service
from imboni.modules.delivery.service import (
    EmailStatus,
    NotificationSettings,
    Preferences,
    SaveNotificationSettings,
    SavePreferences,
    SentEmail,
)
from imboni.modules.integrations.router import UsesServices

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/notifications", tags=["notifications"])
Updates = Annotated[WorkspaceContext, Depends(require(Permission.WORKSPACE_UPDATE))]


@router.get("/preferences", operation_id="getNotificationPreferences")
async def get_preferences(ctx: Workspace) -> Preferences:
    return await service.preferences(ctx)


@router.put("/preferences", operation_id="saveNotificationPreferences")
async def save_preferences(body: SavePreferences, ctx: Workspace) -> Preferences:
    return await service.save_preferences(ctx, body)


@router.get("/settings", operation_id="getNotificationSettings")
async def get_settings(ctx: Updates, services: UsesServices) -> NotificationSettings:
    return await service.get_settings(ctx, services)


@router.put("/settings", operation_id="saveNotificationSettings")
async def save_settings(
    body: SaveNotificationSettings, ctx: Updates, services: UsesServices
) -> NotificationSettings:
    return await service.save_settings(ctx, services, body)


@router.get("/emails", operation_id="listNotificationEmails")
async def list_emails(
    ctx: Updates, paging: Paging, status: EmailStatus | None = None
) -> Page[SentEmail]:
    return await service.emails(ctx, paging, status=status)
