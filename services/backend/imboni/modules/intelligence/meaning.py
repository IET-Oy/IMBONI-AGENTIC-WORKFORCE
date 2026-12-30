"""Indexing text and questions for search by meaning. Counted and limited like all AI use."""

import time
from contextlib import AbstractAsyncContextManager
from typing import Literal, Protocol
from uuid import UUID

from imboni.ai.embedding import (
    EMBEDDERS,
    MeaningProvider,
    Role,
    Vectors,
    cost_micros,
    estimated_tokens,
)
from imboni.ai.types import Problem, ProviderError
from imboni.core.context import Scope
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.modules.intelligence.connections import AI, connections, key_of
from imboni.modules.intelligence.metering import (
    AIFailure,
    Work,
    money_left,
    require_not_paused,
    settle,
)


class MeaningSession(Protocol):
    """Opens short transactions. Nothing is held while the provider answers."""

    def open(self) -> AbstractAsyncContextManager[Scope]: ...

    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


async def _reserve(
    session: MeaningSession,
    ai: AI,
    work: Work,
    user_id: UUID,
    provider: MeaningProvider,
    most: int,
) -> tuple[UUID, str]:
    async with session.open() as scope:
        await scope.conn.execute(
            "select 1 from app.tenants where id = %s for update", (scope.tenant_id,)
        )
        await require_not_paused(scope)
        connection = (await connections(scope, ai.providers))[provider]
        if not connection.usable:
            raise AppError(
                503,
                "ai_awaiting_credentials",
                "The AI provider for search by meaning isn't connected or allowed.",
            )
        own, credit = await money_left(scope, work)
        if most > own:
            raise AppError(409, "ai_budget_reached", "The AI budget for this month is used.")
        if connection.key_source == "platform" and most > credit:
            raise AppError(
                409, "ai_credit_used", "This month's AI credit on your plan has been used."
            )
        row = await fetch_one(
            scope.conn,
            "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by,"
            " execution_id, agent_id, department_id, task_id, key_source, simulated,"
            " reserved_micros) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " returning id",
            (
                scope.tenant_id,
                work.purpose,
                provider,
                EMBEDDERS[provider].model,
                user_id,
                work.execution_id,
                work.agent_id,
                work.department_id,
                work.task_id,
                connection.key_source,
                ai.providers.simulated,
                most,
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        return row["id"], key_of(scope, ai, connection)


async def measure(
    session: MeaningSession,
    ai: AI,
    work: Work,
    user_id: UUID,
    provider: MeaningProvider,
    texts: list[str],
    role: Role,
) -> Vectors:
    # The provider counts tokens itself. Twice our estimate is a safe most.
    most = cost_micros(provider, estimated_tokens(texts) * 2)
    request_id, key = await _reserve(session, ai, work, user_id, provider, most)
    started = time.monotonic()
    found: Vectors | None = None
    problem: Problem | Literal["stopped"] = "stopped"
    unknown = True
    try:
        found = await ai.providers.embed(provider, key, texts, role)
        return found
    except ProviderError as exc:
        problem, unknown = exc.problem, exc.cost_unknown
        raise AIFailure(exc.problem) from exc
    finally:
        await settle(
            session,
            request_id,
            {
                "status": "succeeded" if found else "failed",
                "served_model": EMBEDDERS[provider].model if found else None,
                "input": found.tokens if found else None,
                "cached": None,
                "output": 0 if found else None,
                "cost": cost_micros(provider, found.tokens) if found else None if unknown else 0,
                "latency": round((time.monotonic() - started) * 1000),
                "error": None if found else problem,
            },
        )
