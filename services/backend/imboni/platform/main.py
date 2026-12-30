from fastapi import FastAPI

from imboni.core.config import PlatformSettings, get_platform_settings
from imboni.core.web import build_app
from imboni.platform.billing_router import router as billing_router
from imboni.platform.router import router


def create_platform_app(settings: PlatformSettings | None = None) -> FastAPI:
    config = settings or get_platform_settings()
    app = build_app(
        title="Imboni platform administration API",
        settings=config,
        database_url=config.platform_database_url,
        origin=config.admin_origin,
    )
    app.include_router(router)
    app.include_router(billing_router)
    return app
