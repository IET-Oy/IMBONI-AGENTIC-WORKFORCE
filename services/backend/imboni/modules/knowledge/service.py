import contextlib
import hashlib
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from imboni.adapters.storage import Storage
from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import departments

MAX_BYTES = 20 * 1024 * 1024


TextStatus = Literal["pending", "ready", "unsupported", "failed"]


class SetSharing(BaseModel):
    ai_shared: bool


class Document(BaseModel):
    id: UUID
    name: str
    size_bytes: int
    department_id: UUID | None
    department_name: str | None
    uploaded_by_name: str
    created_at: datetime
    # Every AI employee may search it. Otherwise only those it is linked to.
    ai_shared: bool
    # Whether its text could be read, so that it can be searched.
    text_status: TextStatus
    can_delete: bool
    can_share: bool


_SELECT = """
    select f.id, f.name, f.size_bytes, f.department_id, d.name as department_name, f.created_at,
      f.ai_shared, f.text_status,
      coalesce(%(manage)s and (not %(scoped)s or f.department_id = %(my_department)s), false)
        as can_share,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as uploaded_by_name,
      coalesce((%(manage)s and (not %(scoped)s or f.department_id = %(my_department)s))
        or (%(upload)s and f.uploaded_by = %(user)s), false) as can_delete
    from app.documents f
      left join app.departments d on d.id = f.department_id
      left join app.users u on u.id = f.uploaded_by
    where f.tenant_id = %(tenant)s
"""


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "manage": ctx.can(Permission.DOCUMENTS_MANAGE),
        "upload": ctx.can(Permission.DOCUMENTS_UPLOAD),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


def storage_key(tenant_id: UUID, document_id: UUID) -> str:
    return f"{tenant_id}/{document_id}"


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, query: str | None, department_id: UUID | None
) -> Page[Document]:
    return await paginate(
        ctx.conn,
        Document,
        _SELECT
        + """
          and (%(query)s::text is null or strpos(lower(f.name), lower(%(query)s)) > 0)
          and (%(department)s::uuid is null or f.department_id = %(department)s)
        """,
        {**_params(ctx), "query": query, "department": department_id},
        order="created_at desc, id",
        paging=paging,
    )


async def _get(ctx: WorkspaceContext, document_id: UUID) -> Document:
    row = await fetch_one(
        ctx.conn, _SELECT + " and f.id = %(id)s", {**_params(ctx), "id": document_id}
    )
    if row is None:
        raise AppError(404, "document_not_found", "Document not found.")
    return Document.model_validate(row)


async def upload(
    ctx: WorkspaceContext,
    storage: Storage,
    *,
    name: str,
    content: bytes,
    department_id: UUID | None,
) -> Document:
    if not content:
        raise AppError(422, "empty_file", "This file is empty.")
    await departments.require_open(ctx, department_id)
    await entitlements.require_storage(ctx, len(content))
    document_id = uuid4()
    # Upload before locking, so a slow transfer never blocks the rest of the company.
    await storage.put(storage_key(ctx.tenant_id, document_id), content)
    try:
        ctx = await lock_workspace(ctx, Permission.DOCUMENTS_UPLOAD)
        await entitlements.require_storage(ctx, len(content))
        await ctx.conn.execute(
            "insert into app.documents"
            " (id, tenant_id, department_id, name, size_bytes, sha256, uploaded_by)"
            " values (%s, %s, %s, %s, %s, %s, %s)",
            (
                document_id,
                ctx.tenant_id,
                department_id,
                name,
                len(content),
                hashlib.sha256(content).digest(),
                ctx.user_id,
            ),
        )
        await audit.record(
            ctx,
            "document.uploaded",
            target_type="document",
            target_id=document_id,
            target_label=name,
        )
        return await _get(ctx, document_id)
    except Exception:
        with contextlib.suppress(AppError):
            await storage.delete(storage_key(ctx.tenant_id, document_id))
        raise


async def download(ctx: WorkspaceContext, storage: Storage, document_id: UUID) -> tuple[str, bytes]:
    document = await _get(ctx, document_id)
    return document.name, await storage.get(storage_key(ctx.tenant_id, document_id))


