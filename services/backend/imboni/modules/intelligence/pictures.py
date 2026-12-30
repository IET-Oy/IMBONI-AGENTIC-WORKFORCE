"""Drawing pictures. Counted and limited like all AI use."""

import time
from typing import Literal

from imboni.ai.pictures import DRAWERS, Picture, PictureProvider, cost_micros, most_it_could_cost
from imboni.ai.types import Problem, ProviderError
from imboni.modules.entitlements import service as entitlements
from imboni.modules.intelligence.connections import AI, connections
from imboni.modules.intelligence.metering import AIFailure, Session, Work, set_aside, settle


async def draw(session: Session, ai: AI, work: Work, prompt: str) -> tuple[Picture, str]:
    """The picture and the model that drew it."""
    async with session.open() as ctx:
        found = await connections(ctx, ai.providers)
        await entitlements.require_ai_request(ctx)
        user_id = ctx.user_id
    # Without a usable one, setting money aside says what is missing.
    provider: PictureProvider = next((p for p in DRAWERS if found[p].usable), "openai")
    model = DRAWERS[provider].model
    request_id, key = await set_aside(
        session,
        ai,
        work,
        user_id,
        provider,
        model,
        most_it_could_cost(provider, prompt),
        "Portraits need OpenAI or Google. An administrator can connect one in AI settings.",
    )
    started = time.monotonic()
    picture: Picture | None = None
    usage = None
    problem: Problem | Literal["stopped"] = "stopped"
    unknown = True
    try:
        picture = await ai.providers.draw(provider, key, prompt)
        usage = picture.usage
        return picture, model
    except ProviderError as exc:
        problem, usage, unknown = exc.problem, exc.usage, exc.cost_unknown
        raise AIFailure(exc.problem) from exc
    finally:
        await settle(
            session,
            request_id,
            {
                "status": "succeeded" if picture else "failed",
                "served_model": model if picture else None,
                "input": usage and usage.input_tokens,
                "cached": None,
                "output": usage and usage.output_tokens,
                "cost": cost_micros(provider, usage) if usage else None if unknown else 0,
                "latency": round((time.monotonic() - started) * 1000),
                "error": None if picture else problem,
            },
        )
