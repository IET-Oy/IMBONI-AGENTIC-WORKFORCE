from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from imboni.core.config import Settings, get_settings
from imboni.core.db import assert_restricted_role, create_pool
from imboni.core.errors import ErrorResponse, install_error_handlers
from imboni.core.security import TokenVerifier
from imboni.modules.audit.router import router as audit_router
from imboni.modules.identity.router import router as identity_router
from imboni.modules.tenancy.router import router as tenancy_router


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(config)
        await pool.open(wait=True, timeout=15)
        try:
            await assert_restricted_role(pool)
            app.state.settings = config
            app.state.pool = pool
            app.state.verifier = TokenVerifier(config.jwt_issuer)
            yield
        finally:
            await pool.close()

    app = FastAPI(
        title="Imboni AI Workforce API",
        version="0.1.0",
        lifespan=lifespan,
        responses={"4XX": {"model": ErrorResponse}, "5XX": {"model": ErrorResponse}},
    )
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.web_origin],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @app.get("/health", tags=["system"], operation_id="health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["system"], operation_id="ready")
    async def ready(request: Request) -> dict[str, str]:
        async with request.app.state.pool.connection(timeout=3) as conn:
            await conn.execute("select 1")
        return {"status": "ready"}

    for router in (identity_router, tenancy_router, audit_router):
        app.include_router(router)
    return app
