import re
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate

ActorType = Literal["user", "agent", "system"]
AuditArea = Literal["communication", "work", "approvals", "configuration", "people", "data"]
# By the first word of an action. What isn't here is a change of data.
AREAS: dict[str, tuple[str, ...]] = {
    "communication": ("message", "collaboration"),
    "work": ("tool", "run", "initiative", "objective", "workflow"),
    "approvals": ("approval", "standing_approval"),
    "configuration": (
        "agent",
        "agent_template",
        "ai_budget",
        "ai_policy",
        "ai_provider",
        "approval_policy",
        "billing_details",
        "autonomy_rule",
        "channel",
        "chief_settings",
        "connection",
        "department",
        "integration",
        "invoice",
        "knowledge_settings",
        "subscription",
        "support",
        "workspace",
    ),
    "people": ("invitation", "member", "role"),
}


class AuditCheck(BaseModel):
    checked_at: datetime
    entries: int
    intact: bool
    # The place in the chain where the first change, gap or extra entry shows.
    first_problem: int | None
    # Note it down outside Imboni. Later it proves that nothing before it was rewritten.
    code: str | None
    code_matches: bool | None


class AuditEntry(BaseModel):
    id: int
    actor_type: ActorType
    actor_id: UUID | None
    actor_label: str
    action: str
    target_type: str
    target_id: str | None
    target_label: str | None
    details: dict[str, Any]
    created_at: datetime


def changes(before: BaseModel, after: BaseModel, fields: tuple[str, ...]) -> dict[str, Any]:
    old, new = before.model_dump(mode="json"), after.model_dump(mode="json")
    return {f: {"from": old[f], "to": new[f]} for f in fields if old[f] != new[f]}


async def record(
    ctx: WorkspaceContext,
    action: str,
    *,
    target_type: str,
    target_id: UUID | None,
    target_label: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Write in the caller's transaction, so a change and its record succeed or fail together."""
    await ctx.conn.execute(
        "insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action,"
        " target_type, target_id, target_label, details)"
        " select %(tenant)s, case when %(agent)s::uuid is null then 'user' else 'agent' end,"
        " coalesce(%(agent)s, id),"
        " concat(%(agent_name)s::text || ' (AI) for ', coalesce(nullif(full_name, ''), email),"
        " ' (workflow ' || %(workflow)s::text || ')'),"
        " %(action)s, %(type)s, %(id)s, %(label)s, %(details)s from app.users where id = %(user)s",
        {
            "tenant": ctx.tenant_id,
            "agent": ctx.agent and ctx.agent.id,
            "agent_name": ctx.agent and ctx.agent.name,
            "workflow": ctx.workflow,
            "action": action,
            "type": target_type,
            "id": target_id and str(target_id),
            "label": target_label,
            "details": Jsonb(details or {}),
            "user": ctx.user_id,
        },
    )


async def record_system(
    scope: Scope,
    action: str,
    *,
    target_type: str,
    target_id: UUID,
    target_label: str,
    details: dict[str, Any] | None = None,
) -> None:
    """For what the platform does by itself, such as stopping work that failed."""
    await scope.conn.execute(
        "insert into app.audit_log (tenant_id, actor_type, actor_label, action, target_type,"
        " target_id, target_label, details) values (%s, 'system', 'Imboni', %s, %s, %s, %s, %s)",
        (scope.tenant_id, action, target_type, str(target_id), target_label, Jsonb(details or {})),
    )


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None = None,
    action: str | None = None,
    area: AuditArea | None = None,
    actor_type: ActorType | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page[AuditEntry]:
    filtered = """
        select * from app.audit_log where tenant_id = %(tenant)s
          and (%(query)s::text is null
               or strpos(lower(concat_ws(' ', actor_label, target_label)), lower(%(query)s)) > 0)
          and (%(action)s::text is null or action = %(action)s)
          and (%(area)s::text is null
               or (split_part(action, '.', 1) = any(%(areas)s)) = (%(area)s <> 'data'))
          and (%(actor)s::text is null or actor_type = %(actor)s)
          and (%(since)s::timestamptz is null or created_at >= %(since)s)
          and (%(until)s::timestamptz is null or created_at < %(until)s)
    """
    params = {
        "tenant": ctx.tenant_id,
        "query": query,
        "action": action,
        "area": area,
        # data: everything that isn't in another area.
        "areas": list(AREAS[area]) if area in AREAS else [p for a in AREAS.values() for p in a],
        "actor": actor_type,
        "since": since,
        "until": until,
    }
    return await paginate(
        ctx.conn, AuditEntry, filtered, params, order="created_at desc, id desc", paging=paging
    )


async def check(ctx: WorkspaceContext, code: str | None) -> AuditCheck:
    """Works the whole chain out again. `code` is one that someone noted down earlier."""
    place, _, value = (code or "").strip().lower().partition("-")
    if code and not re.fullmatch("[0-9]{1,17}-[0-9a-f]{64}", f"{place}-{value}"):
        raise AppError(422, "invalid_code", "That isn't a check code from this page.")
    row = await fetch_one(
        ctx.conn,
        "select * from app.check_audit_log(%s, %s)",
        (int(place) if code else None, bytes.fromhex(value) if code else None),
    )
    assert row is not None  # noqa: S101 - it always returns one row
    return AuditCheck(
        checked_at=datetime.now(UTC),
        entries=row["entries"],
        intact=row["first_problem"] is None,
        first_problem=row["first_problem"],
        code=f"{row['last_seal']}-{bytes(row['last_hash']).hex()}" if row["last_hash"] else None,
        code_matches=row["code_matches"],
    )
