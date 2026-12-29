from datetime import datetime
from typing import Annotated
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.modules.audit import service as audit

MESSAGE_PAGE = 50


class CreateChannel(BaseModel):
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{1,49}$"
        ),
    ]
    description: Annotated[str, text(300)] = ""


class UpdateChannel(BaseModel):
    description: Annotated[str, text(300)]
    is_archived: bool


class Channel(BaseModel):
    id: UUID
    name: str
    description: str
    is_archived: bool
    last_message_at: datetime | None


class SendMessage(BaseModel):
    body: Annotated[str, text(8000, 1)]


class Message(BaseModel):
    id: int
    author_user_id: UUID
    author_label: str
    body: str
    created_at: datetime


class MessageList(BaseModel):
    """Newest first. Pass the last id as `before` to read further back."""

    items: list[Message]
    has_more: bool


_SELECT = """
    select c.id, c.name, c.description, c.is_archived,
      (select max(created_at) from app.messages m
        where m.tenant_id = c.tenant_id and m.channel_id = c.id) as last_message_at
    from app.channels c where c.tenant_id = %(tenant)s
"""


async def list_channels(ctx: WorkspaceContext) -> list[Channel]:
    rows = await fetch_all(
        ctx.conn, _SELECT + " order by c.is_archived, c.name", {"tenant": ctx.tenant_id}
    )
    return [Channel.model_validate(row) for row in rows]


async def _get(ctx: WorkspaceContext, channel_id: UUID) -> Channel:
    row = await fetch_one(
        ctx.conn, _SELECT + " and c.id = %(id)s", {"tenant": ctx.tenant_id, "id": channel_id}
    )
    if row is None:
        raise AppError(404, "channel_not_found", "Channel not found.")
    return Channel.model_validate(row)


async def create_channel(ctx: WorkspaceContext, body: CreateChannel) -> Channel:
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.channels (tenant_id, name, description, created_by)"
            " values (%s, %s, %s, %s) returning id",
            (ctx.tenant_id, body.name, body.description, ctx.user_id),
        )
    except UniqueViolation as exc:
        raise AppError(409, "name_taken", "Another channel already has this name.") from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "channel.created",
        target_type="channel",
        target_id=row["id"],
        target_label=body.name,
    )
    return await _get(ctx, row["id"])


async def update_channel(ctx: WorkspaceContext, channel_id: UUID, body: UpdateChannel) -> Channel:
    before = await _get(ctx, channel_id)
    await ctx.conn.execute(
        "update app.channels set description = %s, is_archived = %s"
        " where id = %s and tenant_id = %s",
        (body.description, body.is_archived, channel_id, ctx.tenant_id),
    )
    after = await _get(ctx, channel_id)
    changes = audit.changes(before, after, ("description", "is_archived"))
    if changes:
        await audit.record(
            ctx,
            "channel.updated",
            target_type="channel",
            target_id=channel_id,
            target_label=after.name,
            details=changes,
        )
    return after


async def list_messages(ctx: WorkspaceContext, channel_id: UUID, before: int | None) -> MessageList:
    await _get(ctx, channel_id)
    rows = await fetch_all(
        ctx.conn,
        "select id, author_user_id, author_label, body, created_at from app.messages"
        " where tenant_id = %(tenant)s and channel_id = %(channel)s"
        " and (%(before)s::bigint is null or id < %(before)s) order by id desc limit %(limit)s",
        {
            "tenant": ctx.tenant_id,
            "channel": channel_id,
            "before": before,
            "limit": MESSAGE_PAGE + 1,
        },
    )
    return MessageList(
        items=[Message.model_validate(row) for row in rows[:MESSAGE_PAGE]],
        has_more=len(rows) > MESSAGE_PAGE,
    )


async def send_message(ctx: WorkspaceContext, channel_id: UUID, body: SendMessage) -> Message:
    """Messages are their own record, so they are not copied into the audit log."""
    if (await _get(ctx, channel_id)).is_archived:
        raise AppError(409, "channel_archived", "This channel is archived.")
    row = await fetch_one(
        ctx.conn,
        "insert into app.messages (tenant_id, channel_id, author_user_id, author_label, body)"
        " select %s, %s, id, coalesce(nullif(full_name, ''), email), %s"
        " from app.users where id = %s"
        " returning id, author_user_id, author_label, body, created_at",
        (ctx.tenant_id, channel_id, body.body, ctx.user_id),
    )
    return Message.model_validate(row)
