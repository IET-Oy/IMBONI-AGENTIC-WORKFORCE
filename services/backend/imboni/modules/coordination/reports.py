"""Executive reports: the Chief's words beside the platform's own figures."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.fields import Title, text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.coordination import state
from imboni.modules.coordination.plans import Key
from imboni.modules.coordination.state import Record

Line = Annotated[str, text(1000, 1)]


class DepartmentFinding(BaseModel):
    item_key: Key = Field(description="The key of the piece of work")
    finding: Annotated[str, text(3000, 1)] = Field(description="What matters for the leadership")


class ReportBody(BaseModel):
    headline: Title = Field(description="The one thing to know, in one line")
    summary: Annotated[str, text(5000, 1)] = Field(description="Lead with what needs a decision")
    findings: Annotated[list[DepartmentFinding], Field(min_length=1, max_length=20)] = Field(
        description="One for every piece of work, also what was not delivered"
    )
    decisions: Annotated[list[Line], Field(max_length=10)] = Field(
        description="What the leadership has to decide"
    )
    next_steps: Annotated[list[Line], Field(max_length=10)]


class ItemFact(BaseModel):
    key: str
    title: str
    owner: str | None
    status: Literal["delivered", "skipped"]
    due_on: date | None
    was_late: bool


class Facts(BaseModel):
    """Counted by the platform when the report was written."""

    items: list[ItemFact]
    delivered: int
    skipped: int
    late: int
    open_issues: int
    cost_micros: int


class ExecutiveReport(BaseModel):
    id: UUID
    initiative_id: UUID
    initiative_title: str
    version: int
    body: ReportBody
    facts: Facts
    written_by: str
    # Written by the stand-in for testing, not by a real AI model.
    simulated: bool
    review: Literal["waiting", "accepted", "changes_requested", "replaced"]
    review_note: str
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    created_at: datetime


_SELECT = """
    select r.*, i.title as initiative_title, a.display_name as written_by,
      exists (select from app.ai_requests q where q.tenant_id = r.tenant_id
        and q.execution_id = r.execution_id and q.simulated) as simulated,
      case when r.reviewed_by is not null
        then coalesce(nullif(u.full_name, ''), u.email, 'Former member') end as reviewed_by_name
    from app.executive_reports r join app.initiatives i on i.id = r.initiative_id
      join app.executions e on e.id = r.execution_id join app.agents a on a.id = e.agent_id
      left join app.users u on u.id = r.reviewed_by
    where r.tenant_id = %(tenant)s and (%(read)s or i.requested_by = %(user)s)
"""


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "read": ctx.can(Permission.EXECUTIONS_READ),
    }


async def cost(ctx: WorkspaceContext, initiative_id: UUID) -> int:
    row = await fetch_one(
        ctx.conn,
        "select coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)::bigint as n"
        " from app.ai_requests r join app.tasks t on t.id = r.task_id"
        " where r.tenant_id = %s and t.initiative_id = %s",
        (ctx.tenant_id, initiative_id),
    )
    return row["n"] if row else 0


async def write(
    ctx: WorkspaceContext, record: Record, execution_id: UUID, body: ReportBody
) -> str | UUID:
    """Saves the report for review, or says what is wrong with it."""
    work = await state.items(ctx, record.id)
    if not work:
        return "There is no work to report on. Answer in submit_result instead."
    if left := [i.key for i in work if not i.finished]:
        return f"Work is still going on: {', '.join(left)}. Report when it has ended."
    named = [f.item_key for f in body.findings]
    if sorted(named) != sorted(i.key for i in work):
        return f"Give one finding for each of these: {', '.join(i.key for i in work)}."
    issues = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.initiative_issues where tenant_id = %s"
        " and initiative_id = %s and status = 'open'",
        (ctx.tenant_id, record.id),
    )
    facts = Facts(
        items=[
            ItemFact(
                key=i.key,
                title=i.title,
                owner=i.owner_name,
                status="delivered" if i.status == "delivered" else "skipped",
                due_on=i.due_on,
                was_late=i.is_late,
            )
            for i in work
        ],
        delivered=sum(i.status == "delivered" for i in work),
        skipped=sum(i.status == "skipped" for i in work),
        late=sum(i.is_late for i in work),
        open_issues=issues["n"] if issues else 0,
        cost_micros=await cost(ctx, record.id),
    )
    await ctx.conn.execute(
        "update app.executive_reports set review = 'replaced' where tenant_id = %s"
        " and initiative_id = %s and review = 'waiting'",
        (ctx.tenant_id, record.id),
    )
    row = await fetch_one(
        ctx.conn,
        "insert into app.executive_reports (tenant_id, initiative_id, execution_id, version, body,"
        " facts) select %(tenant)s, %(initiative)s, %(run)s, count(*) + 1, %(body)s, %(facts)s"
        " from app.executive_reports where tenant_id = %(tenant)s"
        " and initiative_id = %(initiative)s returning id",
        {
            "tenant": ctx.tenant_id,
            "initiative": record.id,
            "run": execution_id,
            "body": Jsonb(body.model_dump(mode="json")),
            "facts": Jsonb(facts.model_dump(mode="json")),
        },
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    report_id: UUID = row["id"]
    return report_id


async def of_initiative(ctx: WorkspaceContext, initiative_id: UUID) -> list[ExecutiveReport]:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and r.initiative_id = %(id)s order by r.version desc",
        {**_params(ctx), "id": initiative_id},
    )
    return [ExecutiveReport.model_validate(row) for row in rows]


async def search(ctx: WorkspaceContext, paging: PageParams) -> Page[ExecutiveReport]:
    return await paginate(
        ctx.conn,
        ExecutiveReport,
        _SELECT + " and r.review in ('waiting', 'accepted')",
        _params(ctx),
        order="created_at desc, id",
        paging=paging,
    )
