"""The single place where plan limits are read and enforced."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from imboni.core.billing import SubscriptionStatus
from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import DATABASE_ERRORS, AppError


class Subscription(BaseModel):
    plan_name: str
    status: SubscriptionStatus
    trial_ends_at: datetime | None
    seats_used: int
    seats_reserved: int
    seats_limit: int
    agents_used: int
    agents_limit: int
    storage_used_bytes: int
    storage_limit_bytes: int


class UsageRecord(BaseModel):
    metric: Literal[
        "active_users",
        "ai_employees",
        "storage_bytes",
        "integrations",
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
    ]
    day: date
    quantity: int


async def get_subscription(ctx: WorkspaceContext) -> Subscription:
    row = await fetch_one(
        ctx.conn,
        """
        select p.name as plan_name, s.status, s.trial_ends_at, p.max_users as seats_limit,
          p.max_agents as agents_limit, p.max_storage_mb * 1048576::bigint as storage_limit_bytes,
          (select count(*) from app.memberships m
            where m.tenant_id = s.tenant_id and m.status = 'active') as seats_used,
          (select count(*) from app.invitations i
            where i.tenant_id = s.tenant_id and i.status = 'pending' and i.expires_at > now()
          ) as seats_reserved,
          (select count(*) from app.agents a
            where a.tenant_id = s.tenant_id and a.status <> 'archived') as agents_used,
          app.storage_used() as storage_used_bytes
        from app.subscriptions s join app.plans p on p.code = s.plan_code
        where s.tenant_id = %s
        """,
        (ctx.tenant_id,),
    )
    return Subscription.model_validate(row)


async def list_usage(ctx: WorkspaceContext, days: int) -> list[UsageRecord]:
    rows = await fetch_all(
        ctx.conn,
        "select metric, day, quantity from app.usage_records where tenant_id = %s"
        " and day > (now() at time zone 'UTC')::date - %s::integer order by day, metric",
        (ctx.tenant_id, days),
    )
    return [UsageRecord.model_validate(row) for row in rows]


# Call each of these with the workspace locked, so two requests cannot share the last place.


async def require_free_seat(ctx: WorkspaceContext) -> None:
    """Pending invitations count as seats."""
    current = await get_subscription(ctx)
    if current.seats_used + current.seats_reserved >= current.seats_limit:
        raise DATABASE_ERRORS["IM005"]


async def require_free_agent(ctx: WorkspaceContext) -> None:
    current = await get_subscription(ctx)
    if current.agents_used >= current.agents_limit:
        raise AppError(409, "agent_limit_reached", "Your plan's limit for AI employees is reached.")


# Provisional, like the plan limits, until commercial plans are defined.
AI_REQUESTS_PER_DAY = 100
TODAY = "created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC'"


class AIPlan(BaseModel):
    """What the plan includes. A company's own limits come on top."""

    max_ai_runs_per_day: int
    ai_runs_today: int
    monthly_ai_credit_usd: int
    max_model_tier: Literal["economy", "standard", "advanced"]


async def ai_plan(ctx: WorkspaceContext) -> AIPlan:
    row = await fetch_one(
        ctx.conn,
        "select p.max_ai_runs_per_day, p.monthly_ai_credit_usd, p.max_model_tier,"  # noqa: S608
        f" (select count(*) from app.executions where tenant_id = s.tenant_id and {TODAY})"
        " as ai_runs_today"
        " from app.subscriptions s join app.plans p on p.code = s.plan_code"
        " where s.tenant_id = %s",
        (ctx.tenant_id,),
    )
    return AIPlan.model_validate(row)


async def require_ai_run(ctx: WorkspaceContext) -> None:
    plan = await ai_plan(ctx)
    if plan.ai_runs_today >= plan.max_ai_runs_per_day:
        raise AppError(
            429,
            "ai_run_limit_reached",
            f"Your plan includes {plan.max_ai_runs_per_day} pieces of AI work a day, and today's"
            " are used.",
        )


async def require_ai_request(ctx: Scope) -> None:
    """For the assistant, portraits and tests. Failed ones count: they may be charged for."""
    row = await fetch_one(
        ctx.conn,
        "select count(*) as used from app.ai_requests where tenant_id = %s"  # noqa: S608
        f" and purpose in ('profile_draft', 'profile_test', 'portrait') and {TODAY}",
        (ctx.tenant_id,),
    )
    if row and row["used"] >= AI_REQUESTS_PER_DAY:
        raise AppError(
            429,
            "ai_limit_reached",
            f"Your company has used today's {AI_REQUESTS_PER_DAY} requests to the assistant,"
            " for portraits and for tests. Try again tomorrow.",
        )


class WorkflowPlan(BaseModel):
    max_workflows: int
    active_workflows: int
    max_workflow_runs_per_day: int
    workflow_runs_today: int


async def workflow_plan(ctx: WorkspaceContext) -> WorkflowPlan:
    row = await fetch_one(
        ctx.conn,
        "select p.max_workflows, p.max_workflow_runs_per_day,"  # noqa: S608 - constants
        " (select count(*) from app.workflows w where w.tenant_id = s.tenant_id"
        "   and w.status = 'active') as active_workflows,"
        f" (select count(*) from app.workflow_runs where tenant_id = s.tenant_id and {TODAY})"
        " as workflow_runs_today"
        " from app.subscriptions s join app.plans p on p.code = s.plan_code"
        " where s.tenant_id = %s",
        (ctx.tenant_id,),
    )
    return WorkflowPlan.model_validate(row)


