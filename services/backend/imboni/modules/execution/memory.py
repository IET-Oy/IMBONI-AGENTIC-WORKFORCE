"""What an AI employee remembers. People see all of it and decide what stays."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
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


async def list_for(ctx: WorkspaceContext, agent_id: UUID) -> list[Memory]:
    await agents.get(ctx, agent_id)
    rows = await fetch_all(
        ctx.conn,
        "select m.*, t.title as task_title from app.agent_memories m"
        " left join app.tasks t on t.id = m.task_id where m.tenant_id = %s and m.agent_id = %s"
        " order by m.status desc, m.created_at desc limit 200",
        (ctx.tenant_id, agent_id),
    )
    return [Memory.model_validate(row) for row in rows]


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


async def add(ctx: WorkspaceContext, agent_id: UUID, body: SaveMemory) -> list[Memory]:
    await _change(ctx, agent_id, "agent.memory_added")
    await ctx.conn.execute(
        "insert into app.agent_memories (tenant_id, agent_id, content, status, written_by)"
        " select %s, %s, %s, 'active', coalesce(nullif(full_name, ''), email)"
        " from app.users where id = %s",
        (ctx.tenant_id, agent_id, body.content, ctx.user_id),
    )
    return await list_for(ctx, agent_id)


async def accept(ctx: WorkspaceContext, agent_id: UUID, memory_id: UUID) -> list[Memory]:
    await _require(ctx, agent_id, memory_id)
    await _change(ctx, agent_id, "agent.memory_accepted")
    await ctx.conn.execute(
        "update app.agent_memories set status = 'active' where id = %s and tenant_id = %s",
        (memory_id, ctx.tenant_id),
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
