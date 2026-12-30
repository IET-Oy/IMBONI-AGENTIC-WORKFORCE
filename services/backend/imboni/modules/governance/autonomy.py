"""How freely AI employees may act: the company's ceilings, and routine actions that a person
approved beforehand. Both are read again at the moment of every action."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.governance.policies import authority
from imboni.modules.workforce import agents, departments
from imboni.modules.workforce.catalogue import (
    ACTION_TYPES,
    ACTS,
    TOOLS,
    ActionType,
    Autonomy,
    ToolCode,
    sensitive,
)

_TOOL_NAMES = {tool.code: tool.name for tool in TOOLS}


class SaveRule(BaseModel):
    """A ceiling. Neither a department nor an AI employee: the whole company."""

    department_id: UUID | None = None
    agent_id: UUID | None = None
    tool: ToolCode | None = None
    action_type: ActionType | None = None
    max_autonomy: Autonomy
    note: Annotated[str, text(300)] = ""

    @model_validator(mode="after")
    def _one_place(self) -> Self:
        if self.department_id and self.agent_id:
            raise ValueError("Choose a department or an AI employee, not both")
        if self.tool and self.action_type:
            raise ValueError("Choose a tool or a kind of action, not both")
        return self


class AutonomyRule(SaveRule):
    id: UUID
    department_name: str | None
    agent_name: str | None
    created_by_name: str
    created_at: datetime


class GrantStanding(BaseModel):
    agent_id: UUID
    tool: ToolCode
    max_per_day: Annotated[int, Field(ge=1, le=500)] = 10
    days: Annotated[int, Field(ge=1, le=90)] = 30
    note: Annotated[str, text(500, 2)]


class StandingApproval(BaseModel):
    id: UUID
    agent_id: UUID
    agent_name: str
    tool: ToolCode
    max_per_day: int
    used_today: int
    note: str
    granted_by_name: str
    created_at: datetime
    expires_at: datetime
    # Why it has no effect at the moment, if it has none.
    problem: str | None
    can_end: bool


# Rules --------------------------------------------------------------------------------------------


async def list_rules(ctx: WorkspaceContext) -> list[AutonomyRule]:
    rows = await fetch_all(
        ctx.conn,
        "select c.*, d.name as department_name, a.display_name as agent_name,"
        " coalesce(nullif(u.full_name, ''), u.email, 'Former member') as created_by_name"
        " from app.autonomy_rules c left join app.departments d on d.id = c.department_id"
        " left join app.agents a on a.id = c.agent_id left join app.users u on u.id = c.created_by"
        " where c.tenant_id = %s order by d.name nulls first, a.display_name nulls first,"
        " c.created_at",
        (ctx.tenant_id,),
    )
    return [AutonomyRule.model_validate(row) for row in rows]


def _about(rule: SaveRule, place: str | None) -> str:
    what = "every action"
    if rule.tool:
        what = _TOOL_NAMES[rule.tool]
    elif rule.action_type:
        what = ACTION_TYPES[rule.action_type].name
    return f"{place or 'Whole company'}: {what}"


async def save_rule(ctx: WorkspaceContext, body: SaveRule) -> list[AutonomyRule]:
    """A rule for the same place and action takes the place of the old one."""
    ctx = await lock_workspace(ctx, Permission.GOVERNANCE_MANAGE)
    place = None
    if body.agent_id:
        place = (await agents.get(ctx, body.agent_id)).display_name
    elif body.department_id:
        place = (await departments.get(ctx, body.department_id)).name
    old = await fetch_one(
        ctx.conn,
        "select id, max_autonomy from app.autonomy_rules where tenant_id = %s"
        " and department_id is not distinct from %s and agent_id is not distinct from %s"
        " and tool is not distinct from %s and action_type is not distinct from %s",
        (ctx.tenant_id, body.department_id, body.agent_id, body.tool, body.action_type),
    )
    if old:
        await ctx.conn.execute(
            "update app.autonomy_rules set max_autonomy = %s, note = %s"
            " where id = %s and tenant_id = %s",
            (body.max_autonomy, body.note, old["id"], ctx.tenant_id),
        )
        rule_id = old["id"]
    else:
        row = await fetch_one(
            ctx.conn,
            "insert into app.autonomy_rules (tenant_id, department_id, agent_id, tool, action_type,"
            " max_autonomy, note, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
            (
                ctx.tenant_id,
                body.department_id,
                body.agent_id,
                body.tool,
                body.action_type,
                body.max_autonomy,
                body.note,
                ctx.user_id,
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        rule_id = row["id"]
    await audit.record(
        ctx,
        "autonomy_rule.saved",
        target_type="autonomy_rule",
        target_id=rule_id,
        target_label=_about(body, place),
        details={
            "max_autonomy": {"from": old and old["max_autonomy"], "to": body.max_autonomy},
            **({"note": body.note} if body.note else {}),
        },
    )
    return await list_rules(ctx)


async def remove_rule(ctx: WorkspaceContext, rule_id: UUID) -> list[AutonomyRule]:
    ctx = await lock_workspace(ctx, Permission.GOVERNANCE_MANAGE)
    rule = next((r for r in await list_rules(ctx) if r.id == rule_id), None)
    if rule is None:
        raise AppError(404, "rule_not_found", "Rule not found.")
    await ctx.conn.execute(
        "delete from app.autonomy_rules where id = %s and tenant_id = %s", (rule_id, ctx.tenant_id)
    )
    await audit.record(
        ctx,
        "autonomy_rule.removed",
        target_type="autonomy_rule",
        target_id=rule_id,
        target_label=_about(rule, rule.agent_name or rule.department_name),
        details={"max_autonomy": {"from": rule.max_autonomy, "to": None}},
    )
    return await list_rules(ctx)


# Standing approvals -------------------------------------------------------------------------------

# Refused attempts don't count. A day is a day where the company is.
_USED_TODAY = """(select count(*) from app.tool_calls c
      join app.company_settings cs on cs.tenant_id = c.tenant_id
    where c.tenant_id = s.tenant_id and c.standing_approval_id = s.id and c.status = 'succeeded'
      and (c.created_at at time zone cs.timezone)::date = (now() at time zone cs.timezone)::date)"""
_STANDING = f"""
    select s.*, g.display_name as agent_name, g.status as agent_status,
      g.department_id as agent_department_id, {_USED_TODAY} as used_today,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as granted_by_name,
      {authority("s.granted_by", "g.department_id", "p")} as authorised
    from app.standing_approvals s join app.agents g on g.id = s.agent_id
      left join app.users u on u.id = s.granted_by
      left join app.approval_policies p on p.tenant_id = s.tenant_id
        and p.action_type = (%(types)s::jsonb ->> s.tool)
    where s.tenant_id = %(tenant)s and s.ended_at is null and s.expires_at > now()
