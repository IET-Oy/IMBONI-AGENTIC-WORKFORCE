"""The protocol between AI employees. One message says who asks whom for what, why, by when and
with which data. What was said never changes; only its status does."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit

# instruction and reply: a person and the Chief. assignment: do this. handover: a finished result
# someone builds on. question: a teammate asks. guidance: a person answers or corrects.
MessageKind = Literal[
    "instruction", "reply", "assignment", "handover", "question", "guidance", "result"
]
MessageStatus = Literal["sent", "received", "answered", "failed", "withdrawn"]
Priority = Literal["low", "normal", "high", "urgent"]


class DataScope(BaseModel):
    """What the recipient may use for this. Nothing else of the initiative is shared."""

    documents: list[str] = []
    results_of: list[str] = []


class CollaborationMessage(BaseModel):
    id: UUID
    initiative_id: UUID | None
    initiative_title: str | None
    parent_task_id: UUID
    task_id: UUID
    task_title: str
    execution_id: UUID | None
    reply_to_id: UUID | None
    kind: MessageKind
    sender_agent_id: UUID | None
    sender_name: str
    recipient_agent_id: UUID | None
    recipient_name: str
    instruction: str
    context: str
    deliverable: str
    due_on: date | None
    priority: Priority
    data_scope: DataScope
    status: MessageStatus
    status_at: datetime
    created_at: datetime


_SELECT = """
    select m.*, i.title as initiative_title, t.title as task_title,
      coalesce(sa.display_name, nullif(su.full_name, ''), su.email, 'Former member') as sender_name,
      coalesce(ra.display_name, nullif(ru.full_name, ''), ru.email, 'Former member')
        as recipient_name
    from app.collaboration_messages m join app.tasks t on t.id = m.task_id
      left join app.initiatives i on i.id = m.initiative_id
      left join app.agents sa on sa.id = m.sender_agent_id
      left join app.users su on su.id = m.sender_user_id
      left join app.agents ra on ra.id = m.recipient_agent_id
      left join app.users ru on ru.id = m.recipient_user_id
    where m.tenant_id = %(tenant)s
