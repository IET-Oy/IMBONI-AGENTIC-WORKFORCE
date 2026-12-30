"""Who may approve what. A company can ask for more than the default, never for less.

Without a rule of its own, an action needs one yes from anyone whose role may approve it.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.workforce.catalogue import (
    ACTION_TYPES,
    ActionType,
    ApprovalCategory,
    Risk,
    sensitive,
)

Decider = Literal["anyone", "company", "owner"]
DEFAULT_HOURS = 72


class SavePolicy(BaseModel):
    # company: only roles that cover the whole company.
    decider: Decider = "anyone"
    approvals_needed: Annotated[int, Field(ge=1, le=2)] = 1
    # For requests of AI employees. After that, nobody can say yes any more.
    expires_hours: Annotated[int, Field(ge=1, le=720)] = DEFAULT_HOURS


class ApprovalPolicy(SavePolicy):
    action_type: ActionType
    name: str
    category: ApprovalCategory | None
    lowest_risk: Risk
    # A person approves each one, whatever else is set.
    always_asks: bool
    is_default: bool
    people: int


def authority(user: str, department: str, policy: str) -> str:
    """SQL: whether someone may approve this under today's rules and roles. The names are columns
    and aliases written in this module. `policy` may be a row of nulls: the default."""
    return f"""exists (select from app.memberships m join app.roles r on r.id = m.role_id
        where m.tenant_id = app.current_tenant_id() and m.user_id = {user} and m.status = 'active'
          and (r.key = 'owner' or exists (select from app.role_permissions rp
            where rp.role_id = r.id and rp.permission_code = 'approvals.decide'))
          and (not r.department_scoped or m.department_id = {department})
          and case coalesce({policy}.decider, 'anyone') when 'owner' then r.key = 'owner'
            when 'company' then not r.department_scoped else true end)"""  # noqa: S608


_PEOPLE = """
    select count(*) filter (where decides) as anyone,
      count(*) filter (where decides and not department_scoped) as company,
      count(*) filter (where key = 'owner') as owner
    from (select r.key, r.department_scoped, r.key = 'owner' or exists (
          select from app.role_permissions p where p.role_id = r.id
            and p.permission_code = 'approvals.decide') as decides
        from app.memberships m join app.roles r on r.id = m.role_id
        where m.tenant_id = %s and m.status = 'active') x
"""


async def _people(ctx: WorkspaceContext) -> dict[Decider, int]:
    rows = await fetch_all(ctx.conn, _PEOPLE, (ctx.tenant_id,))
    return {"anyone": rows[0]["anyone"], "company": rows[0]["company"], "owner": rows[0]["owner"]}


async def list_all(ctx: WorkspaceContext) -> list[ApprovalPolicy]:
    rows = await fetch_all(
        ctx.conn, "select * from app.approval_policies where tenant_id = %s", (ctx.tenant_id,)
    )
    own = {row["action_type"]: row for row in rows}
    people = await _people(ctx)
    found = []
    for code, kind in ACTION_TYPES.items():
        saved = SavePolicy.model_validate(own.get(code, {}))
        found.append(
            ApprovalPolicy(
                **saved.model_dump(),
                action_type=code,
                name=kind.name,
                category=kind.category,
                lowest_risk=kind.risk,
                always_asks=sensitive(code),
                is_default=code not in own,
                people=people[saved.decider],
            )
        )
    return found


async def hours_for(ctx: WorkspaceContext, action_type: ActionType) -> int:
    rows = await fetch_all(
        ctx.conn,
        "select expires_hours from app.approval_policies where tenant_id = %s and action_type = %s",
        (ctx.tenant_id, action_type),
    )
    return int(rows[0]["expires_hours"]) if rows else DEFAULT_HOURS


async def save(
    ctx: WorkspaceContext, action_type: ActionType, body: SavePolicy
) -> list[ApprovalPolicy]:
    ctx = await lock_workspace(ctx, Permission.GOVERNANCE_MANAGE)
    if (await _people(ctx))[body.decider] < body.approvals_needed:
        raise AppError(
            409,
            "not_enough_people",
            "Not enough people here could approve this. Give someone a role that can, first.",
        )
    before = next(p for p in await list_all(ctx) if p.action_type == action_type)
    await ctx.conn.execute(
        "insert into app.approval_policies"
        " (tenant_id, action_type, decider, approvals_needed, expires_hours)"
        " values (%s, %s, %s, %s, %s) on conflict (tenant_id, action_type) do update"
        " set decider = excluded.decider, approvals_needed = excluded.approvals_needed,"
        " expires_hours = excluded.expires_hours, updated_at = now()",
        (ctx.tenant_id, action_type, body.decider, body.approvals_needed, body.expires_hours),
    )
    after = await list_all(ctx)
    changed = audit.changes(
        before,
        next(p for p in after if p.action_type == action_type),
        ("decider", "approvals_needed", "expires_hours"),
    )
    if changed:
        await audit.record(
            ctx,
            "approval_policy.updated",
            target_type="approval_policy",
            target_id=ctx.tenant_id,
            target_label=ACTION_TYPES[action_type].name,
            details=changed,
        )
    return after
