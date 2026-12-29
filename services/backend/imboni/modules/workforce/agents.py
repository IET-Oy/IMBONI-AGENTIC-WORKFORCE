"""AI employee records. An agent is always referred to by id: names and hashtags change.

Nothing here runs an agent. Activation arrives with the execution engine.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import departments

AgentStatus = Literal["inactive", "archived"]


class SaveAgent(BaseModel):
    display_name: Annotated[str, text(80, 1)]
    hashtag: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z][A-Za-z0-9_]{1,29}$"
        ),
    ]
    job_title: Annotated[str, text(120, 2)]
    biography: Annotated[str, text(2000)] = ""
    department_id: UUID | None = None
    status: AgentStatus = "inactive"


class Agent(SaveAgent):
    id: UUID
    department_name: str | None
    created_at: datetime
    updated_at: datetime


_SELECT = """
    select a.id, a.display_name, a.hashtag, a.job_title, a.biography, a.department_id, a.status,
      a.created_at, a.updated_at, d.name as department_name
    from app.agents a left join app.departments d on d.id = a.department_id
    where a.tenant_id = %(tenant)s
"""
_HASHTAG_TAKEN = AppError(409, "hashtag_taken", "Another AI employee already uses this hashtag.")


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    department_id: UUID | None,
    status: AgentStatus | None,
) -> Page[Agent]:
    return await paginate(
        ctx.conn,
        Agent,
        _SELECT
        + """
          and (%(query)s::text is null or strpos(
            lower(a.display_name || ' #' || a.hashtag || ' ' || a.job_title), lower(%(query)s)) > 0)
          and (%(department)s::uuid is null or a.department_id = %(department)s)
          and (%(status)s::text is null or a.status = %(status)s)
        """,
        {
            "tenant": ctx.tenant_id,
            "query": query,
            "department": department_id,
            "status": status,
        },
        order="lower(display_name), id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, agent_id: UUID) -> Agent:
    row = await fetch_one(
        ctx.conn, _SELECT + " and a.id = %(id)s", {"tenant": ctx.tenant_id, "id": agent_id}
    )
    if row is None:
        raise AppError(404, "agent_not_found", "AI employee not found.")
    return Agent.model_validate(row)


async def create(ctx: WorkspaceContext, body: SaveAgent) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    await departments.require_open(ctx, body.department_id)
    if body.status != "archived":
        await entitlements.require_free_agent(ctx)
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.agents (tenant_id, display_name, hashtag, job_title, biography,"
            " department_id, status, created_by) values (%(tenant)s, %(display_name)s,"
            " %(hashtag)s, %(job_title)s, %(biography)s, %(department_id)s, %(status)s, %(user)s)"
            " returning id",
            {**body.model_dump(), "tenant": ctx.tenant_id, "user": ctx.user_id},
        )
    except UniqueViolation as exc:
        raise _HASHTAG_TAKEN from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "agent.created",
        target_type="agent",
        target_id=row["id"],
        target_label=body.display_name,
    )
    return await get(ctx, row["id"])


async def update(ctx: WorkspaceContext, agent_id: UUID, body: SaveAgent) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await get(ctx, agent_id)
    if body.department_id != before.department_id:
        await departments.require_open(ctx, body.department_id)
    if before.status == "archived" and body.status != "archived":
        await entitlements.require_free_agent(ctx)
    try:
        await ctx.conn.execute(
            "update app.agents set display_name = %(display_name)s, hashtag = %(hashtag)s,"
            " job_title = %(job_title)s, biography = %(biography)s,"
            " department_id = %(department_id)s, status = %(status)s"
            " where id = %(id)s and tenant_id = %(tenant)s",
            {**body.model_dump(), "id": agent_id, "tenant": ctx.tenant_id},
        )
    except UniqueViolation as exc:
        raise _HASHTAG_TAKEN from exc
    after = await get(ctx, agent_id)
    changes = audit.changes(
        before,
        after,
        ("display_name", "hashtag", "job_title", "biography", "department_name", "status"),
    )
    if changes:
        await audit.record(
            ctx,
            "agent.updated",
            target_type="agent",
            target_id=agent_id,
            target_label=after.display_name,
            details=changes,
        )
    return after
