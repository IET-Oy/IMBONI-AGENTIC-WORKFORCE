"""What an AI employee remembers. People see all of it and decide what stays."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.knowledge import settings
from imboni.modules.workforce import agents


class SaveMemory(BaseModel):
    content: Annotated[str, text(1000, 3)]


class Memory(BaseModel):
    id: UUID
    content: str
    # suggested: written by the AI employee, and not used until a person accepts it.
    status: Literal["suggested", "active"]
    task_id: UUID | None
    task_title: str | None
    execution_id: UUID | None
    written_by: str
    created_at: datetime
    # Forgotten on this day. None: kept until a person deletes it.
    expires_on: date | None
    # What it was noted from. The note is only used for people who may see all of these.
    sources: list[str]
    # The reader may not see one of the sources, so the text is left out.
    hidden: bool


class KeepMemory(BaseModel):
    expires_on: date | None


# Row level security leaves out documents that the reader may not see.
HIDDEN = """exists (select from app.memory_documents l where l.tenant_id = m.tenant_id
  and l.memory_id = m.id and not exists (select from app.documents d where d.id = l.document_id))"""


async def list_for(ctx: WorkspaceContext, agent_id: UUID) -> list[Memory]:
    await agents.get(ctx, agent_id)
    rows = await fetch_all(
        ctx.conn,
        f"select m.*, t.title as task_title, {HIDDEN} as hidden,"  # noqa: S608 - a constant
        " array(select d.name from app.memory_documents l join app.documents d"
        "   on d.id = l.document_id where l.memory_id = m.id order by d.name) as sources"
        " from app.agent_memories m"
        " left join app.tasks t on t.id = m.task_id where m.tenant_id = %s and m.agent_id = %s"
        " order by m.status desc, m.created_at desc limit 200",
        (ctx.tenant_id, agent_id),
    )
    reads = ctx.can(Permission.DOCUMENTS_READ)
    notes = []
    for row in rows:
        hidden = row["hidden"] or (bool(row["sources"]) and not reads)
        text = "Noted from a document you can't see." if hidden else row["content"]
        sources = row["sources"] if reads else []
        notes.append(
            Memory.model_validate({**row, "content": text, "hidden": hidden, "sources": sources})
        )
    return notes


async def _change(ctx: WorkspaceContext, agent_id: UUID, action: str) -> None:
    agent = await agents.get(ctx, agent_id)
    ctx.require_in(Permission.AGENTS_MANAGE, agent.department_id)
    await audit.record(
        ctx, action, target_type="agent", target_id=agent_id, target_label=agent.display_name
    )


async def _require(ctx: WorkspaceContext, agent_id: UUID, memory_id: UUID) -> None:
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.agent_memories where id = %s and agent_id = %s and tenant_id = %s",
        (memory_id, agent_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(404, "memory_not_found", "This note was not found.")


async def _usual_end(ctx: WorkspaceContext) -> date | None:
    return await settings.day_after(ctx, (await settings.load(ctx)).agent_note_days)


async def add(ctx: WorkspaceContext, agent_id: UUID, body: SaveMemory) -> list[Memory]:
    await _change(ctx, agent_id, "agent.memory_added")
    await ctx.conn.execute(
        "insert into app.agent_memories (tenant_id, agent_id, content, status, expires_on,"
        " written_by) select %s, %s, %s, 'active', %s, coalesce(nullif(full_name, ''), email)"
        " from app.users where id = %s",
        (ctx.tenant_id, agent_id, body.content, await _usual_end(ctx), ctx.user_id),
    )
    return await list_for(ctx, agent_id)


async def accept(ctx: WorkspaceContext, agent_id: UUID, memory_id: UUID) -> list[Memory]:
    await _require(ctx, agent_id, memory_id)
    await _change(ctx, agent_id, "agent.memory_accepted")
    await ctx.conn.execute(
        "update app.agent_memories set status = 'active', expires_on = %s"
        " where id = %s and tenant_id = %s",
        (await _usual_end(ctx), memory_id, ctx.tenant_id),
    )
    return await list_for(ctx, agent_id)


async def keep(
    ctx: WorkspaceContext, agent_id: UUID, memory_id: UUID, body: KeepMemory
) -> list[Memory]:
    """Decide for one note how long it is kept."""
    await _require(ctx, agent_id, memory_id)
    tomorrow = await settings.day_after(ctx, 1)
    if body.expires_on and tomorrow and body.expires_on < tomorrow:
        raise AppError(422, "invalid_date", "Choose a day after today.")
    await _change(ctx, agent_id, "agent.memory_kept")
    await ctx.conn.execute(
        "update app.agent_memories set expires_on = %s where id = %s and tenant_id = %s",
        (body.expires_on, memory_id, ctx.tenant_id),
    )
    return await list_for(ctx, agent_id)


async def forget(ctx: WorkspaceContext, agent_id: UUID, memory_id: UUID) -> list[Memory]:
    await _require(ctx, agent_id, memory_id)
    await _change(ctx, agent_id, "agent.memory_removed")
    await ctx.conn.execute(
        "delete from app.agent_memories where id = %s and tenant_id = %s",
        (memory_id, ctx.tenant_id),
    )
    return await list_for(ctx, agent_id)
