from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.records import service
from imboni.modules.records.service import (
    Added,
    ChangeRecord,
    Record,
    Register,
    SaveRecord,
    SaveRegister,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/registers", tags=["records"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.RECORDS_READ))]
Writes = Annotated[WorkspaceContext, Depends(require(Permission.RECORDS_WRITE))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.RECORDS_MANAGE))]


@router.get("", operation_id="listRegisters")
async def list_registers(ctx: Reads) -> list[Register]:
    return await service.list_registers(ctx)


@router.post("", status_code=201, operation_id="createRegister")
async def create_register(body: SaveRegister, ctx: Manages) -> Register:
    return await service.create_register(ctx, body)


@router.post("/defaults", operation_id="addDefaultRegisters")
async def add_defaults(ctx: Manages) -> Added:
    return await service.add_defaults(ctx)


@router.put("/{register_id}", operation_id="updateRegister")
async def update_register(register_id: UUID, body: SaveRegister, ctx: Manages) -> Register:
    return await service.update_register(ctx, register_id, body)


@router.delete("/{register_id}", status_code=204, operation_id="deleteRegister")
async def delete_register(register_id: UUID, ctx: Manages) -> None:
    await service.delete_register(ctx, register_id)


@router.get("/{register_id}/records", operation_id="listRecords")
async def list_records(
    register_id: UUID,
    ctx: Reads,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[Record]:
    return await service.search(ctx, register_id, paging, q or None)


@router.post("/{register_id}/records", status_code=201, operation_id="createRecord")
async def create_record(register_id: UUID, body: SaveRecord, ctx: Writes) -> Record:
    return await service.create(ctx, register_id, body)


@router.put("/{register_id}/records/{record_id}", operation_id="updateRecord")
async def update_record(
    register_id: UUID, record_id: UUID, body: ChangeRecord, ctx: Writes
) -> Record:
    return await service.update(ctx, register_id, record_id, body)


@router.delete("/{register_id}/records/{record_id}", status_code=204, operation_id="deleteRecord")
async def delete_record(register_id: UUID, record_id: UUID, ctx: Manages) -> None:
    await service.delete(ctx, register_id, record_id)