async def require_free_workflow(ctx: WorkspaceContext) -> None:
    plan = await workflow_plan(ctx)
    if plan.active_workflows >= plan.max_workflows:
        raise AppError(
            409, "workflow_limit_reached", "Your plan's limit for active workflows is reached."
        )


async def require_workflow_run(ctx: WorkspaceContext) -> None:
    plan = await workflow_plan(ctx)
    if plan.workflow_runs_today >= plan.max_workflow_runs_per_day:
        raise AppError(
            429,
            "workflow_run_limit_reached",
            f"Your plan includes {plan.max_workflow_runs_per_day} workflow runs a day, and"
            " today's are used.",
        )


async def require_storage(ctx: WorkspaceContext, size: int) -> None:
    current = await get_subscription(ctx)
    if current.storage_used_bytes + size > current.storage_limit_bytes:
        raise AppError(
            409, "storage_limit_reached", "There isn't enough storage left on your plan."
        )


class _Counted(BaseModel):
    max_files_per_month: int
    files_this_month: int
    max_integrations: int
    integrations: int
    max_api_requests_per_day: int
    api_requests_today: int
    ai_credit_used_micros: int


async def _counted(ctx: WorkspaceContext) -> _Counted:
    row = await fetch_one(
        ctx.conn,
        """
        select p.max_files_per_month, p.max_integrations, p.max_api_requests_per_day,
          (select coalesce(sum(u.quantity), 0)::bigint from app.usage_records u
            where u.tenant_id = s.tenant_id and u.metric = 'files_read'
              and u.day >= date_trunc('month', now() at time zone 'UTC')::date)
          -- Files that wait will be read as well.
          + (select count(*) from app.documents d
              where d.tenant_id = s.tenant_id and d.text_status = 'pending') as files_this_month,
          (select count(*) from app.integration_connections c
            where c.tenant_id = s.tenant_id and c.status <> 'disconnected') as integrations,
          (select coalesce(sum(u.quantity), 0)::bigint from app.usage_records u
            where u.tenant_id = s.tenant_id and u.metric = 'api_requests'
              and u.day = (now() at time zone 'UTC')::date) as api_requests_today,
          (select coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint
            from app.ai_requests r where r.tenant_id = s.tenant_id and r.key_source = 'platform'
              and r.created_at >= date_trunc('month', now() at time zone 'UTC')
                at time zone 'UTC') as ai_credit_used_micros
        from app.subscriptions s join app.plans p on p.code = s.plan_code where s.tenant_id = %s
        """,
        (ctx.tenant_id,),
    )
    return _Counted.model_validate(row)


async def require_file_reading(ctx: WorkspaceContext) -> None:
    counted = await _counted(ctx)
    if counted.files_this_month >= counted.max_files_per_month:
        raise AppError(
            409,
            "file_limit_reached",
            f"Your plan includes reading {counted.max_files_per_month} files a month, and this"
            " month's are used.",
        )


async def require_free_integration(ctx: WorkspaceContext) -> None:
    counted = await _counted(ctx)
    if counted.integrations >= counted.max_integrations:
        raise AppError(
            409, "integration_limit_reached", "Your plan's limit for integrations is reached."
        )


class Limit(BaseModel):
    """What the plan includes, and how much of it is used."""

    code: Literal[
        "users",
        "agents",
        "storage_bytes",
        "ai_runs",
        "ai_credit_micros",
        "workflows",
        "workflow_runs",
        "files",
        "integrations",
        "api_requests",
    ]
    used: int
    limit: int
    period: Literal["now", "day", "month"]


async def limits(ctx: WorkspaceContext) -> list[Limit]:
    """The same numbers that are enforced, from the same queries."""
    base, ai = await get_subscription(ctx), await ai_plan(ctx)
    flows, more = await workflow_plan(ctx), await _counted(ctx)
    credit = ai.monthly_ai_credit_usd * 1_000_000
    seats = base.seats_used + base.seats_reserved
    storage = (base.storage_used_bytes, base.storage_limit_bytes)
    runs = (flows.workflow_runs_today, flows.max_workflow_runs_per_day)
    requests = (more.api_requests_today, more.max_api_requests_per_day)
    return [
        Limit(code="users", used=seats, limit=base.seats_limit, period="now"),
        Limit(code="agents", used=base.agents_used, limit=base.agents_limit, period="now"),
        Limit(code="storage_bytes", used=storage[0], limit=storage[1], period="now"),
        Limit(
            code="integrations", used=more.integrations, limit=more.max_integrations, period="now"
        ),
        Limit(
            code="workflows", used=flows.active_workflows, limit=flows.max_workflows, period="now"
        ),
        Limit(code="ai_runs", used=ai.ai_runs_today, limit=ai.max_ai_runs_per_day, period="day"),
        Limit(code="workflow_runs", used=runs[0], limit=runs[1], period="day"),
        Limit(code="api_requests", used=requests[0], limit=requests[1], period="day"),
        Limit(
            code="ai_credit_micros", used=more.ai_credit_used_micros, limit=credit, period="month"
        ),
        Limit(
            code="files", used=more.files_this_month, limit=more.max_files_per_month, period="month"
        ),
    ]
