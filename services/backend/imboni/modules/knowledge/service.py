import contextlib
import hashlib
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel

from imboni.adapters.storage import Storage
from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import departments

MAX_BYTES = 20 * 1024 * 1024


class Document(BaseModel):
    id: UUID
    name: str
    size_bytes: int
    department_id: UUID | None
    department_name: str | None
    uploaded_by_name: str
    created_at: datetime
    can_delete: bool


_SELECT = """
    select f.id, f.name, f.size_bytes, f.department_id, d.name as department_name, f.created_at,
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


def _key(ctx: WorkspaceContext, document_id: UUID) -> str:
    return f"{ctx.tenant_id}/{document_id}"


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
    await storage.put(_key(ctx, document_id), content)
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
            await storage.delete(_key(ctx, document_id))
        raise


async def download(ctx: WorkspaceContext, storage: Storage, document_id: UUID) -> tuple[str, bytes]:
    document = await _get(ctx, document_id)
    return document.name, await storage.get(_key(ctx, document_id))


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
    await storage.delete(_key(ctx, document_id))
