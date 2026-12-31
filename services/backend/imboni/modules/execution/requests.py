"""Files that an AI employee is missing. It asks the person it works for, and its work waits."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.execution import lifecycle

RequestStatus = Literal["pending", "received", "not_available", "withdrawn"]


class DocumentRequest(BaseModel):
    id: UUID
    execution_id: UUID
    task_id: UUID
    task_title: str
    agent_id: UUID
    agent_name: str
    requested_from_name: str
    title: str
    # In the AI employee's own words.
    reason: str
    status: RequestStatus
    document_id: UUID | None
    # None as well if this person may not see the file.
    document_name: str | None
    # The file was given, and is still being checked and read.
    reading: bool
    note: str
    answered_by_name: str | None
    answered_at: datetime | None
    created_at: datetime
    can_answer: bool


class AnswerRequest(BaseModel):
    # None: the company doesn't have it.
    document_id: UUID | None = None
    note: Annotated[str, text(1000)] = ""

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.document_id is None and not self.note:
            raise ValueError("Choose a file, or say why there is none")
        return self


_SELECT = """
    select q.id, q.execution_id, q.task_id, t.title as task_title, q.agent_id,
      a.display_name as agent_name, q.title, q.reason, q.status, q.document_id,
      f.name as document_name, coalesce(f.text_status = 'pending', false) as reading, q.note,
      coalesce(nullif(r.full_name, ''), r.email, 'Former member') as requested_from_name,
      case when q.answered_by is not null
        then coalesce(nullif(b.full_name, ''), b.email, 'Former member') end as answered_by_name,
      q.answered_at, q.created_at,
      q.status = 'pending' and (q.requested_from = %(user)s or (%(manage)s
        and (not %(scoped)s or t.department_id = %(my_department)s))) is true as can_answer
    from app.document_requests q
      join app.tasks t on t.id = q.task_id
      join app.agents a on a.id = q.agent_id
      left join app.documents f on f.id = q.document_id
      left join app.users r on r.id = q.requested_from
      left join app.users b on b.id = q.answered_by
    where q.tenant_id = %(tenant)s and (q.requested_from = %(user)s or %(manage)s or %(read)s)
"""


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.EXECUTIONS_READ),
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    waiting: bool = False,
    task_id: UUID | None = None,
    execution_id: UUID | None = None,
) -> Page[DocumentRequest]:
    return await paginate(
        ctx.conn,
        DocumentRequest,
        _SELECT + " and (not %(waiting)s or q.status = 'pending')"
        " and (%(task)s::uuid is null or q.task_id = %(task)s)"
        " and (%(run)s::uuid is null or q.execution_id = %(run)s)",
        {**_params(ctx), "waiting": waiting, "task": task_id, "run": execution_id},
        order="created_at desc, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, request_id: UUID) -> DocumentRequest:
    row = await fetch_one(
        ctx.conn, _SELECT + " and q.id = %(id)s", {**_params(ctx), "id": request_id}
    )
    if row is None:
        raise AppError(404, "request_not_found", "This request was not found.")
    return DocumentRequest.model_validate(row)


async def answer(ctx: WorkspaceContext, request_id: UUID, body: AnswerRequest) -> DocumentRequest:
    """The file is then open to this AI employee, for this task only."""
    ctx = await lock_workspace(ctx)
    before = await get(ctx, request_id)
    if before.status != "pending":
        raise AppError(409, "already_answered", "This request has been answered or withdrawn.")
    if not before.can_answer:
        raise not_allowed()
    if body.document_id:
        ctx.require(Permission.DOCUMENTS_READ)
        if not await fetch_one(
            ctx.conn,
            "select 1 from app.documents where id = %s and tenant_id = %s",
            (body.document_id, ctx.tenant_id),
        ):
            raise AppError(422, "invalid_reference", "Choose a document of this company.")
    await ctx.conn.execute(
        "update app.document_requests set status = %s, document_id = %s, note = %s,"
        " answered_by = %s, answered_at = now() where id = %s and tenant_id = %s",
        (
            "received" if body.document_id else "not_available",
            body.document_id,
            body.note,
            ctx.user_id,
            request_id,
            ctx.tenant_id,
        ),
    )
    given = f"Gave the document: {before.title}" if body.document_id else "The document is missing"
    await lifecycle.event(ctx, before.execution_id, "document_answered", given, origin="person")
    await audit.record(
        ctx,
        "document_request.answered",
        target_type="document_request",
        target_id=request_id,
        target_label=before.title,
        details={"given": bool(body.document_id)},
    )
    return await get(ctx, request_id)


# For the engine -----------------------------------------------------------------------------


async def ask(
    ctx: WorkspaceContext,
    *,
    execution_id: UUID,
    task_id: UUID,
    agent_id: UUID,
    title: str,
    reason: str,
) -> UUID:
    row = await fetch_one(
        ctx.conn,
        "insert into app.document_requests (tenant_id, execution_id, task_id, agent_id,"
        " requested_from, title, reason) values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (ctx.tenant_id, execution_id, task_id, agent_id, ctx.user_id, title, reason),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    return UUID(str(row["id"]))


async def received(ctx: WorkspaceContext, task_id: UUID, agent_id: UUID) -> list[UUID]:
    """Files that people gave this AI employee for this task."""
    rows = await fetch_all(
        ctx.conn,
        "select distinct q.document_id from app.document_requests q"
        " join app.documents d on d.id = q.document_id where q.tenant_id = %s and q.task_id = %s"
        " and q.agent_id = %s and q.status = 'received'",
        (ctx.tenant_id, task_id, agent_id),
    )
    return [row["document_id"] for row in rows]


async def private_records(ctx: WorkspaceContext, execution_id: UUID) -> bool:
    """Whether this work, or a colleague's part of it, read records of one department only."""
    row = await fetch_one(
        ctx.conn,
        """
        with recursive runs as (
          select id from app.executions where id = %(run)s and tenant_id = %(tenant)s
          union all select e.id from app.executions e join runs r on e.parent_id = r.id)
        select 1 from runs r join app.tool_calls c on c.execution_id = r.id
          and c.status = 'succeeded'
          cross join lateral jsonb_array_elements(coalesce(c.output -> 'evidence', '[]')) e
          left join app.registers l on l.id::text = e ->> 'id'
        where e ->> 'type' = 'record' and l.visibility is distinct from 'company' limit 1
        """,
        {"run": execution_id, "tenant": ctx.tenant_id},
    )
    return row is not None


async def is_private(ctx: WorkspaceContext, execution_id: UUID) -> bool:
    """Whether the result may hold something that not everyone who sees the task may see."""
    if await private_records(ctx, execution_id):
        return True
    row = await fetch_one(
        ctx.conn,
        """
        with recursive runs as (
          select id from app.executions where id = %(run)s and tenant_id = %(tenant)s
          union all select e.id from app.executions e join runs r on e.parent_id = r.id)
        select 1 from runs r join app.tool_calls c on c.execution_id = r.id
          and c.status = 'succeeded'
          cross join lateral jsonb_array_elements(coalesce(c.output -> 'evidence', '[]')) e
          left join app.documents d on d.id::text = e ->> 'id'
        where e ->> 'type' = 'integration' or (e ->> 'type' = 'document'
          and (d.visibility is distinct from 'company' or d.confidential is not false)) limit 1
        """,
        {"run": execution_id, "tenant": ctx.tenant_id},
    )
    return row is not None
