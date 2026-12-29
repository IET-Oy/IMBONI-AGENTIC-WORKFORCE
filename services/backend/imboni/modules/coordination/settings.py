"""Who the Chief of Staff is, the limits on its work, and the company's objectives."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import Title, text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce import agents
from imboni.modules.workforce.agents import AgentStatus

Budget = Annotated[int, Field(ge=1_000, le=1_000_000_000)]


class SaveChiefSettings(BaseModel):
    # None: the AI employee made from the Chief of Staff template.
    chief_agent_id: UUID | None
    max_items: Annotated[int, Field(ge=1, le=20)]
    max_rounds: Annotated[int, Field(ge=1, le=5)]
    item_hours: Annotated[int, Field(ge=1, le=720)]
    budget_micros: Budget


class ChiefSettings(SaveChiefSettings):
    pass


class Chief(BaseModel):
    id: UUID
    name: str
    job_title: str
    status: AgentStatus
    portrait_id: UUID | None
    # Active AI employees it can pass work to.
    team_size: int


async def get(ctx: WorkspaceContext) -> ChiefSettings:
    row = await fetch_one(
        ctx.conn, "select * from app.coordination_settings where tenant_id = %s", (ctx.tenant_id,)
    )
    return ChiefSettings.model_validate(row)


async def chief(ctx: WorkspaceContext) -> Chief | None:
    row = await fetch_one(
        ctx.conn,
        """
        select a.id, a.display_name as name, a.job_title, a.status, a.portrait_id,
          (select count(distinct x.id) from app.agents x left join app.agent_collaborators c
              on c.tenant_id = x.tenant_id and c.collaborator_id = x.id and c.agent_id = a.id
            where x.tenant_id = a.tenant_id and x.status = 'active' and x.id <> a.id
              and (x.manager_agent_id = a.id or c.agent_id is not null)) as team_size
        from app.agents a join app.coordination_settings s on s.tenant_id = a.tenant_id
        where a.tenant_id = %s and a.status <> 'archived'
          and case when s.chief_agent_id is null then a.template_code = 'chief'
            else a.id = s.chief_agent_id end
        order by a.status = 'active' desc, a.created_at limit 1
        """,
        (ctx.tenant_id,),
    )
    return Chief.model_validate(row) if row else None


async def save(ctx: WorkspaceContext, body: SaveChiefSettings) -> ChiefSettings:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await get(ctx)
    if body.chief_agent_id and body.chief_agent_id != before.chief_agent_id:
        await agents.get_active(ctx, body.chief_agent_id)
    await ctx.conn.execute(
        "update app.coordination_settings set chief_agent_id = %(chief_agent_id)s,"
        " max_items = %(max_items)s, max_rounds = %(max_rounds)s, item_hours = %(item_hours)s,"
        " budget_micros = %(budget_micros)s where tenant_id = %(tenant)s",
        {**body.model_dump(), "tenant": ctx.tenant_id},
    )
    after = await get(ctx)
    changes = audit.changes(before, after, tuple(SaveChiefSettings.model_fields))
    if changes:
        await audit.record(
            ctx,
            "chief_settings.updated",
            target_type="chief_settings",
            target_id=ctx.tenant_id,
            target_label="Chief of Staff",
            details=changes,
        )
    return after


# Objectives -----------------------------------------------------------------------------


class SaveObjective(BaseModel):
    title: Title
    details: Annotated[str, text(2000)] = ""
    priority: Literal["high", "normal", "low"] = "normal"
    due_on: date | None = None
    status: Literal["active", "achieved", "dropped"] = "active"


class Objective(SaveObjective):
    id: UUID
    created_at: datetime


async def objectives(ctx: WorkspaceContext, *, active_only: bool = False) -> list[Objective]:
    rows = await fetch_all(
        ctx.conn,
        "select * from app.company_objectives where tenant_id = %s"
        " and (not %s or status = 'active') order by status <> 'active',"
        " array_position(array['high', 'normal', 'low'], priority), due_on nulls last, created_at"
        " limit 100",
        (ctx.tenant_id, active_only),
    )
    return [Objective.model_validate(row) for row in rows]


async def save_objective(
    ctx: WorkspaceContext, objective_id: UUID | None, body: SaveObjective
) -> list[Objective]:
    ctx.require(Permission.WORKSPACE_UPDATE)
    values = {**body.model_dump(), "tenant": ctx.tenant_id, "user": ctx.user_id, "id": objective_id}
    if objective_id is None:
        row = await fetch_one(
            ctx.conn,
            "insert into app.company_objectives (tenant_id, title, details, priority, due_on,"
            " status, created_by) values (%(tenant)s, %(title)s, %(details)s, %(priority)s,"
            " %(due_on)s, %(status)s, %(user)s) returning id",
            values,
        )
    else:
        row = await fetch_one(
            ctx.conn,
            "update app.company_objectives set title = %(title)s, details = %(details)s,"
            " priority = %(priority)s, due_on = %(due_on)s, status = %(status)s"
            " where id = %(id)s and tenant_id = %(tenant)s returning id",
            values,
        )
    if row is None:
        raise AppError(404, "objective_not_found", "Objective not found.")
    await audit.record(
        ctx,
        "objective.created" if objective_id is None else "objective.updated",
        target_type="objective",
        target_id=row["id"],
        target_label=body.title,
        details=None if objective_id is None else {"status": body.status},
    )
    return await objectives(ctx)
