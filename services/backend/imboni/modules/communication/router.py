from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.communication import service
from imboni.modules.communication.service import (
    AgentMessage,
    Channel,
    CreateChannel,
    Message,
    MessageList,
    SendMessage,
    UpdateChannel,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/channels", tags=["communication"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.MESSAGES_READ))]
Sends = Annotated[WorkspaceContext, Depends(require(Permission.MESSAGES_SEND))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.CHANNELS_MANAGE))]


@router.get("", operation_id="listChannels")
async def list_channels(ctx: Reads) -> list[Channel]:
    return await service.list_channels(ctx)


@router.post("", status_code=201, operation_id="createChannel")
async def create_channel(body: CreateChannel, ctx: Manages) -> Channel:
    return await service.create_channel(ctx, body)


@router.patch("/{channel_id}", operation_id="updateChannel")
async def update_channel(channel_id: UUID, body: UpdateChannel, ctx: Manages) -> Channel:
    return await service.update_channel(ctx, channel_id, body)


@router.get("/{channel_id}/messages", operation_id="listMessages")
async def list_messages(channel_id: UUID, ctx: Reads, before: int | None = None) -> MessageList:
    return await service.list_messages(ctx, channel_id, before)


@router.post("/{channel_id}/messages", status_code=201, operation_id="sendMessage")
async def send_message(channel_id: UUID, body: SendMessage, ctx: Sends) -> Message:
    return await service.send_message(ctx, channel_id, body)


agent_router = APIRouter(prefix="/v1/workspaces/{workspace_id}/agents", tags=["communication"])


@agent_router.get("/{agent_id}/messages", operation_id="listAgentMessages")
async def list_agent_messages(agent_id: UUID, ctx: Reads, paging: Paging) -> Page[AgentMessage]:
    ctx.require(Permission.AGENTS_READ)
    return await service.agent_messages(ctx, agent_id, paging)
