from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError

from imboni.core.context import WorkspaceContext, require
from imboni.core.errors import AppError
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.centre import analytics, archive, overview
from imboni.modules.centre.analytics import Analytics, CentreQuery, ChartCode, SourceRecord
from imboni.modules.centre.archive import ArchivedReport, Comparison, Connections
from imboni.modules.centre.overview import CentreOverview
from imboni.modules.daily.reports import Kind, Period

router = APIRouter(
    prefix="/v1/workspaces/{workspace_id}/reporting-centre", tags=["reporting centre"]
)
Reads = Annotated[WorkspaceContext, Depends(require(Permission.REPORTS_READ))]
Search = Annotated[str | None, Query(max_length=100)]


def _query(
    since: date | None = None,
    until: date | None = None,
    department_id: UUID | None = None,
    reports: Period = "day",
    currency: Annotated[str | None, Query(max_length=20)] = None,
) -> CentreQuery:
    try:
        return CentreQuery(
            since=since,
            until=until,
            department_id=department_id,
            reports=reports,
            currency=currency or None,
        )
    except ValidationError as exc:
        message = str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
        raise AppError(422, "invalid_period", f"{message}.") from None


Asked = Annotated[CentreQuery, Depends(_query)]


@router.get("", operation_id="getReportingCentre")
async def get_overview(ctx: Reads) -> CentreOverview:
    return await overview.overview(ctx)


@router.get("/analytics", operation_id="getReportingAnalytics")
async def get_analytics(ctx: Reads, query: Asked) -> Analytics:
    return await analytics.analytics(ctx, query)


@router.get("/records", operation_id="listReportingRecords")
async def list_records(
    ctx: Reads,
    paging: Paging,
    query: Asked,
    chart: ChartCode,
    series: Annotated[str | None, Query(max_length=20)] = None,
    day: date | None = None,
    q: Search = None,
) -> Page[SourceRecord]:
    return await analytics.records(ctx, paging, query, chart, series, day, q or None)


@router.get("/archive", operation_id="searchReportArchive")
async def search_archive(
    ctx: Reads,
    paging: Paging,
    q: Search = None,
    period: Period | None = None,
    kind: Kind | None = None,
    status: Literal["submitted", "late", "missing"] | None = None,
    department_id: UUID | None = None,
    agent_id: UUID | None = None,
    since: date | None = None,
    until: date | None = None,
) -> Page[ArchivedReport]:
    return await archive.search(
        ctx,
        paging,
        query=q,
        period=period,
        kind=kind,
        status=status,
        department_id=department_id,
        agent_id=agent_id,
        since=since,
        until=until,
    )


@router.get("/archive/{daily_report_id}/connections", operation_id="getReportConnections")
async def get_connections(daily_report_id: UUID, ctx: Reads) -> Connections:
    return await archive.connections(ctx, daily_report_id)


@router.get("/archive/{daily_report_id}/comparison", operation_id="compareReports")
async def compare(daily_report_id: UUID, ctx: Reads, with_id: UUID | None = None) -> Comparison:
    return await archive.compare(ctx, daily_report_id, with_id)