"""


def cut(value: str, most: int) -> str:
    return value if len(value) <= most else value[: most - 20].rstrip() + "\n… (shortened)"


async def send(
    ctx: WorkspaceContext,
    kind: MessageKind,
    instruction: str,
    *,
    task_id: UUID,
    parent_task_id: UUID | None = None,
    initiative_id: UUID | None = None,
    # None: the person this work is for.
    sender: UUID | None,
    recipient: UUID | None,
    context: str = "",
    deliverable: str = "",
    due_on: date | None = None,
    priority: Priority = "normal",
    scope: DataScope | None = None,
    execution_id: UUID | None = None,
    reply_to_id: UUID | None = None,
) -> UUID:
    row = await fetch_one(
        ctx.conn,
        "insert into app.collaboration_messages (tenant_id, initiative_id, parent_task_id,"
        " task_id, execution_id, reply_to_id, kind, requested_by, sender_agent_id, sender_user_id,"
        " recipient_agent_id, recipient_user_id, instruction, context, deliverable, due_on,"
        " priority, data_scope) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s) returning id",
        (
            ctx.tenant_id,
            initiative_id,
            parent_task_id or task_id,
            task_id,
            execution_id,
            reply_to_id,
            kind,
            ctx.user_id,
            sender,
            None if sender else ctx.user_id,
            recipient,
            None if recipient else ctx.user_id,
            cut(instruction, 10_000),
            cut(context, 60_000),
            cut(deliverable, 2000),
            due_on,
            priority,
            Jsonb((scope or DataScope()).model_dump()),
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    message_id: UUID = row["id"]
    task = await fetch_one(
        ctx.conn,
        "select title from app.tasks where id = %s and tenant_id = %s",
        (task_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        "collaboration.sent",
        target_type="task",
        target_id=task_id,
        target_label=task["title"] if task else "",
        details={"kind": kind},
    )
    return message_id


async def mark(
    ctx: WorkspaceContext,
    status: MessageStatus,
    *,
    task_id: UUID,
    kinds: tuple[MessageKind, ...],
    was: tuple[MessageStatus, ...],
    execution_id: UUID | None = None,
) -> UUID | None:
    """Records what became of the messages for this work. Returns the newest one."""
    rows = await fetch_all(
        ctx.conn,
        "update app.collaboration_messages set status = %(status)s, status_at = now(),"
        " execution_id = coalesce(%(run)s, execution_id)"
        " where tenant_id = %(tenant)s and task_id = %(task)s and kind = any(%(kinds)s)"
        " and status = any(%(was)s) returning id, created_at",
        {
            "status": status,
            "run": execution_id,
            "tenant": ctx.tenant_id,
            "task": task_id,
            "kinds": list(kinds),
            "was": list(was),
        },
    )
    newest = max(rows, key=lambda r: r["created_at"], default=None)
    return newest["id"] if newest else None


async def close_request(
    ctx: WorkspaceContext, child_id: UUID, status: MessageStatus
) -> dict[str, Any] | None:
    """The request that started this passed-on run, and what became of it."""
    return await fetch_one(
        ctx.conn,
        "update app.collaboration_messages set status = %s, status_at = now()"
        " where tenant_id = %s and execution_id = %s and kind in ('assignment', 'question')"
        " returning *",
        (status, ctx.tenant_id, child_id),
    )


async def of_initiative(ctx: WorkspaceContext, initiative_id: UUID) -> list[CollaborationMessage]:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and m.initiative_id = %(id)s order by m.created_at, m.id limit 500",
        {"tenant": ctx.tenant_id, "id": initiative_id},
    )
    return [CollaborationMessage.model_validate(row) for row in rows]


async def inbox(ctx: WorkspaceContext, task_id: UUID, agent_id: UUID) -> list[CollaborationMessage]:
    """What this AI employee was told for this work. It sees nothing else of the initiative."""
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and m.task_id = %(task)s and m.recipient_agent_id = %(agent)s"
        " and m.status <> 'withdrawn' and m.kind in ('assignment', 'handover', 'guidance')"
        " order by m.created_at, m.id",
        {"tenant": ctx.tenant_id, "task": task_id, "agent": agent_id},
    )
    return [CollaborationMessage.model_validate(row) for row in rows]


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, agent_id: UUID | None
) -> Page[CollaborationMessage]:
    """The delegation history: between AI employees, for one's own work or all of it."""
    return await paginate(
        ctx.conn,
        CollaborationMessage,
        _SELECT + " and (%(read)s or m.requested_by = %(user)s) and m.sender_agent_id is not null"
        " and m.recipient_agent_id is not null and (%(agent)s::uuid is null"
        " or %(agent)s in (m.sender_agent_id, m.recipient_agent_id))",
        {
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "read": ctx.can(Permission.EXECUTIONS_READ),
            "agent": agent_id,
        },
        order="created_at desc, id",
        paging=paging,
    )


async def around(
    ctx: WorkspaceContext,
    task_ids: list[UUID],
    agent_id: UUID | None,
    since: datetime,
    until: datetime,
) -> list[CollaborationMessage]:
    """What AI employees told each other about these tasks, and what this one said and was told in
    that time. The newest fifty."""
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and (%(read)s or m.requested_by = %(user)s) and m.sender_agent_id is not null"
        " and m.recipient_agent_id is not null and m.created_at < %(until)s"
        " and (m.task_id = any(%(tasks)s) or m.parent_task_id = any(%(tasks)s)"
        " or (m.created_at >= %(since)s and %(agent)s::uuid in (m.sender_agent_id,"
        " m.recipient_agent_id))) order by m.created_at desc, m.id limit 50",
        {
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "read": ctx.can(Permission.EXECUTIONS_READ),
            "tasks": task_ids,
            "agent": agent_id,
            "since": since,
            "until": until,
        },
    )
    return [CollaborationMessage.model_validate(row) for row in rows]
