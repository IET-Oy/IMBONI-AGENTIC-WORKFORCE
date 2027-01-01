from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.scheduling import service
from imboni.modules.scheduling.plans import SaveSchedule
from imboni.modules.scheduling.service import (
    RunView,
    ScheduleDetail,
    ScheduleRun,
    ScheduleRunDetail,
    Schedules,
    SetScheduleStatus,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["schedules"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.WORKFLOWS_READ))]
Manages = Annotated[WorkspaceContext, Depends(require(Permission.WORKFLOWS_MANAGE))]


@router.get("/schedules", operation_id="listSchedules")
async def list_schedules(ctx: Reads) -> Schedules:
    return await service.overview(ctx)


@router.post("/schedules", status_code=201, operation_id="createSchedule")
async def create_schedule(body: SaveSchedule, ctx: Manages) -> ScheduleDetail:
    return await service.create(ctx, body)


@router.get("/schedules/{schedule_id}", operation_id="getSchedule")
async def get_schedule(schedule_id: UUID, ctx: Reads) -> ScheduleDetail:
    return await service.get(ctx, schedule_id)


@router.put("/schedules/{schedule_id}", operation_id="updateSchedule")
async def update_schedule(schedule_id: UUID, body: SaveSchedule, ctx: Manages) -> ScheduleDetail:
    return await service.update(ctx, schedule_id, body)


@router.put("/schedules/{schedule_id}/status", operation_id="setScheduleStatus")
async def set_schedule_status(
    schedule_id: UUID, body: SetScheduleStatus, ctx: Manages
) -> ScheduleDetail:
    return await service.set_status(ctx, schedule_id, body)


@router.post("/schedules/{schedule_id}/runs", status_code=201, operation_id="runSchedule")
async def run_schedule(schedule_id: UUID, ctx: Manages) -> ScheduleRunDetail:
    return await service.run_now(ctx, schedule_id)


@router.get("/schedule-runs", operation_id="listScheduleRuns")
async def list_schedule_runs(
    ctx: Reads, paging: Paging, view: RunView = "all", schedule_id: UUID | None = None
) -> Page[ScheduleRun]:
    return await service.search_runs(ctx, paging, view=view, schedule_id=schedule_id)


@router.get("/schedule-runs/{schedule_run_id}", operation_id="getScheduleRun")
async def get_schedule_run(schedule_run_id: UUID, ctx: Reads) -> ScheduleRunDetail:
    return await service.get_run(ctx, schedule_run_id)
