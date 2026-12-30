"""A company's files: versions, who may see them and which AI employees may read them.

Who may see a file is decided by row level security (app.documents), so every query in every
module follows it. Which AI employees may read it is decided in finding.py."""

import contextlib
import hashlib
from datetime import date, datetime
from pathlib import PurePath
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from imboni.adapters.scanner import Scanner
from imboni.adapters.storage import Storage
from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.knowledge import settings
from imboni.modules.knowledge.classify import Category
from imboni.modules.knowledge.viruses import harmful
from imboni.modules.workforce import agents, departments
from imboni.modules.workforce.links import Link

MAX_BYTES = 20 * 1024 * 1024
VirusCheck = Literal["unchecked", "clean", "harmful"]
TextStatus = Literal["pending", "ready", "unsupported", "failed"]
Visibility = Literal["company", "department", "restricted"]
Origin = Literal["library", "task", "conversation"]


class Document(BaseModel):
    id: UUID
    name: str
    description: str
    size_bytes: int
    version: int
    # Only files in the library are knowledge.
    origin: Origin
    department_id: UUID | None
    department_name: str | None
    uploaded_by_name: str
    created_at: datetime
    # restricted: the person who uploaded it and people who manage all documents.
    visibility: Visibility
    confidential: bool
    category: Category
    # suggested: by simple word rules. Nobody has checked it.
    category_source: Literal["suggested", "person"]
    # Deleted on this day, in the company's own time zone.
    delete_on: date | None
    # Every AI employee may search it. Otherwise only those it is given to.
    ai_shared: bool
    # Whether its text could be read, so that it can be searched.
    text_status: TextStatus
    # ocr: at least partly read from pictures, so there can be mistakes.
    text_method: Literal["text", "ocr"] | None
    text_error: str | None
    # Of the current version. unchecked: no virus scanner has seen it.
    virus_check: VirusCheck
    # Whether it can be found by meaning as well. None: the company doesn't use that.
    meaning_status: Literal["pending", "ready", "failed"] | None
    meaning_error: str | None
    can_edit: bool
    can_delete: bool
    can_share: bool


class Version(BaseModel):
    number: int
    name: str
    size_bytes: int
    note: str
    uploaded_by_name: str
    created_at: datetime
    virus_check: VirusCheck
    virus_checked_at: datetime | None
    virus_name: str | None


class DocumentDetail(Document):
    versions: list[Version]
    # The AI employees and departments that it is given to.
    agents: list[Link]
    departments: list[Link]
    passage_count: int


class UpdateDocument(BaseModel):
    name: Annotated[str, text(200, 1)]
    description: Annotated[str, text(500)] = ""
    department_id: UUID | None = None
    visibility: Visibility = "company"
    category: Category
    confidential: bool = False
    delete_on: date | None = None


class SetAccess(BaseModel):
    """Which AI employees may read it."""

    ai_shared: bool
    department_ids: list[UUID] = []
    agent_ids: list[UUID] = []


class TextPart(BaseModel):
    position: int
    place: str
    content: str


_MAY_MANAGE = (
    "coalesce(%(manage)s and (not %(scoped)s or f.department_id = %(my_department)s), false)"
)
_SELECT = f"""
    select f.*, v.virus_check, d.name as department_name,
      {_MAY_MANAGE} and f.origin = 'library' as can_share,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as uploaded_by_name,
      {_MAY_MANAGE} or coalesce(%(upload)s and f.uploaded_by = %(user)s, false) as can_delete,
      {_MAY_MANAGE} or coalesce(%(upload)s and f.uploaded_by = %(user)s, false) as can_edit,
      case when s.meaning_provider is null or f.text_status <> 'ready' then null
        when f.meaning_error is not null then 'failed'
        when f.meaning_model is null then 'pending' else 'ready' end as meaning_status
    from app.documents f
      join app.document_versions v on v.document_id = f.id and v.number = f.version
      join app.knowledge_settings s on s.tenant_id = f.tenant_id
      left join app.departments d on d.id = f.department_id
      left join app.users u on u.id = f.uploaded_by
    where f.tenant_id = %(tenant)s
"""  # noqa: S608 - constants


