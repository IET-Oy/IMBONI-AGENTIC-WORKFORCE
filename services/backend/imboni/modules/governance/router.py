from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, require
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.governance import autonomy, policies, service, systems
from imboni.modules.governance.autonomy import (
    AutonomyRule,
    GrantStanding,
    SaveRule,
    StandingApproval,
)
from imboni.modules.governance.policies import ApprovalPolicy, SavePolicy
from imboni.modules.governance.service import (
    Approval,
    ApprovalDetail,
    ApprovalStatus,
    ApprovalView,
    CarriedOut,
    DecideApproval,
    RequestApproval,
)
from imboni.modules.governance.systems import AuthorisedSystem, AuthoriseSystem
from imboni.modules.workforce.catalogue import ACTS, ActionType, Risk, ToolCode

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/approvals", tags=["governance"])
Reads = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_READ))]
Requests = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_REQUEST))]
Decides = Annotated[WorkspaceContext, Depends(require(Permission.APPROVALS_DECIDE))]


@router.get("", operation_id="listApprovals")
async def list_approvals(
    ctx: Reads,
    paging: Paging,
    status: ApprovalStatus | None = None,
    view: ApprovalView | None = None,
    for_me: bool = False,
    action_type: ActionType | None = None,
    risk: Risk | None = None,
    agent_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page[Approval]:
    return await service.search(
        ctx,
        paging,
        status=status,
        view=view,
        for_me=for_me,
        action_type=action_type,
        risk=risk,
        agent_id=agent_id,
        query=q or None,
        since=since,
        until=until,
    )


@router.post("", status_code=201, operation_id="requestApproval")
async def request_approval(body: RequestApproval, ctx: Requests) -> ApprovalDetail:
    return await service.request(ctx, body)


@router.get("/{approval_id}", operation_id="getApproval")
async def get_approval(approval_id: UUID, ctx: Reads) -> ApprovalDetail:
    return await service.get(ctx, approval_id)


@router.post("/{approval_id}/decision", operation_id="decideApproval")
async def decide_approval(approval_id: UUID, body: DecideApproval, ctx: Decides) -> ApprovalDetail:
    return await service.decide(ctx, approval_id, body)


@router.post("/{approval_id}/withdraw", operation_id="withdrawApproval")
async def withdraw_approval(approval_id: UUID, ctx: Requests) -> ApprovalDetail:
    return await service.withdraw(ctx, approval_id)


@router.post("/{approval_id}/carried-out", operation_id="recordApprovalCarriedOut")
async def record_carried_out(approval_id: UUID, body: CarriedOut, ctx: Reads) -> ApprovalDetail:
    return await service.carry_out(ctx, approval_id, body)


rules_router = APIRouter(prefix="/v1/workspaces/{workspace_id}/governance", tags=["governance"])
ReadsRules = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_READ))]
ManagesRules = Annotated[WorkspaceContext, Depends(require(Permission.GOVERNANCE_MANAGE))]


class Governance(BaseModel):
    rules: list[AutonomyRule]
    policies: list[ApprovalPolicy]
    standing_approvals: list[StandingApproval]
    # The tools that change something others see. Only these can be approved beforehand.
    routine_tools: list[ToolCode]


@rules_router.get("", operation_id="getGovernance")
async def get_governance(ctx: ReadsRules) -> Governance:
    return Governance(
        rules=await autonomy.list_rules(ctx),
        policies=await policies.list_all(ctx),
        standing_approvals=await autonomy.list_standing(ctx),
        routine_tools=list(ACTS),
    )


@rules_router.put("/autonomy-rules", operation_id="saveAutonomyRule")
async def save_autonomy_rule(body: SaveRule, ctx: ManagesRules) -> list[AutonomyRule]:
    return await autonomy.save_rule(ctx, body)


@rules_router.delete("/autonomy-rules/{rule_id}", operation_id="removeAutonomyRule")
async def remove_autonomy_rule(rule_id: UUID, ctx: ManagesRules) -> list[AutonomyRule]:
    return await autonomy.remove_rule(ctx, rule_id)


@rules_router.put("/approval-policies/{action_type}", operation_id="saveApprovalPolicy")
async def save_approval_policy(
    action_type: ActionType, body: SavePolicy, ctx: ManagesRules
) -> list[ApprovalPolicy]:
    return await policies.save(ctx, action_type, body)


@rules_router.post("/standing-approvals", status_code=201, operation_id="grantStandingApproval")
async def grant_standing_approval(body: GrantStanding, ctx: Decides) -> list[StandingApproval]:
    return await autonomy.grant(ctx, body)


@rules_router.post("/standing-approvals/{standing_id}/end", operation_id="endStandingApproval")
async def end_standing_approval(standing_id: UUID, ctx: ReadsRules) -> list[StandingApproval]:
    return await autonomy.end(ctx, standing_id)


@rules_router.get("/systems", operation_id="listAuthorisedSystems")
async def list_systems(ctx: ReadsRules) -> list[AuthorisedSystem]:
    return await systems.list_all(ctx)


@rules_router.post("/systems", status_code=201, operation_id="authoriseSystem")
async def authorise_system(body: AuthoriseSystem, ctx: ManagesRules) -> list[AuthorisedSystem]:
    return await systems.authorise(ctx, body)


@rules_router.post("/systems/{system_id}/withdraw", operation_id="withdrawAuthorisedSystem")
async def withdraw_system(system_id: UUID, ctx: ManagesRules) -> list[AuthorisedSystem]:
    return await systems.withdraw(ctx, system_id)
