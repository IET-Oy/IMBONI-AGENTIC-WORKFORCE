"""Everything around one task: its links, files, results, conversation and history."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.notifications.service import notify
from imboni.modules.tasks import service
from imboni.modules.tasks.service import Task, TaskLink

DocumentKind = Literal["attachment", "deliverable"]


class AddDocument(BaseModel):
    document_id: UUID
    kind: DocumentKind


class AddComment(BaseModel):
    body: Annotated[str, text(5000, 1)]
    reply_to_id: UUID | None = None


class TaskDocument(BaseModel):
    document_id: UUID
    name: str
    kind: DocumentKind
    added_by_name: str
    created_at: datetime


class Comment(BaseModel):
    id: UUID
    reply_to_id: UUID | None
    author_name: str
    is_ai: bool
    is_mine: bool
    body: str
    created_at: datetime


class HistoryEntry(BaseModel):
    actor_label: str
    action: str
    details: dict[str, Any]
    created_at: datetime


class TaskDetail(Task):
    waits_for: list[TaskLink]
    needed_by: list[TaskLink]
    subtask_list: list[TaskLink]
    # None if this person may not see documents.
    documents: list[TaskDocument] | None
    comments: list[Comment]
    history: list[HistoryEntry]
    # The open request for approval, if it is in review.
    approval_id: UUID | None
    can_comment: bool


async def get(ctx: WorkspaceContext, task_id: UUID) -> TaskDetail:
    task = await service.get(ctx, task_id)
    documents = await fetch_all(
        ctx.conn,
        "select l.document_id, d.name, l.kind, l.created_at,"
        " coalesce(nullif(u.full_name, ''), u.email, 'Former member') as added_by_name"
        " from app.task_documents l join app.documents d on d.id = l.document_id"
        " left join app.users u on u.id = l.added_by"
        " where l.tenant_id = %s and l.task_id = %s order by l.created_at",
        (ctx.tenant_id, task_id),
    )
    comments = await fetch_all(
        ctx.conn,
        "select id, reply_to_id, author_label as author_name, author_agent_id is not null as is_ai,"
        " author_agent_id is null and author_user_id = %s as is_mine, body, created_at"
        " from (select * from app.task_comments where tenant_id = %s and task_id = %s"
        "   order by created_at desc limit 300) x order by created_at",
        (ctx.user_id, ctx.tenant_id, task_id),
    )
    history = await fetch_all(
        ctx.conn,
        "select actor_label, action, details, created_at from app.audit_log"
        " where tenant_id = %s and (target_type = 'task' and target_id = %s"
        "   or target_type = 'approval' and target_id in (select a.id::text from app.approvals a"
        "     where a.tenant_id = %s and a.task_id = %s))"
        " order by created_at desc, id desc limit 100",
        (ctx.tenant_id, str(task_id), ctx.tenant_id, task_id),
    )
    review = await fetch_one(
        ctx.conn,
        "select id from app.approvals where tenant_id = %s and task_id = %s and status = 'pending'",
        (ctx.tenant_id, task_id),
    )
    return TaskDetail.model_validate(
        {
            **task.model_dump(),
            "waits_for": await service.waits_for(ctx, task_id),
            "needed_by": await service.linked(
                ctx,
                "t.id in (select task_id from app.task_dependencies"
                " where tenant_id = %(tenant)s and depends_on_id = %(task)s)",
                task_id,
            ),
            "subtask_list": await service.linked(ctx, "t.parent_task_id = %(task)s", task_id),
            "documents": documents if ctx.can(Permission.DOCUMENTS_READ) else None,
            "comments": comments,
            "history": history,
            "approval_id": review and review["id"],
            "can_comment": ctx.can(Permission.TASKS_CREATE),
        }
    )


async def add_document(ctx: WorkspaceContext, task_id: UUID, body: AddDocument) -> TaskDetail:
    """An attachment may be searched by the AI employee that does the task, and only for it."""
    ctx.require(Permission.DOCUMENTS_READ)
    task = await service.get(ctx, task_id)
    if not task.can_set_status:
        raise not_allowed()
    if task.initiative_id:
        raise AppError(
            409, "initiative_task", "The Chief of Staff shares files for this. Write to it."
        )
    document = await fetch_one(
        ctx.conn,
        "select name from app.documents where id = %s and tenant_id = %s",
        (body.document_id, ctx.tenant_id),
    )
    if document is None:
        raise AppError(422, "invalid_reference", "Choose a document of this company.")
    await ctx.conn.execute(
        "insert into app.task_documents (tenant_id, task_id, document_id, kind, added_by)"
        " values (%s, %s, %s, %s, %s) on conflict do nothing",
        (ctx.tenant_id, task_id, body.document_id, body.kind, ctx.user_id),
    )
    await _record(ctx, task, f"task.{body.kind}_added", document["name"])
    return await get(ctx, task_id)


async def remove_document(ctx: WorkspaceContext, task_id: UUID, document_id: UUID) -> TaskDetail:
    task = await service.get(ctx, task_id)
    if not task.can_set_status:
        raise not_allowed()
    removed = await fetch_one(
        ctx.conn,
        "delete from app.task_documents l using app.documents d where d.id = l.document_id"
        " and l.tenant_id = %s and l.task_id = %s and l.document_id = %s returning d.name",
        (ctx.tenant_id, task_id, document_id),
    )
    if removed is None:
        raise AppError(404, "document_not_found", "This document isn't on the task.")
    await _record(ctx, task, "task.document_removed", removed["name"])
    return await get(ctx, task_id)


async def _record(ctx: WorkspaceContext, task: Task, action: str, document: str) -> None:
    await audit.record(
        ctx,
        action,
        target_type="task",
        target_id=task.id,
        target_label=task.title,
        details={"document": document},
    )


async def comment(ctx: WorkspaceContext, task_id: UUID, body: AddComment) -> UUID:
    """Also for AI employees: ctx.agent says who writes, for the person in the context."""
    task = await service.get(ctx, task_id)
    if body.reply_to_id:
        found = await fetch_one(
            ctx.conn,
            "select 1 from app.task_comments where id = %s and tenant_id = %s and task_id = %s",
            (body.reply_to_id, ctx.tenant_id, task_id),
        )
        if found is None:
            raise AppError(422, "invalid_reference", "That comment is not on this task.")
    saved = await fetch_one(
        ctx.conn,
        "insert into app.task_comments (tenant_id, task_id, reply_to_id, author_user_id,"
        " author_agent_id, author_label, body) select %(tenant)s, %(task)s, %(reply)s, id,"
        " %(agent)s, coalesce(%(name)s::text || ' (AI)', nullif(full_name, ''), email), %(body)s"
        " from app.users where id = %(user)s returning id",
        {
            "tenant": ctx.tenant_id,
            "task": task_id,
            "reply": body.reply_to_id,
            "agent": ctx.agent and ctx.agent.id,
            "name": ctx.agent and ctx.agent.name,
            "body": body.body,
            "user": ctx.user_id,
        },
    )
    await audit.record(
        ctx, "task.commented", target_type="task", target_id=task_id, target_label=task.title
    )
    assert saved is not None  # noqa: S101 - the person exists
    comment_id = UUID(str(saved["id"]))
    if ctx.agent:
        return comment_id  # the person hears that the work has ended
    people = await fetch_all(
        ctx.conn,
        "select m.user_id from app.memberships m where m.tenant_id = %(tenant)s"
        " and m.status = 'active' and m.user_id <> %(me)s and (m.id = %(assignee)s"
        " or m.user_id = (select created_by from app.tasks where id = %(task)s)"
        " or m.user_id in (select author_user_id from app.task_comments"
        "   where tenant_id = %(tenant)s and task_id = %(task)s and author_agent_id is null))",
        {
            "tenant": ctx.tenant_id,
            "me": ctx.user_id,
            "assignee": task.assignee_member_id,
            "task": task_id,
        },
    )
    for person in people:
        await notify(
            ctx, person["user_id"], "task_commented", f"New comment: {task.title}", task_id=task_id
        )
    return comment_id


async def recent_comments(ctx: WorkspaceContext, task_id: UUID) -> list[str]:
    """For the AI employee that does the task."""
    rows = await fetch_all(
        ctx.conn,
        "select author_label, left(body, 1500) as body from app.task_comments"
        " where tenant_id = %s and task_id = %s order by created_at desc limit 15",
        (ctx.tenant_id, task_id),
    )
    return [f"- {r['author_label']}: {r['body']}" for r in reversed(rows)]


async def attachments(ctx: WorkspaceContext, task_id: UUID) -> dict[UUID, str]:
    rows = await fetch_all(
        ctx.conn,
        "select d.id, d.name from app.task_documents l join app.documents d"
        " on d.id = l.document_id where l.tenant_id = %s and l.task_id = %s"
        " and l.kind = 'attachment' order by l.created_at",
        (ctx.tenant_id, task_id),
    )
    return {row["id"]: row["name"] for row in rows}
