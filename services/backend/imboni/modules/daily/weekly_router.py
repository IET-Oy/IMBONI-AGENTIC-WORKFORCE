from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.daily import weeks
from imboni.modules.daily.executive import Priority
from imboni.modules.daily.weeks import (
    Assign,
    Finish,
    Proposed,
    SaveWeeklySettings,
    Show,
    Week,
    WeeklySettings,
    WeekView,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/weekly-reports", tags=["weekly reports"])
ManagesAI = Annotated[WorkspaceContext, Depends(require(Permission.AI_MANAGE))]
Reads = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_READ))]


@router.get("/settings", operation_id="getWeeklySettings")
async def get_settings(ctx: Reads) -> WeeklySettings:
    return await weeks.get_settings(ctx)


@router.put("/settings", operation_id="saveWeeklySettings")
async def save_settings(body: SaveWeeklySettings, ctx: ManagesAI) -> WeeklySettings:
    return await weeks.save_settings(ctx, body)


# People see the reports that were written for them. The queries decide about the rest.
@router.get("/weeks", operation_id="listWeeks")
async def list_weeks(ctx: Workspace, paging: Paging) -> Page[Week]:
    return await weeks.weeks(ctx, paging)


@router.get("/newest", operation_id="getNewestWeek")
async def get_newest(ctx: Workspace) -> WeekView | None:
    return await weeks.week(ctx, None)


@router.get("/weeks/{report_round_id}", operation_id="getWeek")
async def get_week(report_round_id: UUID, ctx: Workspace) -> WeekView | None:
    return await weeks.week(ctx, report_round_id)


@router.get("/recommendations", operation_id="listTrackedRecommendations")
async def list_recommendations(
    ctx: Workspace,
    paging: Paging,
    show: Show = "open",
    recommendation_id: UUID | None = None,
    department_id: UUID | None = None,
    priority: Priority | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[Proposed]:
    return await weeks.tracked(
        ctx,
        paging,
        show=show,
        recommendation_id=recommendation_id,
        department_id=department_id,
        priority=priority,
        query=q or None,
    )


@router.put("/recommendations/{recommendation_id}", operation_id="assignRecommendation")
async def assign(recommendation_id: UUID, body: Assign, ctx: Workspace) -> Proposed:
    return await weeks.assign(ctx, recommendation_id, body)


@router.post("/recommendations/{recommendation_id}/finish", operation_id="finishRecommendation")
async def finish(recommendation_id: UUID, body: Finish, ctx: Workspace) -> Proposed:
    return await weeks.finish(ctx, recommendation_id, body)
