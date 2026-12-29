from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from imboni.ai.models import ProviderCode
from imboni.core.context import Workspace, WorkspaceContext, WorkspaceSession, require, session
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.intelligence import connections, policy, usage
from imboni.modules.intelligence.connections import (
    AI,
    AIProvider,
    KeyCheck,
    SaveKey,
    SetProvider,
)
from imboni.modules.intelligence.policy import Budget, Policy, SavePolicy, SetBudget
from imboni.modules.intelligence.usage import RequestEntry, RequestStatus, Usage

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/ai", tags=["intelligence"])
Manages = Annotated[WorkspaceContext, Depends(require(Permission.AI_MANAGE))]
ManagesSession = Annotated[WorkspaceSession, Depends(session(Permission.AI_MANAGE))]


def get_ai(request: Request) -> AI:
    ai: AI = request.app.state.ai
    return ai


UsesAI = Annotated[AI, Depends(get_ai)]


@router.get("/policy", operation_id="getAiPolicy")
async def get_policy(ctx: Workspace) -> Policy:
    """Everyone may see the limits that apply to them."""
    return await policy.get(ctx)


@router.put("/policy", operation_id="updateAiPolicy")
async def update_policy(body: SavePolicy, ctx: Manages) -> Policy:
    return await policy.save(ctx, body)


@router.get("/providers", operation_id="listAiProviders")
async def list_providers(ctx: Manages, ai: UsesAI) -> list[AIProvider]:
    return await connections.list_providers(ctx, ai)


@router.put("/providers/{provider}", operation_id="setAiProvider")
async def set_provider(
    provider: ProviderCode, body: SetProvider, ctx: Manages, ai: UsesAI
) -> AIProvider:
    return await connections.set_provider(ctx, ai, provider, body)


@router.put("/providers/{provider}/key", operation_id="saveAiKey")
async def save_key(provider: ProviderCode, body: SaveKey, ctx: Manages, ai: UsesAI) -> AIProvider:
    return await connections.save_key(ctx, ai, provider, body)


@router.delete("/providers/{provider}/key", operation_id="deleteAiKey")
async def delete_key(provider: ProviderCode, ctx: Manages, ai: UsesAI) -> AIProvider:
    return await connections.delete_key(ctx, ai, provider)


@router.post("/providers/{provider}/check", operation_id="checkAiKey")
async def check_key(provider: ProviderCode, session: ManagesSession, ai: UsesAI) -> KeyCheck:
    return await connections.check(session, ai, provider)


@router.get("/budgets", operation_id="listAiBudgets")
async def list_budgets(ctx: Manages) -> list[Budget]:
    return await policy.list_budgets(ctx)


@router.put("/budgets/departments/{department_id}", operation_id="setDepartmentAiBudget")
async def set_department_budget(department_id: UUID, body: SetBudget, ctx: Manages) -> list[Budget]:
    return await policy.set_budget(ctx, "department", department_id, body)


@router.put("/budgets/agents/{agent_id}", operation_id="setAgentAiBudget")
async def set_agent_budget(agent_id: UUID, body: SetBudget, ctx: Manages) -> list[Budget]:
    return await policy.set_budget(ctx, "agent", agent_id, body)


@router.get("/usage", operation_id="getAiUsage")
async def get_usage(ctx: Manages, days: Annotated[int, Query(ge=1, le=90)] = 30) -> Usage:
    return await usage.summary(ctx, days)


@router.get("/requests", operation_id="listAiRequests")
async def list_requests(
    ctx: Manages, paging: Paging, status: RequestStatus | None = None
) -> Page[RequestEntry]:
    return await usage.list_requests(ctx, paging, status)