"""  # noqa: S608 - constants


def _standing_params(ctx: WorkspaceContext) -> dict[str, object]:
    types = ", ".join(f'"{tool}": "{act.action_type}"' for tool, act in ACTS.items())
    return {"tenant": ctx.tenant_id, "types": f"{{{types}}}"}


async def list_standing(ctx: WorkspaceContext) -> list[StandingApproval]:
    rows = await fetch_all(
        ctx.conn, _STANDING + " order by g.display_name, s.tool", _standing_params(ctx)
    )
    found = []
    for row in rows:
        act = ACTS[row["tool"]]
        level = (await agents.get(ctx, row["agent_id"])).limits.level(act.action_type, row["tool"])
        problem = None
        if row["tool_version"] != act.version:
            problem = "The tool has changed since. Give the approval again."
        elif not row["authorised"]:
            problem = "The person who gave it may no longer approve this."
        elif row["agent_status"] != "active":
            problem = "The AI employee is not active."
        elif level in ("advisory", "assisted"):
            problem = "Its limits ask for a person each time, or don't allow the action."
        elif level == "controlled_autonomous":
            problem = "Not needed: it may do this within its limits."
        found.append(
            StandingApproval(
                **{k: row[k] for k in StandingApproval.model_fields if k in row},
                problem=problem,
                can_end=ctx.can_in(Permission.APPROVALS_DECIDE, row["agent_department_id"])
                or ctx.can(Permission.GOVERNANCE_MANAGE),
            )
        )
    return found


async def _may_grant(
    ctx: WorkspaceContext, action_type: ActionType, department: UUID | None
) -> bool:
    row = await fetch_one(
        ctx.conn,
        f"select {authority('%(user)s', '%(department)s::uuid', 'p')} as may"  # noqa: S608
        " from (select 1) one left join app.approval_policies p"
        " on p.tenant_id = %(tenant)s and p.action_type = %(type)s",
        {
            "user": ctx.user_id,
            "department": department,
            "tenant": ctx.tenant_id,
            "type": action_type,
        },
    )
    return bool(row and row["may"])


async def grant(ctx: WorkspaceContext, body: GrantStanding) -> list[StandingApproval]:
    ctx = await lock_workspace(ctx, Permission.APPROVALS_DECIDE)
    agent = await agents.get(ctx, body.agent_id)
    ctx.require_in(Permission.APPROVALS_DECIDE, agent.department_id)
    act = ACTS.get(body.tool)
    if act is None or sensitive(act.action_type):
        raise AppError(422, "not_routine", "This can't be approved beforehand.")
    if not await _may_grant(ctx, act.action_type, agent.department_id):
        raise not_allowed("Your company's approval rules ask for someone else to approve this.")
    if agent.status == "archived" or body.tool not in agent.tools:
        raise AppError(409, "not_available", "This AI employee doesn't have that tool.")
    await ctx.conn.execute(
        "update app.standing_approvals set ended_at = now(), ended_by = %s where tenant_id = %s"
        " and agent_id = %s and tool = %s and ended_at is null and expires_at <= now()",
        (ctx.user_id, ctx.tenant_id, agent.id, body.tool),
    )
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.standing_approvals (tenant_id, agent_id, tool, tool_version,"
            " max_per_day, note, granted_by, expires_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, now() + make_interval(days => %s)) returning id",
            (
                ctx.tenant_id,
                agent.id,
                body.tool,
                act.version,
                body.max_per_day,
                body.note,
                ctx.user_id,
                body.days,
            ),
        )
    except UniqueViolation:
        raise AppError(
            409, "already_approved", "There already is one. End it before you give another."
        ) from None
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "standing_approval.granted",
        target_type="standing_approval",
        target_id=row["id"],
        target_label=f"{agent.display_name}: {_TOOL_NAMES[body.tool]}",
        details={"max_per_day": body.max_per_day, "days": body.days, "note": body.note},
    )
    return await list_standing(ctx)


async def end(ctx: WorkspaceContext, standing_id: UUID) -> list[StandingApproval]:
    ctx = await lock_workspace(ctx)
    standing = next((s for s in await list_standing(ctx) if s.id == standing_id), None)
    if standing is None:
        raise AppError(404, "standing_approval_not_found", "Standing approval not found.")
    if not standing.can_end:
        raise not_allowed()
    await ctx.conn.execute(
        "update app.standing_approvals set ended_at = now(), ended_by = %s"
        " where id = %s and tenant_id = %s",
        (ctx.user_id, standing_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        "standing_approval.ended",
        target_type="standing_approval",
        target_id=standing_id,
        target_label=f"{standing.agent_name}: {_TOOL_NAMES[standing.tool]}",
    )
    return await list_standing(ctx)


async def covers(ctx: WorkspaceContext, agent_id: UUID, tool: str) -> UUID | None:
    """The standing approval that allows one more of these right now. Call with the company
    locked, so two actions can't both take the last one of the day."""
    act = ACTS.get(tool)  # type: ignore[call-overload]
    if act is None or sensitive(act.action_type):
        return None
    row = await fetch_one(
        ctx.conn,
        f"select id from ({_STANDING}) x where agent_id = %(agent)s and tool = %(tool)s"  # noqa: S608
        " and tool_version = %(version)s and authorised and used_today < max_per_day",
        {**_standing_params(ctx), "agent": agent_id, "tool": tool, "version": act.version},
    )
    return row["id"] if row else None
