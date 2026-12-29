from fastapi import APIRouter

from imboni.core.context import Workspace
from imboni.modules.notifications import service
from imboni.modules.notifications.service import Notifications

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/notifications", tags=["notifications"])


@router.get("", operation_id="listNotifications")
async def list_notifications(ctx: Workspace) -> Notifications:
    return await service.latest(ctx)


@router.post("/read", operation_id="readNotifications")
async def read_notifications(ctx: Workspace) -> Notifications:
    return await service.mark_read(ctx)
