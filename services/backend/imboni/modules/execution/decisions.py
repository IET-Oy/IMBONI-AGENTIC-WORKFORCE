"""What the CEO decides about a recommendation of the executive report, and the work that follows.

A yes carries nothing out. The work it starts has the rights of the AI employee that does it and
asks for its own approvals."""

from datetime import date
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.daily import weeks
from imboni.modules.daily.weeks import Proposed
from imboni.modules.execution import service
from imboni.modules.intelligence.connections import AI
from imboni.modules.tasks import projects
from imboni.modules.tasks import service as tasks


class DecideProposal(BaseModel):
    decision: Literal["approved", "rejected", "analysis"]
    # For more analysis: what the CEO wants to know.
    note: Annotated[str, text(1000)] = ""
    # What a yes leads to. none: only the decision is noted.
    work: Literal["task", "project", "none"] = "none"
    project_name: Annotated[str, text(120)] = ""
    due_on: date | None = None
    # The AI employee begins at once. Without it, a person starts the work later.
    start: bool = False

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if self.decision == "analysis" and not self.note:
            raise ValueError("Say what you want to know")
        if self.decision != "approved" and self.work != "none":
            raise ValueError("Only an approved recommendation can become work")
        if self.decision == "approved" and self.start and self.work == "none":
            raise ValueError("Without a task there is nothing to start")
        if self.decision == "rejected" and self.start:
            raise ValueError("A rejected recommendation starts nothing")
        return self


async def decide(
    ctx: WorkspaceContext, ai: AI, recommendation_id: UUID, body: DecideProposal
) -> Proposed:
    ctx = await lock_workspace(ctx)
    one = await weeks.to_decide(ctx, recommendation_id)
    if one.status not in ("waiting", "analysis"):
        raise AppError(409, "already_decided", "This has been decided already.")
    made: dict[str, UUID | None] = {"task": None, "project": None, "analysis": None}
    if body.decision == "analysis":
        made["analysis"] = await _task(ctx, one, body, f"Analyse: {one.action}", None)
    elif body.work != "none":
        if body.work == "project":
            project = await projects.create(
                ctx,
                projects.SaveProject(
                    name=body.project_name or _short(one.action, 120),
                    description=_short(_about(one, body), 2000),
                    department_id=one.department_id,
                    due_on=body.due_on,
                ),
            )
            made["project"] = project.id
        made["task"] = await _task(ctx, one, body, one.action, made["project"])
    await ctx.conn.execute(
        "update app.report_recommendations set status = %s, note = %s, decided_by = %s,"
        " decided_at = now(), due_on = %s, task_id = %s, project_id = %s,"
        " analysis_task_id = coalesce(%s, analysis_task_id) where id = %s and tenant_id = %s",
        (
            body.decision,
            body.note,
            ctx.user_id,
            body.due_on,
            made["task"],
            made["project"],
            made["analysis"],
            one.id,
            ctx.tenant_id,
        ),
    )
    details: dict[str, Any] = {"note": body.note, "due_on": str(body.due_on or "")}
    details |= {k: str(v) for k, v in made.items() if v}
    await weeks.note(ctx, one, f"proposal.{body.decision}", details)
    if body.start and (task_id := made["analysis"] or made["task"]):
        await service.start(ctx, ai, task_id, service.StartRun(category=_category(body)))
    return (await weeks.proposals(ctx, "x.id = %(id)s", id=one.id))[0]


def _category(body: DecideProposal) -> Literal["analysis", "general"]:
    return "analysis" if body.decision == "analysis" else "general"


def _short(words: str, most: int) -> str:
    return words if len(words) <= most else f"{words[: most - 1]}…"


def _about(one: Proposed, body: DecideProposal) -> str:
    parts = [
        one.action,
        f"Why: {one.reason}",
        f"Expected from it: {one.benefit}",
        *(f"Assumed, not shown: {words}" for words in one.assumptions),
        f"From the Weekly Executive Report, week to {one.report_date}.",
    ]
    if body.note:
        asked = "The CEO wants to know" if body.decision == "analysis" else "Note by the CEO"
        parts.append(f"{asked}: {body.note}")
    return "\n\n".join(parts)


async def _task(
    ctx: WorkspaceContext,
    one: Proposed,
    body: DecideProposal,
    title: str,
    project_id: UUID | None,
) -> UUID:
    ctx.require(Permission.TASKS_CREATE)
    if body.start and one.agent_id is None:
        raise AppError(
            409, "no_ai_employee", "No AI employee leads this department now, so nobody can start."
        )
    task = await tasks.create(
        ctx,
        tasks.SaveTask(
            title=_short(title, 200),
            description=_short(_about(one, body), 5000),
            priority="normal" if one.priority == "medium" else one.priority,
            due_on=body.due_on,
            department_id=one.department_id,
            assignee_agent_id=one.agent_id,
            project_id=project_id,
        ),
    )
    return task.id
