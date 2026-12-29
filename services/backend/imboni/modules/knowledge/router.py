from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile

from imboni.adapters.storage import Storage
from imboni.core.context import WorkspaceContext, require
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.knowledge import service
from imboni.modules.knowledge.service import MAX_BYTES, Document, SetSharing

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/documents", tags=["knowledge"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_READ))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_MANAGE))]
Uploads = Annotated[WorkspaceContext, Depends(require(Permission.DOCUMENTS_UPLOAD))]


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


Files = Annotated[Storage, Depends(_storage)]


@router.get("", operation_id="listDocuments")
async def list_documents(
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    department_id: UUID | None = None,
) -> Page[Document]:
    return await service.search(ctx, paging, query=q or None, department_id=department_id)


@router.post("", status_code=201, operation_id="uploadDocument")
async def upload_document(
    ctx: Uploads,
    storage: Files,
    file: UploadFile,
    department_id: Annotated[UUID | None, Form()] = None,
) -> Document:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise AppError(413, "file_too_large", "Files can be up to 20 MB.")
    name = "".join(c for c in (file.filename or "") if c.isprintable()).strip()[:200]
    return await service.upload(
        ctx, storage, name=name or "Untitled", content=content, department_id=department_id
    )


@router.get(
    "/{document_id}/content",
    operation_id="downloadDocument",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download_document(document_id: UUID, ctx: Reads, storage: Files) -> Response:
    name, content = await service.download(ctx, storage, document_id)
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


@router.delete("/{document_id}", status_code=204, operation_id="deleteDocument")
async def delete_document(document_id: UUID, ctx: Reads, storage: Files) -> None:
    await service.delete(ctx, storage, document_id)


@router.put("/{document_id}/sharing", operation_id="setDocumentSharing")
async def set_document_sharing(document_id: UUID, body: SetSharing, ctx: Manages) -> Document:
    return await service.set_sharing(ctx, document_id, body)
