from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.audit import service

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/audit-log", tags=["audit"])


@router.get("", operation_id="listAuditLog")
async def list_audit_log(
    ctx: Annotated[WorkspaceContext, Depends(require(Permission.AUDIT_READ))],
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    action: Annotated[str | None, Query(max_length=60)] = None,
    area: service.AuditArea | None = None,
    actor_type: service.ActorType | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page[service.AuditEntry]:
    return await service.search(
        ctx,
        paging,
        query=q or None,
        action=action or None,
        area=area,
        actor_type=actor_type,
        since=since,
        until=until,
    )


@router.get("/check", operation_id="checkAuditLog")
async def check_audit_log(
    ctx: Annotated[WorkspaceContext, Depends(require(Permission.AUDIT_READ))],
    code: Annotated[str | None, Query(max_length=100)] = None,
) -> service.AuditCheck:
    return await service.check(ctx, code or None)
