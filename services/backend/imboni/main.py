"""The company API. Platform administration is a separate process: see imboni.platform."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from imboni.adapters.storage import Storage
from imboni.ai.providers import Anthropic
from imboni.core.config import Settings, get_settings
from imboni.core.web import build_app
from imboni.modules.audit.router import router as audit_router
from imboni.modules.communication.router import agent_router as agent_messages_router
from imboni.modules.communication.router import router as communication_router
from imboni.modules.governance.router import router as governance_router
from imboni.modules.identity.router import router as identity_router
from imboni.modules.integrations.router import router as integrations_router
from imboni.modules.knowledge.router import router as knowledge_router
from imboni.modules.reporting.router import router as reporting_router
from imboni.modules.roles.router import router as roles_router
from imboni.modules.tasks.router import agent_router as agent_work_router
from imboni.modules.tasks.router import router as tasks_router
from imboni.modules.tenancy.router import router as tenancy_router
from imboni.modules.workforce.router import router as workforce_router

ROUTERS = (
    identity_router,
    tenancy_router,
    roles_router,
    workforce_router,
    tasks_router,
    agent_work_router,
    communication_router,
    agent_messages_router,
    knowledge_router,
    governance_router,
    reporting_router,
    integrations_router,
    audit_router,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def resources(app: FastAPI) -> AsyncIterator[None]:
        secret = config.supabase_secret_key.get_secret_value()
        ai_key = config.imboni_anthropic_api_key
        app.state.storage = Storage(config.supabase_url, secret)
        app.state.portraits = Storage(config.supabase_url, secret, bucket="portraits")
        app.state.anthropic = Anthropic(ai_key.get_secret_value() if ai_key else None)
        try:
            yield
        finally:
            await app.state.storage.close()
            await app.state.portraits.close()
            await app.state.anthropic.close()

    app = build_app(
        title="Imboni AI Workforce API",
        settings=config,
        database_url=config.database_url,
        origin=config.web_origin,
        resources=resources,
    )
    for router in ROUTERS:
        app.include_router(router)
    return app
