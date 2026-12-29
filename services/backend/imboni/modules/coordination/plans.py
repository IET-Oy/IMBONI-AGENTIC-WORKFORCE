"""Plans the Chief proposes. Saving one does nothing. start() turns exactly one version into
work, after checking everything again on current data."""

from dataclasses import replace
from datetime import date
from typing import Annotated, Any
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from imboni.core.context import ActingAgent, WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import Title, text
from imboni.modules.coordination import messages, settings, state
from imboni.modules.coordination.messages import DataScope, Priority
from imboni.modules.coordination.state import Record
from imboni.modules.tasks import service as tasks
from imboni.modules.workforce import agents
from imboni.modules.workforce.agents import Agent

Key = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,40}$")]


class PlanItem(BaseModel):
    key: Key = Field(description="A short name for this piece of work, such as contract_review")
    agent_id: UUID = Field(description="The id of the one colleague who owns it")
    title: Title
    instruction: Annotated[str, text(3000, 5)] = Field(description="What to do")
    context: Annotated[str, text(3000)] = Field(
        description="What they need to know, and no more. They can't see your conversation."
    )
    deliverable: Annotated[str, text(1000, 3)] = Field(description="What a good result is")
    due_on: date | None = Field(description="YYYY-MM-DD, or null")
    priority: Priority
    depends_on: Annotated[list[Key], Field(max_length=20)] = Field(
        description="Keys of the work that must end first. They receive its result."
        " Work without an open dependency runs at the same time."
    )
    document_ids: Annotated[list[UUID], Field(max_length=20)] = Field(
        description="Which of the attached documents they need for this"
    )


class Plan(BaseModel):
    summary: Annotated[str, text(2000, 5)] = Field(description="The approach in a few sentences")
    items: Annotated[list[PlanItem], Field(min_length=1, max_length=20)]


async def _problems(
    ctx: WorkspaceContext, record: Record, chief: Agent, plan: Plan
) -> tuple[list[str], dict[UUID, str]]:
    limits = await settings.get(ctx)
    existing = {i.key for i in await state.items(ctx, record.id)}
    team = agents.colleagues(chief)
    active = {
        row["id"]
        for row in await fetch_all(
            ctx.conn,
            "select id from app.agents where tenant_id = %s and status = 'active' and id = any(%s)",
            (ctx.tenant_id, list(team)),
        )
    }
    documents = await state.shared_documents(ctx, record.lead_task_id, lead=True)
    today = await fetch_one(
        ctx.conn,
        "select (now() at time zone timezone)::date as today from app.company_settings"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert today is not None  # noqa: S101 - every company has settings
    found: list[str] = []
    keys = [i.key for i in plan.items]
    if record.round >= limits.max_rounds:
        found.append(f"This initiative already had {limits.max_rounds} rounds of work, the limit.")
    if len(existing) + len(keys) > limits.max_items:
        found.append(f"An initiative may have {limits.max_items} pieces of work.")
    if len(set(keys)) < len(keys) or existing & set(keys):
        found.append("Every key must be new and used once.")
    for item in plan.items:
        if item.agent_id not in team:
            found.append(f"{item.key}: that id isn't one of your colleagues.")
        elif item.agent_id not in active:
            found.append(f"{item.key}: {team[item.agent_id]} is not active.")
        for other in item.depends_on:
            if other not in keys and other not in existing:
                found.append(f"{item.key}: there is no work called {other}.")
        if not documents.keys() >= set(item.document_ids):
            found.append(f"{item.key}: only documents attached to this initiative can be shared.")
        if item.due_on and item.due_on < today["today"]:
            found.append(f"{item.key}: the deadline is in the past.")
        if item.due_on and record.due_on and item.due_on > record.due_on:
            found.append(f"{item.key}: the deadline is after the initiative's, {record.due_on}.")
    waiting = {i.key: set(i.depends_on) & set(keys) for i in plan.items}
    while free := [k for k, after in waiting.items() if not after]:
        for key in free:
            del waiting[key]
        for after in waiting.values():
            after.difference_update(free)
    if waiting:
        found.append(f"These wait for each other in a circle: {', '.join(waiting)}.")
    return found, documents


async def propose(ctx: WorkspaceContext, record: Record, chief: Agent, plan: Plan) -> list[str]:
    """Saves the plan for a person to look at, or says what is wrong with it."""
    found, _ = await _problems(ctx, record, chief, plan)
    if not found:
        await state.change(
            ctx,
            record.id,
            proposed_plan=Jsonb(plan.model_dump(mode="json")),
            plan_version=record.plan_version + 1,
        )
    return found


def _description(item: PlanItem) -> str:
    return f"{item.instruction}\n\nWhat a good result is: {item.deliverable}"[:5000]


async def start(ctx: WorkspaceContext, record: Record, *, by_person: bool) -> int:
    """Creates the work. Call with the company locked. The coordinator starts what is ready."""
    chief = await agents.get_active(ctx, record.chief_agent_id)
    plan = Plan.model_validate(record.proposed_plan)
    found, documents = await _problems(ctx, record, chief, plan)
    if found:
        raise AppError(
            409, "plan_outdated", f"This plan no longer fits: {' '.join(found)} Ask for a new one."
        )
    # The records say that the Chief passed the work on, for this person.
    acting = replace(ctx, agent=ActingAgent(chief.id, chief.display_name))
    known = {i.key: (i.id, i.title) for i in await state.items(ctx, record.id)}
    first = len(known)
    for position, item in enumerate(plan.items, first + 1):
        owner = await agents.get(ctx, item.agent_id)
        task = await tasks.create(
            acting,
            tasks.SaveTask(
                title=item.title,
                description=_description(item),
                priority=item.priority,
                due_on=item.due_on,
                department_id=owner.department_id,
                assignee_agent_id=owner.id,
            ),
            initiative_id=record.id,
        )
        row = await fetch_one(
            ctx.conn,
            "insert into app.work_items (tenant_id, initiative_id, task_id, key, position, round,"
            " confirmed_by) values (%s, %s, %s, %s, %s, %s, %s) returning id",
            (
                ctx.tenant_id,
                record.id,
                task.id,
                item.key,
                position,
                record.round + 1,
                ctx.user_id if by_person else None,
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        known[item.key] = (row["id"], item.title)
        for document_id in dict.fromkeys(item.document_ids):
            await ctx.conn.execute(
                "insert into app.work_item_documents (tenant_id, work_item_id, document_id)"
                " values (%s, %s, %s)",
                (ctx.tenant_id, row["id"], document_id),
            )
        await messages.send(
            ctx,
            "assignment",
            item.instruction,
            initiative_id=record.id,
            parent_task_id=record.lead_task_id,
            task_id=task.id,
            sender=chief.id,
            recipient=owner.id,
            context=item.context,
            deliverable=item.deliverable,
            due_on=item.due_on,
            priority=item.priority,
            scope=DataScope(
                documents=[documents[d] for d in item.document_ids], results_of=item.depends_on
            ),
        )
    for item in plan.items:
        for other in dict.fromkeys(item.depends_on):
            await ctx.conn.execute(
                "insert into app.work_item_dependencies (tenant_id, work_item_id, depends_on_id)"
                " values (%s, %s, %s)",
                (ctx.tenant_id, known[item.key][0], known[other][0]),
            )
    await state.change(ctx, record.id, proposed_plan=None, round=record.round + 1)
    return len(plan.items)


def items_of(record: dict[str, Any]) -> list[PlanItem]:
    plan = record["proposed_plan"]
    return Plan.model_validate(plan).items if plan else []
