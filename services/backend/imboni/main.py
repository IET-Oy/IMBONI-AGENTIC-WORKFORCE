"""The company API. Platform administration is a separate process: see imboni.platform."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from imboni.adapters.payments import FlutterwavePayments
from imboni.adapters.scanner import Scanner
from imboni.adapters.storage import Storage
from imboni.ai.providers import Providers
from imboni.core import logs
from imboni.core.config import Settings, get_settings
from imboni.core.metering import RequestMeter
from imboni.core.web import build_app
from imboni.modules.audit.router import router as audit_router
from imboni.modules.billing.router import payments_router
from imboni.modules.billing.router import router as billing_router
from imboni.modules.centre.router import router as centre_router
from imboni.modules.communication.router import agent_router as agent_messages_router
from imboni.modules.communication.router import router as communication_router
from imboni.modules.coordination.router import router as coordination_router
from imboni.modules.daily.router import router as daily_router
from imboni.modules.daily.weekly_router import router as weekly_router
from imboni.modules.delivery.router import router as delivery_router
from imboni.modules.execution.router import router as execution_router
from imboni.modules.governance.router import router as governance_router
from imboni.modules.governance.router import rules_router as governance_rules_router
from imboni.modules.identity.router import router as identity_router
from imboni.modules.information.router import router as information_router
from imboni.modules.integrations.router import router as integrations_router
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.router import router as intelligence_router
from imboni.modules.intelligence.vault import Vault
from imboni.modules.knowledge.router import router as knowledge_router
from imboni.modules.knowledge.router import settings_router as knowledge_settings_router
from imboni.modules.notifications.router import router as notifications_router
from imboni.modules.performance.router import router as performance_router
from imboni.modules.records.router import router as records_router
from imboni.modules.reporting.router import router as reporting_router
from imboni.modules.roles.router import router as roles_router
from imboni.modules.scheduling.router import router as scheduling_router
from imboni.modules.tasks.router import agent_router as agent_work_router
from imboni.modules.tasks.router import project_router
from imboni.modules.tasks.router import router as tasks_router
from imboni.modules.tenancy.router import router as tenancy_router
from imboni.modules.workflows.router import router as workflows_router
from imboni.modules.workforce.router import router as workforce_router

ROUTERS = (
    identity_router,
    tenancy_router,
    roles_router,
    intelligence_router,
    execution_router,
    coordination_router,
    notifications_router,
    delivery_router,
    scheduling_router,
    workforce_router,
    records_router,
    tasks_router,
    agent_work_router,
    project_router,
    workflows_router,
    communication_router,
    agent_messages_router,
    knowledge_router,
    knowledge_settings_router,
    governance_router,
    governance_rules_router,
    daily_router,
    weekly_router,
    centre_router,
    information_router,
    reporting_router,
    performance_router,
    integrations_router,
    audit_router,
    billing_router,
    payments_router,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        logs.set_up("company_api")
    config = settings or get_settings()

    @asynccontextmanager
    async def resources(app: FastAPI) -> AsyncIterator[None]:
        secret = config.supabase_secret_key.get_secret_value()
        encryption = config.imboni_encryption_key
        app.state.storage = Storage(config.supabase_url, secret)
        app.state.portraits = Storage(config.supabase_url, secret, bucket="portraits")
        address = config.imboni_virus_scanner
        app.state.scanner = Scanner(address) if address else None
        vault = Vault(encryption.get_secret_value() if encryption else None)
        app.state.ai = AI(Providers.from_settings(config), vault)
        app.state.services = Services.from_settings(config, vault)
        key, word = config.imboni_flutterwave_key, config.imboni_flutterwave_webhook_hash
        app.state.payments = (
            FlutterwavePayments(
                key.get_secret_value(),
                word.get_secret_value(),
                config.imboni_flutterwave_test_server,
            )
            if key and word and key.get_secret_value() and word.get_secret_value()
            else None
        )
        app.state.meter = RequestMeter(app.state.pool)
        counting = asyncio.create_task(app.state.meter.run())
        try:
            yield
        finally:
            counting.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await counting
            await app.state.meter.hand_in()
            await app.state.storage.close()
            await app.state.portraits.close()

    app = build_app(
        title="Imboni AI Workforce API",
        service="company_api",
        settings=config,
        database_url=config.database_url,
        origin=config.web_origin,
        resources=resources,
    )
    for router in ROUTERS:
        app.include_router(router)
    return app
