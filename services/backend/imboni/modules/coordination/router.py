from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import Workspace, WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.coordination import issues, messages, playbooks, reports, service, settings
from imboni.modules.coordination.issues import Issue
from imboni.modules.coordination.messages import CollaborationMessage
from imboni.modules.coordination.playbooks import PlaybookInfo
from imboni.modules.coordination.reports import ExecutiveReport
from imboni.modules.coordination.service import (
    ChiefOverview,
    ConfirmPlan,
    Initiative,
    InitiativeSummary,
    InitiativeView,
    ResolveIssue,
    ReviewReport,
    SetLimits,
    StartInitiative,
    WriteToChief,
)
from imboni.modules.coordination.settings import (
    ChiefSettings,
    Objective,
    SaveChiefSettings,
    SaveObjective,
)
from imboni.modules.intelligence.router import UsesAI

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["coordination"])
Starts = Annotated[WorkspaceContext, Depends(require(Permission.EXECUTIONS_START))]
ManagesAI = Annotated[WorkspaceContext, Depends(require(Permission.AI_MANAGE))]
Updates = Annotated[WorkspaceContext, Depends(require(Permission.WORKSPACE_UPDATE))]
_ONE = "/initiatives/{initiative_id}"


# People see what they asked for themselves. The queries decide about the rest.
@router.get("/chief", operation_id="getChief")
async def get_chief(ctx: Workspace, ai: UsesAI) -> ChiefOverview:
    return await service.overview(ctx, ai)


@router.put("/chief/settings", operation_id="saveChiefSettings")
async def save_settings(body: SaveChiefSettings, ctx: ManagesAI) -> ChiefSettings:
    return await settings.save(ctx, body)


@router.get("/playbooks", operation_id="listPlaybooks")
async def list_playbooks(ctx: Workspace) -> list[PlaybookInfo]:
    return playbooks.listing()


@router.get("/objectives", operation_id="listObjectives")
async def list_objectives(ctx: Workspace) -> list[Objective]:
    return await settings.objectives(ctx)


@router.post("/objectives", status_code=201, operation_id="addObjective")
async def add_objective(body: SaveObjective, ctx: Updates) -> list[Objective]:
    return await settings.save_objective(ctx, None, body)


@router.put("/objectives/{objective_id}", operation_id="updateObjective")
async def update_objective(
    objective_id: UUID, body: SaveObjective, ctx: Updates
) -> list[Objective]:
    return await settings.save_objective(ctx, objective_id, body)


@router.get("/initiatives", operation_id="listInitiatives")
async def list_initiatives(
    ctx: Workspace, paging: Paging, view: InitiativeView = "all"
) -> Page[InitiativeSummary]:
    return await service.search(ctx, paging, view=view)


@router.post("/initiatives", status_code=201, operation_id="startInitiative")
async def start_initiative(body: StartInitiative, ctx: Starts, ai: UsesAI) -> Initiative:
    return await service.start(ctx, ai, body)


@router.get(_ONE, operation_id="getInitiative")
async def get_initiative(initiative_id: UUID, ctx: Workspace) -> Initiative:
    return await service.get(ctx, initiative_id)


@router.post(_ONE + "/messages", operation_id="writeToChief")
async def write_to_chief(initiative_id: UUID, body: WriteToChief, ctx: Starts) -> Initiative:
    return await service.write(ctx, initiative_id, body)


@router.post(_ONE + "/plan/confirm", operation_id="confirmPlan")
async def confirm_plan(initiative_id: UUID, body: ConfirmPlan, ctx: Starts) -> Initiative:
    return await service.confirm_plan(ctx, initiative_id, body)


@router.put(_ONE + "/limits", operation_id="setInitiativeLimits")
async def set_limits(initiative_id: UUID, body: SetLimits, ctx: Starts) -> Initiative:
    return await service.set_limits(ctx, initiative_id, body)


@router.post(_ONE + "/close", operation_id="closeInitiative")
async def close_initiative(initiative_id: UUID, ctx: Starts) -> Initiative:
    return await service.close_answered(ctx, initiative_id)


@router.post(_ONE + "/stop", operation_id="stopInitiative")
async def stop_initiative(initiative_id: UUID, ctx: Workspace) -> Initiative:
    return await service.stop(ctx, initiative_id)


@router.post(_ONE + "/reports/{executive_report_id}/review", operation_id="reviewExecutiveReport")
async def review_report(
    initiative_id: UUID, executive_report_id: UUID, body: ReviewReport, ctx: Starts
) -> Initiative:
    return await service.review(ctx, initiative_id, executive_report_id, body)


@router.get("/issues", operation_id="listIssues")
async def list_issues(
    ctx: Workspace, paging: Paging, status: Literal["open", "resolved"] = "open"
) -> Page[Issue]:
    return await issues.search(ctx, paging, status=status)


@router.post("/issues/{issue_id}/resolve", operation_id="resolveIssue")
async def resolve_issue(issue_id: UUID, body: ResolveIssue, ctx: Starts) -> Initiative:
    return await service.resolve_issue(ctx, issue_id, body)


@router.get("/executive-reports", operation_id="listExecutiveReports")
async def list_executive_reports(ctx: Workspace, paging: Paging) -> Page[ExecutiveReport]:
    return await reports.search(ctx, paging)


@router.get("/collaboration-messages", operation_id="listCollaborationMessages")
async def list_messages(
    ctx: Workspace, paging: Paging, agent_id: UUID | None = None
) -> Page[CollaborationMessage]:
    return await messages.search(ctx, paging, agent_id=agent_id)
