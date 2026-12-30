from fastapi import FastAPI, Request, Response

from imboni.core import logs
from imboni.core.config import PlatformSettings, get_platform_settings
from imboni.core.db import fetch_all
from imboni.core.web import build_app
from imboni.platform.billing_router import router as billing_router
from imboni.platform.router import router


def create_platform_app(settings: PlatformSettings | None = None) -> FastAPI:
    if settings is None:
        logs.set_up("platform_api")
    config = settings or get_platform_settings()
    app = build_app(
        title="Imboni platform administration API",
        service="platform_api",
        settings=config,
        database_url=config.platform_database_url,
        origin=config.admin_origin,
    )
    app.include_router(router)
    app.include_router(billing_router)

    @app.get("/status", tags=["system"], operation_id="status")
    async def status(request: Request, response: Response) -> dict[str, bool]:
        """For a watcher outside: 503 as soon as the engine or the background jobs stop."""
        async with request.app.state.pool.connection(timeout=3) as conn:
            found = await fetch_all(conn, "select * from app.services_alive()")
        alive = {row["name"]: row["alive"] for row in found}
        if not all(alive.values()):
            response.status_code = 503
        return alive

    return app
