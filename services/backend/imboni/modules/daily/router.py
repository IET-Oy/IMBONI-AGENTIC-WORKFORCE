from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.daily import reports, settings
from imboni.modules.daily.reports import (
    DailyReport,
    Day,
    DayView,
    DecideRecommendation,
    PastReport,
    Period,
    TrendDay,
)
from imboni.modules.daily.settings import DailySettings, SaveDailySettings

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/daily-reports", tags=["daily reports"])
ManagesAI = Annotated[WorkspaceContext, Depends(require(Permission.AI_MANAGE))]
Reads = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_READ))]


@router.get("/settings", operation_id="getDailySettings")
async def get_settings(ctx: Reads) -> DailySettings:
    return await settings.get(ctx)


@router.put("/settings", operation_id="saveDailySettings")
async def save_settings(body: SaveDailySettings, ctx: ManagesAI) -> DailySettings:
    return await settings.save(ctx, body)


# People see the reports that were written for them. The queries decide about the rest.
@router.get("/days", operation_id="listReportDays")
async def list_days(ctx: Workspace, paging: Paging) -> Page[Day]:
    return await reports.days(ctx, paging)


@router.get("/day", operation_id="getReportDay")
async def get_day(ctx: Workspace, on: date | None = None) -> DayView | None:
    return await reports.day(ctx, on)


@router.get("/trend", operation_id="getReportTrend")
async def get_trend(
    ctx: Workspace,
    department_id: UUID | None = None,
    days: Annotated[int, Query(ge=5, le=60)] = 20,
) -> list[TrendDay]:
    return await reports.trend(ctx, department_id, days)


@router.get("/of-department/{department_id}", operation_id="listDepartmentReports")
async def list_department(
    department_id: UUID, ctx: Workspace, paging: Paging, period: Period = "day"
) -> Page[PastReport]:
    return await reports.history(ctx, department_id, period, paging)


@router.get("/{daily_report_id}", operation_id="getDailyReport")
async def get_report(daily_report_id: UUID, ctx: Workspace) -> DailyReport:
    return await reports.get(ctx, daily_report_id)


@router.post("/{daily_report_id}/read", operation_id="markReportRead")
async def mark_read(daily_report_id: UUID, ctx: Workspace) -> DailyReport:
    return await reports.mark_read(ctx, daily_report_id)


@router.post("/recommendations/{recommendation_id}/decision", operation_id="decideRecommendation")
async def decide(
    recommendation_id: UUID, body: DecideRecommendation, ctx: Workspace
) -> DailyReport:
    return await reports.decide(ctx, recommendation_id, body)
