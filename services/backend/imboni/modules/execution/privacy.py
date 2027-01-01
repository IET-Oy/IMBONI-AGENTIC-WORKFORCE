"""Whether a result may hold something that not everyone who sees the task may see."""

from uuid import UUID

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_one


async def private_records(ctx: WorkspaceContext, execution_id: UUID) -> bool:
    """Whether this work, or a colleague's part of it, read records of one department only."""
    row = await fetch_one(
        ctx.conn,
        """
        with recursive runs as (
          select id from app.executions where id = %(run)s and tenant_id = %(tenant)s
          union all select e.id from app.executions e join runs r on e.parent_id = r.id)
        select 1 from runs r join app.tool_calls c on c.execution_id = r.id
          and c.status = 'succeeded'
          cross join lateral jsonb_array_elements(coalesce(c.output -> 'evidence', '[]')) e
          left join app.registers l on l.id::text = e ->> 'id'
        where e ->> 'type' = 'record' and l.visibility is distinct from 'company' limit 1
        """,
        {"run": execution_id, "tenant": ctx.tenant_id},
    )
    return row is not None


async def is_private(ctx: WorkspaceContext, execution_id: UUID) -> bool:
    """Whether the result may hold something that not everyone who sees the task may see."""
    if await private_records(ctx, execution_id):
        return True
    row = await fetch_one(
        ctx.conn,
        """
        with recursive runs as (
          select id from app.executions where id = %(run)s and tenant_id = %(tenant)s
          union all select e.id from app.executions e join runs r on e.parent_id = r.id)
        select 1 from runs r join app.tool_calls c on c.execution_id = r.id
          and c.status = 'succeeded'
          cross join lateral jsonb_array_elements(coalesce(c.output -> 'evidence', '[]')) e
          left join app.documents d on d.id::text = e ->> 'id'
        where e ->> 'type' = 'integration' or (e ->> 'type' = 'document'
          and (d.visibility is distinct from 'company' or d.confidential is not false)) limit 1
        """,
        {"run": execution_id, "tenant": ctx.tenant_id},
    )
    return row is not None
