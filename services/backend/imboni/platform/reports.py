"""How the platform is doing. Numbers only: nothing here shows what a company does."""

import time
from datetime import date, datetime
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel

from imboni.core.db import fetch_all, fetch_one
from imboni.platform.context import StaffContext

Metric = Literal[
    "agent_runs",
    "agent_runs_failed",
    "workflow_runs",
    "workflow_runs_failed",
    "ai_requests",
    "ai_tokens",
    "ai_cost_micros",
    "files_read",
    "files_failed",
    "integration_failures",
    "api_requests",
    "active_users",
    "ai_employees",
    "integrations",
    "storage_bytes",
]


class Money(BaseModel):
    """One currency. Amounts in different currencies are never added up."""

    currency: str
    # A year counts as a twelfth a month.
    monthly_cents: int
    subscriptions: int
    open_cents: int
    open_invoices: int
    overdue_cents: int
    overdue_invoices: int
    received_cents: int


class RevenueDay(BaseModel):
    day: date
    currency: str
    monthly_cents: int


class Day(BaseModel):
    day: date
    values: dict[Metric, int]


class ProviderUse(BaseModel):
    provider: str
    key_source: Literal["platform", "company"]
    simulated: bool
    requests: int
    failures: int
    tokens: int
    cost_micros: int


class CompanyUse(BaseModel):
    company_id: UUID
    name: str
    ai_cost_micros: int
    agent_runs: int
    failed: int
    integration_failures: int


class PlanUse(BaseModel):
    code: str
    name: str
    trialing: int
    active: int
    past_due: int
    suspended: int
    cancelled: int


class IntegrationFailures(BaseModel):
    connector: str
    failures: int
    companies: int


class Report(BaseModel):
    since: date
    # When usage was last written down. It is a few minutes behind.
    measured_at: datetime | None
    days: list[Day]
    providers: list[ProviderUse]
    top_companies: list[CompanyUse]
    integration_failures: list[IntegrationFailures]


class Revenue(BaseModel):
    since: date
    currencies: list[Money]
    days: list[RevenueDay]
    plans: list[PlanUse]


class ServiceState(BaseModel):
    name: Literal["database", "sign_in", "worker", "engine", "ai_work", "files", "workflows"]
    state: Literal["ok", "late", "down", "unknown"]
    detail: str
    last_seen_at: datetime | None = None


async def report(staff: StaffContext, days: int) -> Report:
    since = {"days": days}
    period = "day > (now() at time zone 'UTC')::date - %(days)s::integer"
    first = await fetch_one(
        staff.conn,
        "select (now() at time zone 'UTC')::date - %(days)s::integer + 1 as since,"
        " (select max(recorded_at) from app.usage_records"
        "   where day >= (now() at time zone 'UTC')::date - 1) as measured_at",
        since,
    )
    # A day without a record of something that happens is a day on which it didn't happen.
    rows = await fetch_all(
        staff.conn,
        f"""
        select d::date as day, coalesce(u.totals, '{{}}') as values
        from generate_series((now() at time zone 'UTC')::date - %(days)s::integer + 1,
          (now() at time zone 'UTC')::date, interval '1 day') d
          left join (select day, jsonb_object_agg(metric, total) as totals from (
              select day, metric, sum(quantity)::bigint as total from app.usage_records
              where {period} group by day, metric) m group by day) u on u.day = d::date
        order by d
        """,  # noqa: S608
        since,
    )
    providers = await fetch_all(
        staff.conn,
        "select provider, key_source, simulated, sum(requests)::bigint as requests,"  # noqa: S608
        " sum(failures)::bigint as failures, sum(tokens)::bigint as tokens,"
        f" sum(cost_micros)::bigint as cost_micros from app.ai_usage_days where {period}"
        " group by 1, 2, 3 order by cost_micros desc, 1, 2",
        since,
    )
    top = await fetch_all(
        staff.conn,
        f"""
        select t.id as company_id, t.name, coalesce(a.cost, 0)::bigint as ai_cost_micros,
          coalesce(u.runs, 0)::bigint as agent_runs, coalesce(u.failed, 0)::bigint as failed,
          coalesce(u.integration, 0)::bigint as integration_failures
        from app.tenants t
          left join (select tenant_id, sum(cost_micros) as cost from app.ai_usage_days
            where {period} and key_source = 'platform' and not simulated group by 1) a
            on a.tenant_id = t.id
          left join (select tenant_id,
              sum(quantity) filter (where metric = 'agent_runs') as runs,
              sum(quantity) filter (where metric in
                ('agent_runs_failed', 'workflow_runs_failed', 'files_failed')) as failed,
              sum(quantity) filter (where metric = 'integration_failures') as integration
            from app.usage_records where {period} group by 1) u on u.tenant_id = t.id
        where coalesce(a.cost, 0) + coalesce(u.runs, 0) + coalesce(u.failed, 0)
          + coalesce(u.integration, 0) > 0
        order by ai_cost_micros desc, failed desc, agent_runs desc, t.id limit 10
        """,  # noqa: S608
        since,
    )
    broken = await fetch_all(
        staff.conn, "select * from app.platform_integration_failures(%s)", (days,)
    )
    return Report.model_validate(
        {
            **(first or {}),
            "days": rows,
            "providers": providers,
            "top_companies": top,
            "integration_failures": broken,
        }
    )


