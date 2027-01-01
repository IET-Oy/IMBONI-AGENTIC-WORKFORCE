import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.notifications.service import notify
from imboni.modules.workforce import agents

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
    # Files of this conversation, or from the library.
    document_ids: Annotated[list[UUID], Field(max_length=10)] = []


class Attachment(BaseModel):
    id: UUID
    name: str
    size_bytes: int
    in_library: bool


class Mention(BaseModel):
    """The hashtag as it was written, and who it means whatever they are called now."""

    hashtag: str
    agent_id: UUID
    display_name: str


class Message(BaseModel):
    id: int
    # The person, or the person an AI employee was working for.
    author_user_id: UUID
    author_agent_id: UUID | None
    author_label: str
    body: str
    created_at: datetime
    mentions: list[Mention] = []
    # Only those that the reader may see.
    attachments: list[Attachment] = []


class AgentMessage(Message):
    channel_id: UUID
    channel_name: str


class MessageList(BaseModel):
    """Newest first. Pass the last id as `before` to read further back."""

    items: list[Message]
    has_more: bool


_SELECT = """
    select c.id, c.name, c.description, c.is_archived,
      (select m.created_at from app.messages m
        where m.tenant_id = c.tenant_id and m.channel_id = c.id
        order by m.id desc limit 1) as last_message_at
    from app.channels c where c.tenant_id = %(tenant)s
"""


_MESSAGE = """
    select m.id, m.author_user_id, m.author_agent_id, m.author_label, m.body,
      m.created_at, m.channel_id,
      coalesce((select jsonb_agg(jsonb_build_object('hashtag', x.hashtag, 'agent_id', a.id,
          'display_name', a.display_name))
        from app.message_mentions x join app.agents a on a.id = x.agent_id
        where x.tenant_id = m.tenant_id and x.message_id = m.id), '[]') as mentions,
      coalesce((select jsonb_agg(jsonb_build_object('id', f.id, 'name', f.name, 'size_bytes',
          f.size_bytes, 'in_library', f.origin = 'library') order by f.created_at)
        from app.message_documents l join app.documents f on f.id = l.document_id
        where %(files)s and l.tenant_id = m.tenant_id and l.message_id = m.id), '[]')
        as attachments
    from app.messages m where m.tenant_id = %(tenant)s
"""
# Not inside a word, a link or another tag.
_HASHTAG = re.compile(r"(?<![\w#/&])#([a-z][a-z0-9_]{1,29})\b", re.IGNORECASE)


def _reader(ctx: WorkspaceContext) -> dict[str, object]:
    return {"tenant": ctx.tenant_id, "files": ctx.can(Permission.DOCUMENTS_READ)}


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
        _MESSAGE + " and m.channel_id = %(channel)s"
        " and (%(before)s::bigint is null or m.id < %(before)s) order by m.id desc limit %(limit)s",
        {
            **_reader(ctx),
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
    channel = await _get(ctx, channel_id)
    if channel.is_archived:
        raise AppError(409, "channel_archived", "This channel is archived.")
    row = await fetch_one(
        ctx.conn,
        "insert into app.messages (tenant_id, channel_id, author_user_id, author_agent_id,"
        " author_label, body) select %s, %s, id, %s,"
        " concat(%s::text || ' (AI) for ', coalesce(nullif(full_name, ''), email)), %s"
        " from app.users where id = %s"
        " returning id",
        (
            ctx.tenant_id,
            channel_id,
            ctx.agent and ctx.agent.id,
            ctx.agent and ctx.agent.name,
            body.body,
            ctx.user_id,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    # Saved by id, so the mention still works after the AI employee is renamed.
    await ctx.conn.execute(
        "insert into app.message_mentions (tenant_id, message_id, agent_id, hashtag)"
        " select tenant_id, %s, agent_id, hashtag from app.agent_hashtags"
        " where tenant_id = %s and hashtag = any(%s)",
        (row["id"], ctx.tenant_id, [h.lower() for h in _HASHTAG.findall(body.body)]),
    )
    await _attach(ctx, row["id"], list(dict.fromkeys(body.document_ids)))
    if ctx.agent:
        await _tell(ctx, channel)
    # Who and where, not what was said: that stays in the channel.
    await audit.record(
        ctx,
        "message.sent",
        target_type="channel",
        target_id=channel_id,
        target_label=channel.name,
        details={"message_id": row["id"]},
    )
    saved = await fetch_one(
        ctx.conn, _MESSAGE + " and m.id = %(id)s", {**_reader(ctx), "id": row["id"]}
    )
    return Message.model_validate(saved)


async def _tell(ctx: WorkspaceContext, channel: Channel) -> None:
    """Who asked for it and who took part. Once, until they have read it."""
    assert ctx.agent is not None  # noqa: S101 - the caller looked
    for row in await fetch_all(
        ctx.conn,
        "select m.user_id from app.memberships m where m.tenant_id = %(tenant)s"
        " and m.status = 'active' and (m.user_id = %(user)s or exists (select from app.messages x"
        "   where x.tenant_id = %(tenant)s and x.channel_id = %(channel)s"
        "   and x.author_user_id = m.user_id and x.author_agent_id is null))"
        " and not app.has_unread(m.tenant_id, m.user_id, %(channel)s) limit 50",
        {"tenant": ctx.tenant_id, "user": ctx.user_id, "channel": channel.id},
    ):
        title = f"{ctx.agent.name} (AI) wrote in #{channel.name}"
        await notify(ctx, row["user_id"], "agent_message", title, channel_id=channel.id)


async def _attach(ctx: WorkspaceContext, message_id: int, documents: list[UUID]) -> None:
    """Attaching shows a file to nobody new: each reader sees only the files they may see."""
    if not documents:
        return
    ctx.require(Permission.DOCUMENTS_READ)
    added = await ctx.conn.execute(
        "insert into app.message_documents (tenant_id, message_id, document_id)"
        " select tenant_id, %s, id from app.documents where tenant_id = %s and id = any(%s)"
        " and origin <> 'task'",
        (message_id, ctx.tenant_id, documents),
    )
    if added.rowcount != len(documents):
        raise AppError(422, "invalid_reference", "One of the files can't be attached.")


async def agent_messages(
    ctx: WorkspaceContext, agent_id: UUID, paging: PageParams
) -> Page[AgentMessage]:
    """Messages that mention an AI employee, by any hashtag it has had."""
    await agents.get(ctx, agent_id)
    return await paginate(
        ctx.conn,
        AgentMessage,
        f"select x.*, c.name as channel_name from ({_MESSAGE}) x"  # noqa: S608 - a constant
        " join app.channels c on c.id = x.channel_id"
        " where exists (select from app.message_mentions n where n.tenant_id = %(tenant)s"
        " and n.message_id = x.id and n.agent_id = %(agent)s)",
        {**_reader(ctx), "agent": agent_id},
        order="id desc",
        paging=paging,
    )
