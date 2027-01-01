"""Tells one person about work that concerns them."""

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
    "task_assigned",
    "task_commented",
    "task_review",
    "task_reviewed",
    "task_overdue",
    "task_escalated",
    "workflow_waiting",
    "workflow_failed",
    "workflow_message",
    "billing",
    "support",
    "harmful_file",
    "daily_reports",
    "weekly_report",
    "information_needed",
    "information_reminder",
    "information_escalated",
    "information_to_check",
    "information_back",
    "agent_message",
    "approval_needed",
    "approval_decided",
    "custom_report",
    "schedule_failed",
    "agents_attention",
]


class Notification(BaseModel):
    id: UUID
    kind: Kind
    title: str
    # Where to look. All empty for billing, support, harmful files and reports, which have
    # their own pages.
    execution_id: UUID | None
    initiative_id: UUID | None
    task_id: UUID | None
    workflow_run_id: UUID | None
    information_request_id: UUID | None
    channel_id: UUID | None
    approval_id: UUID | None
    report_id: UUID | None
    # The execution of a schedule that it came from.
    schedule_run_id: UUID | None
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
    task_id: UUID | None = None,
    workflow_run_id: UUID | None = None,
    information_request_id: UUID | None = None,
    channel_id: UUID | None = None,
    approval_id: UUID | None = None,
    report_id: UUID | None = None,
) -> None:
    """The database then applies the company's rules and the person's own choices."""
    await scope.conn.execute(
        "insert into app.notifications (tenant_id, user_id, kind, title, execution_id,"
        " initiative_id, task_id, workflow_run_id, information_request_id, channel_id,"
        " approval_id, report_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            scope.tenant_id,
            user_id,
            kind,
            title[:300],
            execution_id,
            initiative_id,
            task_id,
            workflow_run_id,
            information_request_id,
            channel_id,
            approval_id,
            report_id,
        ),
    )


async def latest(ctx: WorkspaceContext, most: int = 20) -> Notifications:
    unread = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.notifications where tenant_id = %s and user_id = %s"
        " and read_at is null and in_app",
        (ctx.tenant_id, ctx.user_id),
    )
    rows = await fetch_all(
        ctx.conn,
        "select id, kind, title, execution_id, initiative_id, task_id, workflow_run_id,"
        " information_request_id, channel_id, approval_id, report_id, schedule_run_id,"
        " read_at is not null as is_read, created_at"
        " from app.notifications where tenant_id = %s and user_id = %s and in_app"
        " order by created_at desc limit %s",
        (ctx.tenant_id, ctx.user_id, most),
    )
    return Notifications.model_validate({"unread": unread and unread["n"], "items": rows})


async def mark_read(ctx: WorkspaceContext) -> Notifications:
    await ctx.conn.execute(
        "update app.notifications set read_at = now() where tenant_id = %s and user_id = %s"
        " and read_at is null",
        (ctx.tenant_id, ctx.user_id),
    )
    return await latest(ctx)