def _params(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "manage": ctx.can(Permission.DOCUMENTS_MANAGE),
        "upload": ctx.can(Permission.DOCUMENTS_UPLOAD),
        "scoped": ctx.department_scoped,
        "my_department": ctx.department_id,
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    department_id: UUID | None,
    category: Category | None = None,
    origin: Origin = "library",
) -> Page[Document]:
    return await paginate(
        ctx.conn,
        Document,
        _SELECT
        + """
          and f.origin = %(origin)s
          and (%(query)s::text is null
            or strpos(lower(f.name || ' ' || f.description), lower(%(query)s)) > 0)
          and (%(department)s::uuid is null or f.department_id = %(department)s)
          and (%(category)s::text is null or f.category = %(category)s)
        """,
        {
            **_params(ctx),
            "query": query,
            "department": department_id,
            "category": category,
            "origin": origin,
        },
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


async def get(ctx: WorkspaceContext, document_id: UUID) -> DocumentDetail:
    document = await _get(ctx, document_id)
    of = (ctx.tenant_id, document_id)
    versions = await fetch_all(
        ctx.conn,
        "select v.*, coalesce(nullif(u.full_name, ''), u.email, 'Former member')"
        " as uploaded_by_name from app.document_versions v"
        " left join app.users u on u.id = v.uploaded_by"
        " where v.tenant_id = %s and v.document_id = %s order by v.number desc",
        of,
    )
    to_agents = await fetch_all(
        ctx.conn,
        "select a.id, a.display_name as name from app.agent_documents l"
        " join app.agents a on a.id = l.agent_id where l.tenant_id = %s and l.document_id = %s"
        " and a.status <> 'archived' order by lower(a.display_name)",
        of,
    )
    to_departments = await fetch_all(
        ctx.conn,
        "select d.id, d.name from app.department_documents l"
        " join app.departments d on d.id = l.department_id"
        " where l.tenant_id = %s and l.document_id = %s and d.status <> 'archived'"
        " order by lower(d.name)",
        of,
    )
    passages = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.document_chunks where tenant_id = %s and document_id = %s",
        of,
    )
    return DocumentDetail.model_validate(
        {
            **document.model_dump(),
            "versions": versions,
            "agents": to_agents,
            "departments": to_departments,
            "passage_count": passages and passages["n"],
        }
    )


async def _editable(ctx: WorkspaceContext, document_id: UUID) -> Document:
    document = await _get(ctx, document_id)
    if not document.can_edit:
        raise not_allowed()
    return document


async def _record(
    ctx: WorkspaceContext,
    action: str,
    document: Document,
    details: dict[str, Any] | None = None,
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="document",
        target_id=document.id,
        target_label=document.name,
        details=details,
    )


# Uploading and versions ----------------------------------------------------------------


def _new_key(tenant_id: UUID, document_id: UUID) -> str:
    # Never used twice, so an old version can't be overwritten.
    return f"{tenant_id}/{document_id}-{uuid4().hex}"


async def _insert_version(
    ctx: WorkspaceContext,
    document_id: UUID,
    number: int,
    name: str,
    content: bytes,
    key: str,
    note: str,
    checked: bool,
) -> None:
    await ctx.conn.execute(
        "insert into app.document_versions (tenant_id, document_id, number, name, size_bytes,"
        " sha256, storage_key, note, uploaded_by, virus_check, virus_checked_at) values"
        " (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, case when %s then now() end)",
        (
            ctx.tenant_id,
            document_id,
            number,
            name,
            len(content),
            hashlib.sha256(content).digest(),
            key,
            note,
            ctx.user_id,
            "clean" if checked else "unchecked",
            checked,
        ),
    )


