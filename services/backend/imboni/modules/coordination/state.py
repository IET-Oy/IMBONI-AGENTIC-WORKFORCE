"""An initiative's records, and the one place where its status is worked out from them."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_all, fetch_one

InitiativeStatus = Literal[
    "planning",
    "plan_review",
    "active",
    "needs_answer",
    "reporting",
    "report_review",
    "answered",
    "done",
    "stopped",
]
ItemStatus = Literal["waiting", "working", "blocked", "delivered", "skipped"]
LeadReason = Literal["message", "report"]


class Record(BaseModel):
    """A row of app.initiatives."""

    id: UUID
    title: str
    requested_by: UUID
    chief_agent_id: UUID
    lead_task_id: UUID
    playbook: str | None
    status: InitiativeStatus
    due_on: date | None
    budget_micros: int
    round: int
    lead_due: LeadReason | None
    lead_reason: LeadReason | None
    lead_execution_id: UUID | None
    question_open: bool
    proposed_plan: dict[str, Any] | None
    plan_version: int
    finished_at: datetime | None


@dataclass(frozen=True)
class Item:
    """One piece of work. Its owner, deadline and priority are those of its task."""

    id: UUID
    key: str
    task_id: UUID
    title: str
    status: ItemStatus
    task_status: str
    agent_id: UUID | None
    agent_name: str | None
    owner_name: str | None
    due_on: date | None
    is_late: bool
    late_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    execution_id: UUID | None
    # The newest run on the task, which a person may have started.
    newest_run_id: UUID | None
    confirmed_by: UUID | None
    depends_on: list[str]
    summary: str | None
    answer: str | None

    @property
    def finished(self) -> bool:
        return self.status in ("delivered", "skipped")


async def load(scope: Scope, initiative_id: UUID) -> Record | None:
    row = await fetch_one(
        scope.conn,
        "select * from app.initiatives where id = %s and tenant_id = %s",
        (initiative_id, scope.tenant_id),
    )
    return Record.model_validate(row) if row else None


async def items(scope: Scope, initiative_id: UUID) -> list[Item]:
    rows = await fetch_all(
        scope.conn,
        """
        select w.id, w.key, w.task_id, t.title, w.status, t.status as task_status,
          t.assignee_agent_id as agent_id, a.display_name as agent_name,
          coalesce(a.display_name, nullif(u.full_name, ''), u.email) as owner_name, t.due_on,
          coalesce(t.due_on < coalesce((w.finished_at at time zone s.timezone)::date,
            (now() at time zone s.timezone)::date), false) as is_late,
          w.late_at, w.started_at, w.finished_at, w.execution_id, w.confirmed_by,
          (select e.id from app.executions e where e.tenant_id = w.tenant_id
            and e.task_id = w.task_id and e.parent_id is null
            order by e.created_at desc limit 1) as newest_run_id,
          array(select b.key from app.work_item_dependencies d
            join app.work_items b on b.id = d.depends_on_id
            where d.work_item_id = w.id order by b.position) as depends_on,
          r.result ->> 'summary' as summary, r.result ->> 'answer' as answer
        from app.work_items w join app.tasks t on t.id = w.task_id
          join app.company_settings s on s.tenant_id = w.tenant_id
          left join app.agents a on a.id = t.assignee_agent_id
          left join app.memberships m on m.id = t.assignee_member_id
          left join app.users u on u.id = m.user_id
          left join app.executions r on r.id = w.execution_id
        where w.tenant_id = %s and w.initiative_id = %s order by w.position
        """,
        (scope.tenant_id, initiative_id),
    )
    return [Item(**row) for row in rows]


def ready(item: Item, all_items: list[Item]) -> bool:
    ended = {i.key for i in all_items if i.finished}
    return item.status == "waiting" and ended.issuperset(item.depends_on)


async def settle(
    scope: Scope, initiative_id: UUID, *, check_in: str | None = "0 seconds"
) -> InitiativeStatus:
    """Call after every change, with the company locked. check_in: when the engine has to look
    again by itself; None if only a person or a finished run can change anything."""
    record = await load(scope, initiative_id)
    assert record is not None  # noqa: S101 - the caller holds it
    status = record.status
    if record.finished_at is None:
        work = await items(scope, initiative_id)
        report = await fetch_one(
            scope.conn,
            "select review from app.executive_reports where tenant_id = %s"
            " and initiative_id = %s order by version desc limit 1",
            (scope.tenant_id, initiative_id),
        )
        unfinished = [i for i in work if not i.finished]
        moving = [i for i in unfinished if i.status == "working" or ready(i, work)]
        thinking = record.lead_due is not None or record.lead_execution_id is not None
        if record.proposed_plan:
            status = "plan_review"
        elif record.question_open and not thinking:
            status = "needs_answer"
        elif unfinished:
            status = "active" if moving or thinking else "needs_answer"
        elif thinking:
            status = "reporting" if work else "planning"
        elif report and report["review"] == "waiting":
            status = "report_review"
        else:
            status = "needs_answer" if work else "answered"
    await scope.conn.execute(
        "update app.initiatives set status = %s, check_at = now() + %s::interval"
        " where id = %s and tenant_id = %s",
        (status, check_in, initiative_id, scope.tenant_id),
    )
    return status


async def change(scope: Scope, initiative_id: UUID, **values: Any) -> None:
    """The names come from this codebase, never from a request."""
    columns = ", ".join(f"{name} = %({name})s" for name in values)
    await scope.conn.execute(
        f"update app.initiatives set {columns} where id = %(id)s and tenant_id = %(tenant)s",  # noqa: S608
        {**values, "id": initiative_id, "tenant": scope.tenant_id},
    )


async def shared_documents(ctx: WorkspaceContext, task_id: UUID, *, lead: bool) -> dict[UUID, str]:
    """The documents a person attached and that this work may use: all of them for the Chief,
    and only the ones named in the plan for everyone else."""
    rows = await fetch_all(
        ctx.conn,
        "select f.id, f.name from app.initiatives i"
        " join app.initiative_documents l on l.tenant_id = i.tenant_id and l.initiative_id = i.id"
        " join app.documents f on f.id = l.document_id"
        " where i.tenant_id = %(tenant)s and i.lead_task_id = %(task)s order by f.name"
        if lead
        else "select f.id, f.name from app.work_items w"
        " join app.work_item_documents l on l.tenant_id = w.tenant_id and l.work_item_id = w.id"
        " join app.documents f on f.id = l.document_id"
        " where w.tenant_id = %(tenant)s and w.task_id = %(task)s order by f.name",
        {"tenant": ctx.tenant_id, "task": task_id},
    )
    return {row["id"]: row["name"] for row in rows}
