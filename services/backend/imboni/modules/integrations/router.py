"""What the platform can connect to, and whether it is connected."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from imboni.core.context import Workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.modules.intelligence import connections
from imboni.modules.intelligence.router import UsesAI

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/integrations", tags=["integrations"])


class Integration(BaseModel):
    provider: str
    name: str
    description: str
    # "unavailable" means that this product has no working connection to it yet.
    status: Literal["unavailable", "disconnected", "connected", "error"]


# From the product owner's specification.
_CATALOGUE = (
    (
        "n8n",
        "n8n",
        "A built-in n8n isn't available yet. Workflows can already send to an n8n webhook through"
        " an outgoing connection.",
    ),
    ("email", "Email", "Sending invitations and notifications"),
)


@router.get("", operation_id="listIntegrations")
async def list_integrations(ctx: Workspace, ai: UsesAI) -> list[Integration]:
    rows = await fetch_all(
        ctx.conn,
        "select provider, status from app.integrations where tenant_id = %s",
        (ctx.tenant_id,),
    )
    outgoing = await fetch_one(
        ctx.conn,
        "select count(*) filter (where enabled) as usable from app.webhook_connections"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    webhooks = Integration(
        provider="webhook",
        name="Outgoing connections",
        description="Web addresses that your workflows may send to.",
        status="connected" if outgoing and outgoing["usable"] else "disconnected",
    )
    status = {row["provider"]: row["status"] for row in rows}
    models = [
        Integration(
            provider=p.code,
            name=p.name,
            description="AI models. Managed in AI settings.",
            status="disconnected"
            if p.status == "awaiting_credentials" or not p.enabled
            else "connected",
        )
        for p in await connections.list_providers(ctx, ai)
    ]
    return [*models, webhooks] + [
        Integration(provider=p, name=n, description=d, status=status.get(p, "unavailable"))
        for p, n, d in _CATALOGUE
    ]