async def delete(ctx: WorkspaceContext, storage: Storage, document_id: UUID) -> None:
    document = await _get(ctx, document_id)
    if not document.can_delete:
        raise not_allowed()
    await audit.record(
        ctx,
        "document.deleted",
        target_type="document",
        target_id=document_id,
        target_label=document.name,
    )
    await ctx.conn.execute(
        "delete from app.documents where id = %s and tenant_id = %s", (document_id, ctx.tenant_id)
    )
    # Last, so a storage failure rolls the record back and the person can try again.
    await storage.delete(storage_key(ctx.tenant_id, document_id))


async def set_sharing(ctx: WorkspaceContext, document_id: UUID, body: SetSharing) -> Document:
    document = await _get(ctx, document_id)
    if not document.can_share:
        raise not_allowed()
    if document.ai_shared != body.ai_shared:
        await ctx.conn.execute(
            "update app.documents set ai_shared = %s where id = %s and tenant_id = %s",
            (body.ai_shared, document_id, ctx.tenant_id),
        )
        await audit.record(
            ctx,
            "document.sharing_changed",
            target_type="document",
            target_id=document_id,
            target_label=document.name,
            details={"all_ai_employees": body.ai_shared},
        )
    return await _get(ctx, document_id)


class Passage(BaseModel):
    ref: str
    document_id: UUID
    document: str
    # Why this AI employee may read it.
    access: Literal["agent", "initiative", "department", "company"]
    text: str


async def find_passages(
    ctx: WorkspaceContext, agent_id: UUID, query: str, limit: int, shared: list[UUID] | None = None
) -> list[Passage]:
    """Only documents linked to this AI employee, linked to its department or shared with all,
    and those a person attached for exactly this work.
    The rule is part of the query, so nothing else is ever read."""
    ctx.require(Permission.DOCUMENTS_READ)
    rows = await fetch_all(
        ctx.conn,
        """
        with words as (
          select string_agg(quote_literal(lexeme), ' | ')::tsquery as q
          from unnest(to_tsvector('simple', %(query)s)) where length(lexeme) > 2),
        readable as (
          select f.id, f.name, case
              when exists (select from app.agent_documents l where l.tenant_id = f.tenant_id
                and l.document_id = f.id and l.agent_id = a.id) then 'agent'
              when f.id = any(%(shared)s) then 'initiative'
              when exists (select from app.department_documents l where l.tenant_id = f.tenant_id
                and l.document_id = f.id and l.department_id = a.department_id) then 'department'
              when f.ai_shared then 'company' end as access
          from app.documents f join app.agents a on a.id = %(agent)s and a.tenant_id = f.tenant_id
          where f.tenant_id = %(tenant)s and f.text_status = 'ready')
        select left(r.id::text, 8) || '-' || c.position as ref, r.id as document_id,
          r.name as document, r.access, c.content as text
        from readable r join app.document_chunks c on c.document_id = r.id, words w
        where r.access is not null and c.tenant_id = %(tenant)s and c.words @@ w.q
        order by ts_rank_cd(c.words, w.q, 1) desc, r.name, c.position limit %(limit)s
        """,
        {
            "tenant": ctx.tenant_id,
            "agent": agent_id,
            "query": query,
            "limit": limit,
            "shared": shared or [],
        },
    )
    return [Passage.model_validate(row) for row in rows]


async def save_text(
    scope: Scope, document_id: UUID, status: TextStatus, passages: list[str]
) -> None:
    """Called by the engine after it has read a file."""
    updated = await scope.conn.execute(
        "update app.documents set text_status = %s, text_lease_until = null"
        " where id = %s and tenant_id = %s and text_status = 'pending'",
        (status, document_id, scope.tenant_id),
    )
    if updated.rowcount:
        for position, content in enumerate(passages, 1):
            await scope.conn.execute(
                "insert into app.document_chunks (tenant_id, document_id, position, content)"
                " values (%s, %s, %s, %s)",
                (scope.tenant_id, document_id, position, content),
            )
