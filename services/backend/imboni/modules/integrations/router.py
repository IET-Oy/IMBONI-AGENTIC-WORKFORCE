"""What the platform can connect to. Nothing is built yet, and the API says so."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from imboni.core.context import Workspace
from imboni.core.db import fetch_all

router = APIRouter(prefix="/v1/workspaces/{workspace_id}/integrations", tags=["integrations"])


class Integration(BaseModel):
    provider: str
    name: str
    description: str
    # "unavailable" means that this product has no working connection to it yet.
    status: Literal["unavailable", "disconnected", "connected", "error"]


# From the product owner's specification.
_CATALOGUE = (
    ("n8n", "n8n", "Workflow automation"),
    ("anthropic", "Anthropic", "AI models"),
    ("openai", "OpenAI", "AI models"),
    ("google_gemini", "Google Gemini", "AI models"),
    ("email", "Email", "Sending invitations and notifications"),
)


@router.get("", operation_id="listIntegrations")
async def list_integrations(ctx: Workspace) -> list[Integration]:
    rows = await fetch_all(
        ctx.conn,
        "select provider, status from app.integrations where tenant_id = %s",
        (ctx.tenant_id,),
    )
    status = {row["provider"]: row["status"] for row in rows}
    return [
        Integration(provider=p, name=n, description=d, status=status.get(p, "unavailable"))
        for p, n, d in _CATALOGUE
    ]