async def upload(
    ctx: WorkspaceContext,
    storage: Storage,
    *,
    name: str,
    content: bytes,
    department_id: UUID | None,
    origin: Origin = "library",
    checked: bool = False,
) -> Document:
    if not content:
        raise AppError(422, "empty_file", "This file is empty.")
    await departments.require_open(ctx, department_id)
    await entitlements.require_storage(ctx, len(content))
    document_id = uuid4()
    key = _new_key(ctx.tenant_id, document_id)
    # Upload before locking, so a slow transfer never blocks the rest of the company.
    await storage.put(key, content)
    try:
        ctx = await lock_workspace(ctx, Permission.DOCUMENTS_UPLOAD)
        await entitlements.require_storage(ctx, len(content))
        await entitlements.require_file_reading(ctx)
        rules = await settings.load(ctx)
        days = {"task": rules.task_file_days, "conversation": rules.conversation_file_days}
        await ctx.conn.execute(
            "insert into app.documents (id, tenant_id, department_id, name, size_bytes, sha256,"
            " uploaded_by, origin, delete_on) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                document_id,
                ctx.tenant_id,
                department_id,
                name,
                len(content),
                hashlib.sha256(content).digest(),
                ctx.user_id,
                origin,
                await settings.day_after(ctx, days.get(origin)),
            ),
        )
        await _insert_version(ctx, document_id, 1, name, content, key, "", checked)
        document = await _get(ctx, document_id)
        await _record(ctx, "document.uploaded", document)
        return document
    except Exception:
        with contextlib.suppress(AppError):
            await storage.delete(key)
        raise


async def add_version(
    ctx: WorkspaceContext,
    storage: Storage,
    document_id: UUID,
    *,
    name: str,
    content: bytes,
    note: str,
    checked: bool = False,
) -> DocumentDetail:
    if not content:
        raise AppError(422, "empty_file", "This file is empty.")
    await _editable(ctx, document_id)
    await entitlements.require_storage(ctx, len(content))
    key = _new_key(ctx.tenant_id, document_id)
    await storage.put(key, content)
    try:
        ctx = await lock_workspace(ctx, Permission.DOCUMENTS_READ)
        document = await _editable(ctx, document_id)
        await entitlements.require_storage(ctx, len(content))
        latest = await fetch_one(
            ctx.conn,
            "select max(number) as number,"
            " bool_or(number = %s and sha256 = %s) as unchanged from app.document_versions"
            " where tenant_id = %s and document_id = %s",
            (document.version, hashlib.sha256(content).digest(), ctx.tenant_id, document_id),
        )
        assert latest is not None  # noqa: S101 - an aggregate always returns a row
        if latest["unchanged"]:
            raise AppError(409, "same_file", "This is the same file as the current version.")
        number = latest["number"] + 1
        await _insert_version(ctx, document_id, number, name, content, key, note, checked)
        await _make_current(ctx, document_id, number)
        await _record(ctx, "document.version_added", document, {"version": number})
        return await get(ctx, document_id)
    except Exception:
        with contextlib.suppress(AppError):
            await storage.delete(key)
        raise


async def restore_version(ctx: WorkspaceContext, document_id: UUID, number: int) -> DocumentDetail:
    """Makes an older version the current one. No version is lost."""
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_READ)
    document = await _editable(ctx, document_id)
    if (await _version(ctx, document_id, number))["virus_check"] == "harmful":
        raise harmful()
    if number != document.version:
        await _make_current(ctx, document_id, number)
        await _record(ctx, "document.version_restored", document, {"version": number})
    return await get(ctx, document_id)


async def _make_current(ctx: WorkspaceContext, document_id: UUID, number: int) -> None:
    """From now on nobody finds the text of the version before it."""
    await ctx.conn.execute(
        "update app.documents d set version = v.number, size_bytes = v.size_bytes,"
        " sha256 = v.sha256 from app.document_versions v where v.document_id = d.id"
        " and v.number = %s and d.id = %s and d.tenant_id = %s",
        (number, document_id, ctx.tenant_id),
    )
    await _read_afresh(ctx, document_id)


async def _read_afresh(ctx: WorkspaceContext, document_id: UUID) -> None:
    await entitlements.require_file_reading(ctx)
    await ctx.conn.execute(
        "delete from app.document_chunks where tenant_id = %s and document_id = %s",
        (ctx.tenant_id, document_id),
    )
    await ctx.conn.execute(
        "update app.documents set text_status = 'pending', text_attempts = 0,"
        " text_lease_until = null, text_error = null, text_method = null, meaning_model = null,"
        " meaning_error = null, meaning_attempts = 0, meaning_lease_until = null"
        " where id = %s and tenant_id = %s",
        (document_id, ctx.tenant_id),
    )


