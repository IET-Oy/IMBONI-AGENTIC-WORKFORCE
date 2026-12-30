"""The parts every HTTP process shares: pool, sign-in, errors, CORS and health checks."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from imboni.core.config import ApiSettings
from imboni.core.db import assert_restricted_role, create_pool
from imboni.core.errors import ErrorResponse, install_error_handlers
from imboni.core.guard import Guard, Limits
from imboni.core.monitoring import Monitor, Service
from imboni.core.security import TokenVerifier


def build_app(
    *,
    title: str,
    service: Service,
    settings: ApiSettings,
    database_url: str,
    origin: str,
    resources: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(database_url, settings.db_pool_size)
        await pool.open(wait=True, timeout=15)
        try:
            await assert_restricted_role(pool)
            app.state.settings = settings
            app.state.pool = pool
            app.state.verifier = TokenVerifier(settings.jwt_issuer)
            app.state.monitor = Monitor(service, pool)
            measuring = asyncio.create_task(app.state.monitor.run())
            try:
                async with resources(app) if resources else nullcontext():
                    yield
            finally:
                measuring.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await measuring
                await app.state.monitor.hand_in()
        finally:
            await pool.close()

    app = FastAPI(
        title=title,
        version="0.2.0",
        lifespan=lifespan,
        # The description of the API is in packages/contracts. A live server needs none.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        responses={"4XX": {"model": ErrorResponse}, "5XX": {"model": ErrorResponse}},
    )
    install_error_handlers(app)
    app.add_middleware(
        Guard,
        limits=Limits(
            each_sign_in=settings.rate_limit_sign_in,
            each_address=settings.rate_limit_address,
            refused=settings.rate_limit_refused,
            address_header=settings.client_address_header,
        ),
        monitor=lambda: getattr(app.state, "monitor", None),
    )
    # Added last, so it is outermost: a page may read refusals too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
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

    return app
