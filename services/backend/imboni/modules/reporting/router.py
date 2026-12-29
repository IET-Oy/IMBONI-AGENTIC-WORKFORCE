from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.reporting import service
from imboni.modules.reporting.service import CreateReport, Dashboard, Report, ReportSummary

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["reporting"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_READ))]
Creates = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_CREATE))]


@router.get("/dashboard", operation_id="getDashboard")
async def get_dashboard(ctx: Workspace) -> Dashboard:
    return await service.dashboard(ctx)


@router.get("/reports", operation_id="listReports")
async def list_reports(ctx: Reads, paging: Paging) -> Page[ReportSummary]:
    return await service.list_reports(ctx, paging)


@router.post("/reports", status_code=201, operation_id="createReport")
async def create_report(body: CreateReport, ctx: Creates) -> Report:
    return await service.create(ctx, body)


@router.get("/reports/{report_id}", operation_id="getReport")
async def get_report(report_id: UUID, ctx: Reads) -> Report:
    return await service.get(ctx, report_id)