async def read_again(ctx: WorkspaceContext, document_id: UUID) -> DocumentDetail:
    """After a failure, or after choosing other languages for scans."""
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_READ)
    document = await _editable(ctx, document_id)
    if document.text_status == "pending":
        raise AppError(409, "already_reading", "This file is waiting to be read already.")
    if document.virus_check == "harmful":
        raise harmful()
    await _read_afresh(ctx, document_id)
    return await get(ctx, document_id)


async def _version(ctx: WorkspaceContext, document_id: UUID, number: int) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        "select name, storage_key, virus_check from app.document_versions"
        " where tenant_id = %s and document_id = %s and number = %s",
        (ctx.tenant_id, document_id, number),
    )
    if row is None:
        raise AppError(404, "version_not_found", "This version was not found.")
    return dict(row)


async def download(
    ctx: WorkspaceContext,
    storage: Storage,
    scanner: Scanner | None,
    document_id: UUID,
    number: int | None = None,
) -> tuple[str, bytes]:
    document = await _get(ctx, document_id)
    version = await _version(ctx, document_id, number or document.version)
    if version["virus_check"] == "harmful":
        raise harmful()
    name = version["name"]
    if number is None:
        # A document can be renamed to something without an ending.
        ending = PurePath(name).suffix
        renamed = document.name.lower().endswith(ending.lower())
        name = document.name if renamed else document.name + ending
    content = await storage.get(version["storage_key"])
    # Stored before there was a scanner, and the engine hasn't come to it yet.
    if (
        scanner
        and version["virus_check"] == "unchecked"
        and await scanner.find_virus(content) is not None
    ):
        raise harmful()
    return name, content


async def read_text(ctx: WorkspaceContext, document_id: UUID, after: int) -> list[TextPart]:
    """What AI employees see of a file, so that people can check it."""
    await _get(ctx, document_id)
    rows = await fetch_all(
        ctx.conn,
        "select position, place, content from app.document_chunks where tenant_id = %s"
        " and document_id = %s and position > %s order by position limit 20",
        (ctx.tenant_id, document_id, after),
    )
    return [TextPart.model_validate(row) for row in rows]


# Changing and deleting -------------------------------------------------------------------


def _would_lose_sight(ctx: WorkspaceContext, mine: bool, body: UpdateDocument) -> bool:
    manages_all = ctx.can(Permission.DOCUMENTS_MANAGE) and not ctx.department_scoped
    if body.visibility == "company" or mine or manages_all:
        return False
    return body.visibility == "restricted" or body.department_id != ctx.department_id


async def update(ctx: WorkspaceContext, document_id: UUID, body: UpdateDocument) -> DocumentDetail:
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_READ)
    before = await _editable(ctx, document_id)
    if body.department_id != before.department_id:
        await departments.require_open(ctx, body.department_id)
    if body.visibility == "department" and not body.department_id:
        raise AppError(422, "department_needed", "Choose the department that may see it.")
    if before.ai_shared and (body.confidential or body.visibility != "company"):
        raise AppError(
            409,
            "shared_with_all",
            "Every AI employee may read this file. Change that before you limit who sees it.",
        )
    if body.delete_on and body.delete_on != before.delete_on:
        tomorrow = await settings.day_after(ctx, 1)
        if tomorrow and body.delete_on < tomorrow:
            raise AppError(422, "invalid_date", "Choose a day after today.")
    mine = await fetch_one(
        ctx.conn,
        "select uploaded_by = %s as mine from app.documents where id = %s and tenant_id = %s",
        (ctx.user_id, document_id, ctx.tenant_id),
    )
    if _would_lose_sight(ctx, bool(mine and mine["mine"]), body):
        raise AppError(422, "would_lose_access", "You wouldn't see this file any more yourself.")
    await ctx.conn.execute(
        "update app.documents set name = %(name)s, description = %(description)s,"
        " department_id = %(department_id)s, visibility = %(visibility)s,"
        " category_source = 'person', category = %(category)s,"
        " confidential = %(confidential)s, delete_on = %(delete_on)s"
        " where id = %(id)s and tenant_id = %(tenant)s",
        # Saving the form means that a person has looked at the suggestion.
        {**body.model_dump(), "id": document_id, "tenant": ctx.tenant_id},
    )
    after = await get(ctx, document_id)
    changes = audit.changes(
        before,
        after,
        ("name", "description", "department_name", "visibility", "category", "confidential")
        + ("delete_on",),
    )
    if changes:
        await _record(ctx, "document.updated", after, changes)
    return after


