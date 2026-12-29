"""A company's own limits on AI. All money is in millionths of a US dollar."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit

Micros = Annotated[int, Field(ge=0, le=1_000_000_000_000)]
Fallback = Literal["none", "same_provider", "any_provider"]


class SavePolicy(BaseModel):
    # The stop switch: no new AI request starts while this is on.
    paused: bool
    fallback: Fallback
    monthly_budget_micros: Micros
    run_budget_micros: Annotated[int, Field(ge=1_000, le=1_000_000_000)]
    max_steps: Annotated[int, Field(ge=2, le=60)]
    max_minutes: Annotated[int, Field(ge=1, le=60)]


class Policy(SavePolicy):
    # Set by the platform for every company.
    platform_paused: bool


class SetBudget(BaseModel):
    """A monthly limit for one department or one AI employee. None removes it."""

    monthly_micros: Micros | None


class Budget(BaseModel):
    department_id: UUID | None
    agent_id: UUID | None
    name: str
    monthly_micros: int
    spent_micros: int


async def get(ctx: WorkspaceContext) -> Policy:
    row = await fetch_one(
        ctx.conn,
        "select p.*, s.ai_paused as platform_paused"
        " from app.ai_policies p, app.platform_settings s where p.tenant_id = %s",
        (ctx.tenant_id,),
    )
    return Policy.model_validate(row)


async def save(ctx: WorkspaceContext, body: SavePolicy) -> Policy:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await get(ctx)
    await ctx.conn.execute(
        "update app.ai_policies set paused = %(paused)s, fallback = %(fallback)s,"
        " monthly_budget_micros = %(monthly_budget_micros)s,"
        " run_budget_micros = %(run_budget_micros)s, max_steps = %(max_steps)s,"
        " max_minutes = %(max_minutes)s where tenant_id = %(tenant)s",
        {**body.model_dump(), "tenant": ctx.tenant_id},
    )
    after = await get(ctx)
    changes = audit.changes(before, after, tuple(SavePolicy.model_fields))
    if changes:
        await audit.record(
            ctx,
            "ai_policy.updated",
            target_type="ai_policy",
            target_id=ctx.tenant_id,
            target_label="AI limits",
            details=changes,
        )
    return after


# A month starts at midnight UTC on the 1st.
MONTH = "created_at >= date_trunc('month', now() at time zone 'UTC') at time zone 'UTC'"
SPENT = "coalesce(sum(coalesce(cost_micros, reserved_micros)), 0)::bigint"


async def list_budgets(ctx: WorkspaceContext) -> list[Budget]:
    rows = await fetch_all(
        ctx.conn,
        f"""
        select b.department_id, b.agent_id, coalesce(d.name, a.display_name) as name,
          b.monthly_micros, (select {SPENT} from app.ai_requests r where r.tenant_id = b.tenant_id
            and {MONTH} and (r.department_id = b.department_id or r.agent_id = b.agent_id))
          as spent_micros
        from app.ai_budgets b left join app.departments d on d.id = b.department_id
          left join app.agents a on a.id = b.agent_id
        where b.tenant_id = %s
        order by b.agent_id is not null, lower(coalesce(d.name, a.display_name))
        """,  # noqa: S608 - constants
        (ctx.tenant_id,),
    )
    return [Budget.model_validate(row) for row in rows]


async def set_budget(
    ctx: WorkspaceContext,
    owner: Literal["department", "agent"],
    owner_id: UUID,
    body: SetBudget,
) -> list[Budget]:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    column = "department_id" if owner == "department" else "agent_id"
    table, name = ("departments", "name") if owner == "department" else ("agents", "display_name")
    found = await fetch_one(
        ctx.conn,
        f"select {name} as name from app.{table} where id = %s and tenant_id = %s",  # noqa: S608 - names from the line above
        (owner_id, ctx.tenant_id),
    )
    if found is None:
        raise AppError(404, f"{owner}_not_found", "That isn't in this company.")
    await ctx.conn.execute(
        f"delete from app.ai_budgets where tenant_id = %s and {column} = %s",  # noqa: S608
        (ctx.tenant_id, owner_id),
    )
    if body.monthly_micros is not None:
        await ctx.conn.execute(
            f"insert into app.ai_budgets (tenant_id, {column}, monthly_micros)"  # noqa: S608
            " values (%s, %s, %s)",
            (ctx.tenant_id, owner_id, body.monthly_micros),
        )
    await audit.record(
        ctx,
        "ai_budget.updated",
        target_type=owner,
        target_id=owner_id,
        target_label=found["name"],
        details={"monthly_micros": body.monthly_micros},
    )
    return await list_budgets(ctx)
