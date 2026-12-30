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
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.metering import (
    AIFailure,
    Work,
    set_aside,
    settle,
)


class MeaningSession(Protocol):
    """Opens short transactions. Nothing is held while the provider answers."""

    def open(self) -> AbstractAsyncContextManager[Scope]: ...

    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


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
    request_id, key = await set_aside(
        session,
        ai,
        work,
        user_id,
        provider,
        EMBEDDERS[provider].model,
        most,
        "The AI provider for search by meaning isn't connected or allowed.",
    )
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
