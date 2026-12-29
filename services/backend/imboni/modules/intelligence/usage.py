"""What AI work cost and how it went. Costs are estimates from published list prices."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.pagination import Page, PageParams, paginate
from imboni.modules.entitlements import service as entitlements
from imboni.modules.entitlements.service import AIPlan
from imboni.modules.intelligence import policy

RequestStatus = Literal["started", "succeeded", "failed"]


class Totals(BaseModel):
    requests: int
    failures: int
    input_tokens: int
    output_tokens: int
    cost_micros: int


class Share(Totals):
    # A department, AI employee or model. None: not linked to one.
    id: str | None
    name: str


class Day(BaseModel):
    day: date
    cost_micros: int
    requests: int


class Usage(BaseModel):
    since: date
    totals: Totals
    runs: int
    failed_runs: int
    # Anything answered by the stand-in for testing. Its cost is not real.
    simulated_requests: int
    days: list[Day]
    by_agent: list[Share]
    by_department: list[Share]
    by_model: list[Share]
    month_spent_micros: int
    month_budget_micros: int
    # The part of this month's cost that used the platform's keys.
    credit_used_micros: int
    plan: AIPlan


class RequestEntry(BaseModel):
    """One request to a provider. Holds no prompt and no answer."""

    id: UUID
    created_at: datetime
    purpose: str
    status: RequestStatus
    provider: str
    model: str
    served_model: str | None
    key_source: Literal["platform", "company"]
    simulated: bool
    agent_name: str | None
    execution_id: UUID | None
    input_tokens: int | None
    output_tokens: int | None
    cost_micros: int | None
    latency_ms: int | None
    error_code: str | None


_SUMS = (
    "count(*) as requests, count(*) filter (where r.status = 'failed') as failures,"
    " coalesce(sum(r.input_tokens), 0)::bigint as input_tokens,"
    " coalesce(sum(r.output_tokens), 0)::bigint as output_tokens,"
    " coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint as cost_micros"
)
_PERIOD = "r.tenant_id = %(tenant)s and r.created_at >= %(since)s"


async def summary(ctx: WorkspaceContext, days: int) -> Usage:
    start = await fetch_one(
        ctx.conn, "select ((now() at time zone 'UTC')::date - %s::integer + 1) as day", (days,)
    )
    assert start is not None  # noqa: S101 - a select without a table returns a row
    params = {"tenant": ctx.tenant_id, "since": start["day"]}

    async def shares(name: str, key: str, join: str = "") -> list[Share]:
        rows = await fetch_all(
            ctx.conn,
            f"select {key} as id, {name} as name, {_SUMS} from app.ai_requests r {join}"  # noqa: S608
            f" where {_PERIOD} group by 1, 2 order by cost_micros desc, name limit 20",
            params,
        )
        return [Share.model_validate(row) for row in rows]

    totals = await fetch_one(
        ctx.conn,
        f"select {_SUMS}, count(*) filter (where r.simulated) as simulated_requests"  # noqa: S608
        f" from app.ai_requests r where {_PERIOD}",
        params,
    )
    runs = await fetch_one(
        ctx.conn,
        "select count(*) as runs, count(*) filter (where r.status = 'failed') as failed_runs"  # noqa: S608
        f" from app.executions r where {_PERIOD}",
        params,
    )
    month = await fetch_one(
        ctx.conn,
        f"select {policy.SPENT} as month_spent_micros,"  # noqa: S608
        " coalesce(sum(coalesce(cost_micros, reserved_micros))"
        " filter (where key_source = 'platform'), 0)::bigint as credit_used_micros"
        f" from app.ai_requests where tenant_id = %(tenant)s and {policy.MONTH}",
        params,
    )
    series = await fetch_all(
        ctx.conn,
        """
        select d::date as day, count(r.id) as requests,
          coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint as cost_micros
        from generate_series(%(since)s::date, (now() at time zone 'UTC')::date, '1 day') d
          left join app.ai_requests r on r.tenant_id = %(tenant)s
            and r.created_at >= d::date and r.created_at < d::date + 1
        group by 1 order by 1
        """,
        params,
    )
    rules = await policy.get(ctx)
    return Usage.model_validate(
        {
            "since": start["day"],
            "totals": totals,
            **(totals or {}),
            **(runs or {}),
            **(month or {}),
            "days": series,
            "by_agent": await shares(
                "coalesce(a.display_name, 'Writing help and tests')",
                "r.agent_id::text",
                "left join app.agents a on a.id = r.agent_id",
            ),
            "by_department": await shares(
                "coalesce(d.name, 'No department')",
                "r.department_id::text",
                "left join app.departments d on d.id = r.department_id",
            ),
            "by_model": await shares("r.model", "r.model"),
            "month_budget_micros": rules.monthly_budget_micros,
            "plan": await entitlements.ai_plan(ctx),
        }
    )


async def list_requests(
    ctx: WorkspaceContext, paging: PageParams, status: RequestStatus | None
) -> Page[RequestEntry]:
    return await paginate(
        ctx.conn,
        RequestEntry,
        "select r.*, a.display_name as agent_name from app.ai_requests r"
        " left join app.agents a on a.id = r.agent_id where r.tenant_id = %(tenant)s"
        " and (%(status)s::text is null or r.status = %(status)s)",
        {"tenant": ctx.tenant_id, "status": status},
        order="created_at desc, id",
        paging=paging,
    )