async def delete(ctx: WorkspaceContext, document_id: UUID) -> None:
    """Also deletes its versions, its text and the notes AI employees made from it. The engine
    removes the files themselves within a minute, from a list saved in this transaction."""
    document = await _get(ctx, document_id)
    if not document.can_delete:
        raise not_allowed()
    await _record(ctx, "document.deleted", document)
    await ctx.conn.execute(
        "delete from app.documents where id = %s and tenant_id = %s", (document_id, ctx.tenant_id)
    )


async def add_to_library(ctx: WorkspaceContext, document_id: UUID) -> DocumentDetail:
    """A person decides that a file of a task or conversation is worth keeping as knowledge."""
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_UPLOAD)
    document = await _editable(ctx, document_id)
    if document.origin != "library":
        await ctx.conn.execute(
            "update app.documents set origin = 'library', delete_on = null"
            " where id = %s and tenant_id = %s",
            (document_id, ctx.tenant_id),
        )
        await _record(ctx, "document.added_to_library", document, {"from": document.origin})
    return await get(ctx, document_id)


# Which AI employees may read it ----------------------------------------------------------


async def set_access(ctx: WorkspaceContext, document_id: UUID, body: SetAccess) -> DocumentDetail:
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_MANAGE)
    before = await get(ctx, document_id)
    if before.origin != "library":
        raise AppError(409, "not_in_library", "Add this file to the library first.")
    if not before.can_share:
        raise not_allowed()
    if body.ai_shared and (before.confidential or before.visibility != "company"):
        raise AppError(
            409,
            "limited_file",
            "This file is confidential or limited to some people, so it can't be given to every"
            " AI employee. Choose them one by one.",
        )
    old_agents, new_agents = {a.id for a in before.agents}, set(body.agent_ids)
    for agent_id in old_agents ^ new_agents:
        # Through the profile, so that its history and its version stay right.
        agent = await agents.get(ctx, agent_id)
        ctx.require_in(Permission.AGENTS_MANAGE, agent.department_id)
        if agent.status == "archived":
            raise AppError(422, "invalid_reference", "This AI employee is archived.")
        profile = agent.profile()
        linked = [d for d in profile.document_ids if d != document_id]
        if agent_id in new_agents:
            linked.append(document_id)
        await agents.save(ctx, agent, profile.model_copy(update={"document_ids": linked}))
    old_departments, new_departments = {d.id for d in before.departments}, set(body.department_ids)
    if old_departments ^ new_departments:
        ctx.require(Permission.DEPARTMENTS_MANAGE)
    for department_id in new_departments - old_departments:
        await departments.require_open(ctx, department_id)
        await ctx.conn.execute(
            "insert into app.department_documents (tenant_id, department_id, document_id)"
            " values (%s, %s, %s)",
            (ctx.tenant_id, department_id, document_id),
        )
    if removed := old_departments - new_departments:
        await ctx.conn.execute(
            "delete from app.department_documents where tenant_id = %s and document_id = %s"
            " and department_id = any(%s)",
            (ctx.tenant_id, document_id, list(removed)),
        )
    # Someone with one of these departments open in a form is told that it has changed.
    await ctx.conn.execute(
        "update app.departments set name = name where tenant_id = %s and id = any(%s)",
        (ctx.tenant_id, list(old_departments ^ new_departments)),
    )
    await ctx.conn.execute(
        "update app.documents set ai_shared = %s where id = %s and tenant_id = %s",
        (body.ai_shared, document_id, ctx.tenant_id),
    )
    after = await get(ctx, document_id)
    changes = audit.changes(before, after, ("ai_shared", "agents", "departments"))
    if changes:
        await _record(ctx, "document.access_changed", after, changes)
    return after
