from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.pagination import Page, PageParams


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
        " select %s, 'user', id, coalesce(nullif(full_name, ''), email), %s, %s, %s, %s, %s"
        " from app.users where id = %s",
        (
            ctx.tenant_id,
            action,
            target_type,
            str(target_id),
            target_label,
            Jsonb(details or {}),
            ctx.user_id,
        ),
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
    params = {
        "tenant": ctx.tenant_id,
        "query": query,
        "action": action,
        "since": since,
        "until": until,
        "limit": paging.page_size,
        "offset": paging.offset,
    }
    total = await fetch_one(ctx.conn, f"select count(*) as n from ({filtered}) f", params)  # noqa: S608
    rows = await fetch_all(
        ctx.conn,
        filtered + " order by created_at desc, id desc limit %(limit)s offset %(offset)s",
        params,
    )
    return Page[AuditEntry](
        items=[AuditEntry.model_validate(row) for row in rows],
        total=total["n"] if total else 0,
        page=paging.page,
        page_size=paging.page_size,
    )