async def revenue(staff: StaffContext, days: int) -> Revenue:
    currencies = await fetch_all(
        staff.conn,
        """
        with recurring as (
          select s.currency, count(*) as subscriptions, sum(case s.billing_interval
            when 'year' then round(s.price_cents / 12.0) else s.price_cents end) as monthly
          from app.subscriptions s join app.tenants t on t.id = s.tenant_id
          where t.status = 'active' and s.status in ('active', 'past_due') and s.price_cents > 0
          group by 1),
        billed as (
          select currency, count(*) filter (where status = 'open') as open_invoices,
            sum(total_cents) filter (where status = 'open') as open_cents,
            count(*) filter (where status = 'open' and due_at < now()) as overdue_invoices,
            sum(total_cents) filter (where status = 'open' and due_at < now()) as overdue_cents,
            sum(total_cents) filter (where paid_at >=
              ((now() at time zone 'UTC')::date - %(days)s::integer + 1)::timestamp
                at time zone 'UTC') as received
          from app.invoices group by 1)
        select currency, coalesce(monthly, 0)::bigint as monthly_cents,
          coalesce(subscriptions, 0) as subscriptions,
          coalesce(open_cents, 0)::bigint as open_cents,
          coalesce(open_invoices, 0) as open_invoices,
          coalesce(overdue_cents, 0)::bigint as overdue_cents,
          coalesce(overdue_invoices, 0) as overdue_invoices,
          coalesce(received, 0)::bigint as received_cents
        from recurring full join billed using (currency) order by monthly_cents desc, currency
        """,
        {"days": days},
    )
    history = await fetch_all(
        staff.conn,
        "select day, currency, monthly_cents from app.revenue_days"
        " where day > (now() at time zone 'UTC')::date - %s::integer order by day, currency",
        (days,),
    )
    plans = await fetch_all(
        staff.conn,
        """
        select p.code, p.name, count(*) filter (where s.status = 'trialing') as trialing,
          count(*) filter (where s.status = 'active') as active,
          count(*) filter (where s.status = 'past_due') as past_due,
          count(*) filter (where s.status = 'suspended') as suspended,
          count(*) filter (where s.status = 'cancelled') as cancelled
        from app.plans p left join app.subscriptions s on s.plan_code = p.code
        group by p.code, p.name having count(s.*) > 0 order by count(s.*) desc, p.code
        """,
    )
    first = await fetch_one(
        staff.conn,
        "select (now() at time zone 'UTC')::date - %s::integer + 1 as since",
        (days,),
    )
    return Revenue.model_validate(
        {**(first or {}), "currencies": currencies, "days": history, "plans": plans}
    )


# The worker reports every five minutes and the engine every minute or so.
_LATE_SECONDS = {"worker": 900, "engine": 900}
_WAIT_SECONDS = 600


async def health(staff: StaffContext, supabase_url: str) -> list[ServiceState]:
    started = time.perf_counter()
    now = await fetch_one(staff.conn, "select now() as at")
    took = round((time.perf_counter() - started) * 1000)
    assert now is not None  # noqa: S101
    found = [ServiceState(name="database", state="ok", detail=f"Answered in {took} ms")]
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            answer = await client.get(f"{supabase_url.rstrip('/')}/auth/v1/health")
        # Without a key it may refuse, but then it is there.
        up = answer.status_code < 500
        found.append(
            ServiceState(
                name="sign_in",
                state="ok" if up else "down",
                detail="Answered" if up else f"Answered with code {answer.status_code}",
            )
        )
    except httpx.HTTPError:
        found.append(ServiceState(name="sign_in", state="down", detail="Didn't answer"))
    jobs = await fetch_all(staff.conn, "select * from app.worker_jobs")
    for name in ("worker", "engine"):
        mine = [j for j in jobs if (j["name"] == "engine") == (name == "engine")]
        seen = [t for j in mine for t in (j["last_success_at"], j["last_failure_at"]) if t]
        failing = [
            j["name"]
            for j in mine
            if j["last_failure_at"]
            and (j["last_success_at"] is None or j["last_failure_at"] > j["last_success_at"])
        ]
        last = max(seen, default=None)
        if last is None:
            state, detail = "unknown", "It has never reported"
        elif (now["at"] - last).total_seconds() > _LATE_SECONDS[name]:
            state, detail = "down", "It has stopped reporting"
        elif failing:
            state, detail = "late", f"Failing: {', '.join(failing)}"
        else:
            state, detail = "ok", "Working"
        found.append(
            ServiceState.model_validate(
                {"name": name, "state": state, "detail": detail, "last_seen_at": last}
            )
        )
    for queue in await fetch_all(staff.conn, "select * from app.platform_queues()"):
        late = (
            queue["oldest"] is not None
            and (now["at"] - queue["oldest"]).total_seconds() > _WAIT_SECONDS
        )
        detail = f"{queue['waiting']} waiting" if queue["waiting"] else "Nothing waiting"
        found.append(
            ServiceState(name=queue["name"], state="late" if late else "ok", detail=detail)
        )
    return found
