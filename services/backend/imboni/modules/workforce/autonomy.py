"""Ceilings on how freely AI employees may act.

A rule is for the company, a department or one AI employee, and for every action, one tool or one
kind of action. The strictest rule that fits wins, so a rule can never give more freedom.
"""

from collections.abc import Iterable
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.modules.workforce.catalogue import AUTONOMY_ORDER, ActionType, Autonomy, ToolCode


class Ceiling(BaseModel):
    tool: ToolCode | None
    action_type: ActionType | None
    max_autonomy: Autonomy


def lowest(levels: Iterable[Autonomy]) -> Autonomy:
    return min(levels, key=AUTONOMY_ORDER.index)


def level(
    general: Autonomy, ceilings: Iterable[Ceiling], tool: str | None, action_type: ActionType | None
) -> Autonomy:
    """How freely one action may be done."""
    fits = (
        c.max_autonomy
        for c in ceilings
        if (c.tool and c.tool == tool) or (c.action_type and c.action_type == action_type)
    )
    return lowest([general, *fits])


# For a query with app.agents as a.
CEILINGS = """
      coalesce((select jsonb_agg(jsonb_build_object('tool', c.tool, 'action_type', c.action_type,
          'max_autonomy', c.max_autonomy) order by c.created_at)
        from app.autonomy_rules c where c.tenant_id = a.tenant_id
          and (c.agent_id = a.id or c.department_id = a.department_id
            or (c.agent_id is null and c.department_id is null))), '[]') as ceilings"""


async def for_department(ctx: WorkspaceContext, department_id: UUID | None) -> list[Ceiling]:
    """The rules for an AI employee that isn't saved yet."""
    rows = await fetch_all(
        ctx.conn,
        "select tool, action_type, max_autonomy from app.autonomy_rules where tenant_id = %s"
        " and agent_id is null and (department_id is null or department_id = %s)",
        (ctx.tenant_id, department_id),
    )
    return [Ceiling.model_validate(row) for row in rows]
