"""Tells one person about the AI work they asked for."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_all, fetch_one

Kind = Literal[
    "run_succeeded",
    "run_failed",
    "run_waiting",
    "run_needs_person",
    "plan_ready",
    "chief_replied",
    "chief_question",
    "issue_raised",
    "report_ready",
]


class Notification(BaseModel):
    id: UUID
    kind: Kind
    title: str
    # One of the two says where to look.
    execution_id: UUID | None
    initiative_id: UUID | None
    is_read: bool
    created_at: datetime


class Notifications(BaseModel):
    unread: int
    items: list[Notification]


async def notify(
    scope: Scope,
    user_id: UUID,
    kind: Kind,
    title: str,
    execution_id: UUID | None = None,
    *,
    initiative_id: UUID | None = None,
) -> None:
    await scope.conn.execute(
        "insert into app.notifications (tenant_id, user_id, kind, title, execution_id,"
        " initiative_id) values (%s, %s, %s, %s, %s, %s)",
        (scope.tenant_id, user_id, kind, title[:300], execution_id, initiative_id),
    )


async def latest(ctx: WorkspaceContext) -> Notifications:
    unread = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.notifications where tenant_id = %s and user_id = %s"
        " and read_at is null",
        (ctx.tenant_id, ctx.user_id),
    )
    rows = await fetch_all(
        ctx.conn,
        "select id, kind, title, execution_id, initiative_id, "
        " read_at is not null as is_read, created_at"
        " from app.notifications where tenant_id = %s and user_id = %s"
        " order by created_at desc limit 20",
        (ctx.tenant_id, ctx.user_id),
    )
    return Notifications.model_validate({"unread": unread and unread["n"], "items": rows})


async def mark_read(ctx: WorkspaceContext) -> Notifications:
    await ctx.conn.execute(
        "update app.notifications set read_at = now() where tenant_id = %s and user_id = %s"
        " and read_at is null",
        (ctx.tenant_id, ctx.user_id),
    )
    return await latest(ctx)
