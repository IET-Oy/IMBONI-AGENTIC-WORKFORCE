from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext
from imboni.core.pagination import Page, PageParams, paginate


class AuditEntry(BaseModel):
    id: int
    actor_type: Literal["user", "agent", "system"]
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
    target_id: UUID,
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
            "id": str(target_id),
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
    query: str | None,
    action: str | None,
    since: datetime | None,
    until: datetime | None,
) -> Page[AuditEntry]:
    filtered = """
        select * from app.audit_log where tenant_id = %(tenant)s
          and (%(query)s::text is null
               or strpos(lower(concat_ws(' ', actor_label, target_label)), lower(%(query)s)) > 0)
          and (%(action)s::text is null or action = %(action)s)
          and (%(since)s::timestamptz is null or created_at >= %(since)s)
          and (%(until)s::timestamptz is null or created_at < %(until)s)
    """
    return await paginate(
        ctx.conn,
        AuditEntry,
        filtered,
        {"tenant": ctx.tenant_id, "query": query, "action": action, "since": since, "until": until},
        order="created_at desc, id desc",
        paging=paging,
    )
