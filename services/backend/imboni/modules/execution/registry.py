"""The tool registry, as people see it."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all
from imboni.modules.coordination import settings as coordination
from imboni.modules.execution.base import Kind, Place, Risk
from imboni.modules.execution.gateway import Rights, rule_for
from imboni.modules.execution.tools import REGISTRY
from imboni.modules.workforce.agents import limits_for
from imboni.modules.workforce.autonomy import CEILINGS, Ceiling
from imboni.modules.workforce.catalogue import AUTONOMY_ORDER, TOOLS, ActionType, Autonomy
from imboni.modules.workforce.profile import AgentProfile


class AllowedAgent(BaseModel):
    id: UUID
    name: str
    rule: Literal["allowed", "needs_approval", "not_allowed"]


class RegisteredTool(BaseModel):
    code: str
    name: str
    description: str
    # unavailable: planned, and nothing can run it yet.
    status: Literal["implemented", "unavailable"]
    version: int | None = None
    kind: Kind | None = None
    risk: Risk | None = None
    action_type: ActionType | None = None
    # What the person asking needs in their role.
    permission: str | None = None
    built_in: bool = False
    # chief: only for the Chief of Staff. item: only in the work of an initiative. The
    # others: only for the one report they submit.
    place: Place = "any"
    timeout_seconds: float | None = None
    attempts: int | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    # The rule for each way of working, before the company's own approval choices.
    rules: dict[Autonomy, Literal["allowed", "needs_approval", "not_allowed"]] = {}
    agents: list[AllowedAgent] = []


async def list_tools(ctx: WorkspaceContext) -> list[RegisteredTool]:
    rows = await fetch_all(
        ctx.conn,
        "select a.id, a.display_name, a.hashtag, a.job_title, a.autonomy, a.config,"  # noqa: S608
        f" d.config as department_config, {CEILINGS} from app.agents a"
        " left join app.departments d on d.id = a.department_id"
        " where a.tenant_id = %s and a.status = 'active' order by lower(a.display_name)",
        (ctx.tenant_id,),
    )
    chief = await coordination.chief(ctx)
    holders = []
    for row in rows:
        profile = AgentProfile.model_validate({**row["config"], **row})
        ceilings = [Ceiling.model_validate(c) for c in row["ceilings"]]
        limits = limits_for(profile, row["department_config"], ceilings)
        holders.append((row, limits, frozenset(profile.approval_categories)))

    found = []
    for tool in REGISTRY.values():

        def rule(
            autonomy: Autonomy,
            categories: frozenset[Any] = frozenset(),
            ceilings: tuple[Ceiling, ...] = (),
        ) -> Literal["allowed", "needs_approval", "not_allowed"]:
            tools = frozenset({tool.code})  # noqa: B023 - used at once
            return rule_for(tool, Rights(None, autonomy, tools, categories, ceilings))  # type: ignore[arg-type]  # noqa: B023

        found.append(
            RegisteredTool(
                code=tool.code,
                name=tool.name,
                description=tool.description,
                status="implemented",
                version=tool.version,
                kind=tool.kind,
                risk=tool.risk,
                action_type=tool.action_type if tool.kind == "act" else None,
                permission=tool.permission,
                built_in=tool.built_in,
                place=tool.place,
                timeout_seconds=tool.timeout_seconds,
                attempts=tool.attempts,
                input_schema=tool.input.model_json_schema(),
                output_schema=tool.output.model_json_schema(),
                rules={a: rule(a) for a in AUTONOMY_ORDER},
                agents=[
                    AllowedAgent(
                        id=row["id"],
                        name=row["display_name"],
                        rule=rule(limits.autonomy, categories, tuple(limits.narrower)),
                    )
                    for row, limits, categories in holders
                    if (tool.built_in or tool.code in limits.tools)
                    and (
                        tool.place not in ("chief", "briefer", "executive")
                        or (chief and chief.id == row["id"])
                    )
                ],
            )
        )
    planned = [
        RegisteredTool(
            code=tool.code, name=tool.name, description=tool.description, status="unavailable"
        )
        for tool in TOOLS
        if tool.code not in REGISTRY
    ]
    return [*found, *planned]
