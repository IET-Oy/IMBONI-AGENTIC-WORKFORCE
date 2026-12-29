"""What stands in the way of an initiative, and what a person decided about it."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission

IssueKind = Literal["question", "blocked", "late", "risk", "conflict", "decision"]
Severity = Literal["normal", "high"]


class Issue(BaseModel):
    id: UUID
    initiative_id: UUID
    initiative_title: str
    work_item_id: UUID | None
    work_item_title: str | None
    kind: IssueKind
    severity: Severity
    title: str
    details: str
    about: list[str]
    # None: the platform noticed it from its records.
    raised_by_name: str | None
    status: Literal["open", "resolved"]
    resolution: str
    resolved_by_name: str | None
    resolved_at: datetime | None
    created_at: datetime
    # The work stands still until a person says how to go on.
    needs_step: bool
    can_resolve: bool


_SELECT = """
    select x.*, i.title as initiative_title, t.title as work_item_title,
      a.display_name as raised_by_name,
      case when x.resolved_by is not null
        then coalesce(nullif(u.full_name, ''), u.email, 'Former member') end as resolved_by_name,
      x.status = 'open' and w.status is not distinct from 'blocked'
        and x.kind in ('question', 'blocked') as needs_step,
      x.status = 'open' and i.requested_by = %(user)s and %(start)s and i.finished_at is null
        as can_resolve
    from app.initiative_issues x join app.initiatives i on i.id = x.initiative_id
      left join app.work_items w on w.id = x.work_item_id
      left join app.tasks t on t.id = w.task_id
      left join app.agents a on a.id = x.raised_by_agent_id
      left join app.users u on u.id = x.resolved_by
    where x.tenant_id = %(tenant)s and (%(read)s or i.requested_by = %(user)s)
"""


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.EXECUTIONS_READ),
        "start": ctx.can(Permission.EXECUTIONS_START),
    }


async def raise_one(
    ctx: WorkspaceContext,
    initiative_id: UUID,
    kind: IssueKind,
    title: str,
    details: str = "",
    *,
    item_id: UUID | None = None,
    severity: Severity = "normal",
    about: list[str] | None = None,
    raised_by: UUID | None = None,
) -> UUID:
    row = await fetch_one(
        ctx.conn,
        "insert into app.initiative_issues (tenant_id, initiative_id, work_item_id, kind,"
        " severity, title, details, about, raised_by_agent_id)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (
            ctx.tenant_id,
            initiative_id,
            item_id,
            kind,
            severity,
            title[:300],
            details[:5000],
            about or [],
            raised_by,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    issue_id: UUID = row["id"]
    return issue_id


async def close(
    ctx: WorkspaceContext,
    initiative_id: UUID,
    resolution: str,
    *,
    issue_id: UUID | None = None,
    item_id: UUID | None = None,
    kinds: tuple[IssueKind, ...] = ("question", "blocked", "late"),
    by_person: bool = False,
) -> None:
    await ctx.conn.execute(
        "update app.initiative_issues set status = 'resolved', resolution = %(resolution)s,"
        " resolved_by = %(by)s, resolved_at = now() where tenant_id = %(tenant)s"
        " and initiative_id = %(initiative)s and status = 'open'"
        " and case when %(issue)s::uuid is not null then id = %(issue)s"
        " else kind = any(%(kinds)s) and work_item_id is not distinct from %(item)s end",
        {
            "resolution": resolution[:5000],
            "by": ctx.user_id if by_person else None,
            "tenant": ctx.tenant_id,
            "initiative": initiative_id,
            "issue": issue_id,
            "item": item_id,
            "kinds": list(kinds),
        },
    )


async def of_initiative(ctx: WorkspaceContext, initiative_id: UUID) -> list[Issue]:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and x.initiative_id = %(id)s order by x.status, x.created_at",
        {**_params(ctx), "id": initiative_id},
    )
    return [Issue.model_validate(row) for row in rows]


async def get(ctx: WorkspaceContext, issue_id: UUID) -> Issue | None:
    row = await fetch_one(
        ctx.conn, _SELECT + " and x.id = %(id)s", {**_params(ctx), "id": issue_id}
    )
    return Issue.model_validate(row) if row else None


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, status: Literal["open", "resolved"]
) -> Page[Issue]:
    return await paginate(
        ctx.conn,
        Issue,
        _SELECT
        + " and x.status = %(status)s and (%(status)s = 'resolved' or i.finished_at is null)",
        {**_params(ctx), "status": status},
        order="needs_step desc, severity, created_at desc, id",
        paging=paging,
    )
