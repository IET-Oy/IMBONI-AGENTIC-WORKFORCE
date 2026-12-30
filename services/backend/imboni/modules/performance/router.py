from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError

from imboni.core.context import WorkspaceContext, require
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.performance import kpis, service
from imboni.modules.performance.kpis import KpiResult, RecordKpiResult
from imboni.modules.performance.service import (
    Compare,
    PerformanceOverview,
    PerformanceQuery,
    PerformanceRecord,
)
from imboni.modules.workforce.catalogue import MeasureCode

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/performance", tags=["performance"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_READ))]


def _query(
    since: date | None = None,
    until: date | None = None,
    department_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> PerformanceQuery:
    try:
        return PerformanceQuery(
            since=since, until=until, department_id=department_id, agent_id=agent_id
        )
    except ValidationError as exc:
        message = str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
        raise AppError(422, "invalid_period", f"{message}.") from None


Asked = Annotated[PerformanceQuery, Depends(_query)]


@router.get("", operation_id="getPerformance")
async def get_performance(
    ctx: Reads, query: Asked, compare: Compare = "previous"
) -> PerformanceOverview:
    return await service.overview(ctx, query, compare)


@router.get("/records", operation_id="listPerformanceRecords")
async def list_performance_records(
    ctx: Reads,
    paging: Paging,
    query: Asked,
    measure: MeasureCode,
    q: Annotated[str | None, Query(max_length=100)] = None,
    problems_only: bool = False,
) -> Page[PerformanceRecord]:
    return await service.records(ctx, paging, query, measure, q or None, problems_only)


@router.get("/kpi-results", operation_id="listKpiResults")
async def list_kpi_results(
    ctx: Reads, paging: Paging, kpi_id: UUID, owner_id: UUID
) -> Page[KpiResult]:
    return await kpis.history(ctx, paging, kpi_id, owner_id)


@router.post("/kpi-results", status_code=201, operation_id="recordKpiResult")
async def record_kpi_result(body: RecordKpiResult, ctx: Reads) -> KpiResult:
    return await kpis.record(ctx, body)
