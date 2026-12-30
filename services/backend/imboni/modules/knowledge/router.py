from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile

from imboni.adapters.scanner import Scanner
from imboni.adapters.storage import Storage
from imboni.core.context import WorkspaceContext, WorkspaceSession, require, session
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.intelligence.router import UsesAI
from imboni.modules.knowledge import finding, service, settings, viruses
from imboni.modules.knowledge.classify import Category
from imboni.modules.knowledge.finding import FindPassages, Found
from imboni.modules.knowledge.service import (
    MAX_BYTES,
    Document,
    DocumentDetail,
    Origin,
    SetAccess,
    TextPart,
    UpdateDocument,
)
from imboni.modules.knowledge.settings import KnowledgeSettings, SaveKnowledgeSettings

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/documents", tags=["knowledge"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_READ))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_MANAGE))]
Uploads = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_UPLOAD))]


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


Files = Annotated[Storage, Depends(_storage)]


def _scanner(request: Request) -> Scanner | None:
    scanner: Scanner | None = request.app.state.scanner
    return scanner


Scans = Annotated[Scanner | None, Depends(_scanner)]
# Checking for viruses waits on another service, so no database connection is held meanwhile.
UploadsLater = Annotated[WorkspaceSession, Depends(session(Permission.DOCUMENTS_UPLOAD))]


@router.get("", operation_id="listDocuments")
async def list_documents(
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    department_id: UUID | None = None,
    category: Category | None = None,
    origin: Origin = "library",
) -> Page[Document]:
    return await service.search(
        ctx,
        paging,
        query=q or None,
        department_id=department_id,
        category=category,
        origin=origin,
    )


async def _content(file: UploadFile) -> tuple[str, bytes]:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise AppError(413, "file_too_large", "Files can be up to 20 MB.")
    name = "".join(c for c in (file.filename or "") if c.isprintable()).strip()[-200:]
    return name or "Untitled", content


@router.post("", status_code=201, operation_id="uploadDocument")
async def upload_document(
    opened: UploadsLater,
    storage: Files,
    scanner: Scans,
    file: UploadFile,
    department_id: Annotated[UUID | None, Form()] = None,
    origin: Annotated[Origin, Form()] = "library",
) -> Document:
    name, content = await _content(file)
    checked = await viruses.check_upload(scanner, opened, name, content)
    async with opened.open() as ctx:
        return await service.upload(
            ctx,
            storage,
            name=name,
            content=content,
            department_id=department_id,
            origin=origin,
            checked=checked,
        )


@router.post("/search", operation_id="searchDocumentText")
async def search_document_text(
    body: FindPassages,
    ai: UsesAI,
    opened: Annotated[WorkspaceSession, Depends(session(Permission.DOCUMENTS_READ))],
) -> Found:
    return await finding.search(opened, ai, body)


@router.get("/{document_id}", operation_id="getDocument")
async def get_document(document_id: UUID, ctx: Reads) -> DocumentDetail:
    return await service.get(ctx, document_id)


@router.patch("/{document_id}", operation_id="updateDocument")
async def update_document(document_id: UUID, body: UpdateDocument, ctx: Reads) -> DocumentDetail:
    return await service.update(ctx, document_id, body)


@router.delete("/{document_id}", status_code=204, operation_id="deleteDocument")
async def delete_document(document_id: UUID, ctx: Reads) -> None:
    await service.delete(ctx, document_id)


@router.put("/{document_id}/access", operation_id="setDocumentAccess")
async def set_document_access(document_id: UUID, body: SetAccess, ctx: Manages) -> DocumentDetail:
    return await service.set_access(ctx, document_id, body)


@router.post("/{document_id}/library", operation_id="addDocumentToLibrary")
async def add_document_to_library(document_id: UUID, ctx: Uploads) -> DocumentDetail:
    return await service.add_to_library(ctx, document_id)


@router.get("/{document_id}/text", operation_id="readDocumentText")
async def read_document_text(document_id: UUID, ctx: Reads, after: int = 0) -> list[TextPart]:
    return await service.read_text(ctx, document_id, after)


@router.post("/{document_id}/read-again", operation_id="readDocumentAgain")
async def read_document_again(document_id: UUID, ctx: Reads) -> DocumentDetail:
    return await service.read_again(ctx, document_id)


@router.post("/{document_id}/versions", status_code=201, operation_id="addDocumentVersion")
async def add_document_version(
    document_id: UUID,
    opened: UploadsLater,
    storage: Files,
    scanner: Scans,
    file: UploadFile,
    note: Annotated[str, Form(max_length=300)] = "",
) -> DocumentDetail:
    name, content = await _content(file)
    async with opened.open() as ctx:
        # Nothing is written down about a document that this person can't see.
        await service.get(ctx, document_id)
    checked = await viruses.check_upload(scanner, opened, name, content, document_id)
    async with opened.open() as ctx:
        return await service.add_version(
            ctx,
            storage,
            document_id,
            name=name,
            content=content,
            note=note.strip(),
            checked=checked,
        )


@router.post("/{document_id}/versions/{number}/restore", operation_id="restoreDocumentVersion")
async def restore_document_version(document_id: UUID, number: int, ctx: Reads) -> DocumentDetail:
    return await service.restore_version(ctx, document_id, number)


_FILE: Any = {
    "response_class": Response,
    "responses": {200: {"content": {"application/octet-stream": {}}}},
}


def _download(name: str, content: bytes) -> Response:
    # Always a download, never shown in the page: an uploaded file is not trusted.
    return Response(
        content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{document_id}/content", operation_id="downloadDocument", **_FILE)
async def download_document(
    document_id: UUID, ctx: Reads, storage: Files, scanner: Scans
) -> Response:
    return _download(*await service.download(ctx, storage, scanner, document_id))


@router.get(
    "/{document_id}/versions/{number}/content", operation_id="downloadDocumentVersion", **_FILE
)
async def download_document_version(
    document_id: UUID, number: int, ctx: Reads, storage: Files, scanner: Scans
) -> Response:
    return _download(*await service.download(ctx, storage, scanner, document_id, number))


settings_router = APIRouter(
    prefix="/v1/workspaces/{workspace_id}/knowledge-settings", tags=["knowledge"]
)


@settings_router.get("", operation_id="getKnowledgeSettings")
async def get_knowledge_settings(ctx: Reads, ai: UsesAI) -> KnowledgeSettings:
    return await settings.get(ctx, ai)


@settings_router.put("", operation_id="saveKnowledgeSettings")
async def save_knowledge_settings(
    body: SaveKnowledgeSettings, ctx: Manages, ai: UsesAI
) -> KnowledgeSettings:
    return await settings.save(ctx, ai, body)
