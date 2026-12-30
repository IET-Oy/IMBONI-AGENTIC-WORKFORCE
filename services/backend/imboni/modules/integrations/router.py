from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from imboni.core.context import Workspace, WorkspaceContext, WorkspaceSession, require, session
from imboni.core.permissions import Permission
from imboni.modules.integrations import service
from imboni.modules.integrations.service import (
    CompleteSignIn,
    ConnectWithKey,
    Integration,
    IntegrationEvent,
    IntegrationOverview,
    Services,
    SignInUrl,
    StartSignIn,
    TestResult,
    UpdateIntegration,
)

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/integrations", tags=["integrations"])
Manages = Annotated[WorkspaceContext, Depends(require(Permission.INTEGRATIONS_MANAGE))]
ManagesSession = Annotated[WorkspaceSession, Depends(session(Permission.INTEGRATIONS_MANAGE))]


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


UsesServices = Annotated[Services, Depends(_services)]


@router.get("", operation_id="listIntegrations")
async def list_integrations(ctx: Workspace, services: UsesServices) -> IntegrationOverview:
    return await service.overview(ctx, services)


@router.post("/connectors/{connector}/key", status_code=201, operation_id="connectWithKey")
async def connect_with_key(
    connector: str, body: ConnectWithKey, opened: ManagesSession, services: UsesServices
) -> Integration:
    return await service.connect_with_key(opened, services, connector, body)


@router.post("/connectors/{connector}/sign-in", operation_id="startSignIn")
async def start_sign_in(
    connector: str, body: StartSignIn, ctx: Manages, services: UsesServices
) -> SignInUrl:
    return await service.start_sign_in(ctx, services, connector, body)


@router.post("/sign-in/complete", operation_id="completeSignIn")
async def complete_sign_in(
    body: CompleteSignIn, opened: ManagesSession, services: UsesServices
) -> Integration:
    return await service.complete_sign_in(opened, services, body)


@router.patch("/{integration_id}", operation_id="updateIntegration")
async def update_integration(
    integration_id: UUID, body: UpdateIntegration, ctx: Manages
) -> Integration:
    return await service.update(ctx, integration_id, body)


@router.post("/{integration_id}/test", operation_id="testIntegration")
async def test_integration(
    integration_id: UUID, opened: ManagesSession, services: UsesServices
) -> TestResult:
    return await service.test(opened, services, integration_id)


@router.get("/{integration_id}/events", operation_id="listIntegrationEvents")
async def list_integration_events(integration_id: UUID, ctx: Manages) -> list[IntegrationEvent]:
    return await service.events(ctx, integration_id)


@router.post("/{integration_id}/disconnect", operation_id="disconnectIntegration")
async def disconnect_integration(
    integration_id: UUID, opened: ManagesSession, services: UsesServices
) -> Integration:
    return await service.disconnect(opened, services, integration_id)
