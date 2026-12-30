"""Draws pictures. Anthropic offers no such model, so this needs OpenAI or Google.

Prices are list prices, from the LiteLLM price list on 30 December 2026."""

import base64
import math
from dataclasses import dataclass
from typing import Literal

import httpx
import openai
from google.genai import errors, types

from imboni.ai.google import GoogleAdapter
from imboni.ai.google import problem_of as google_problem
from imboni.ai.openai import OpenAIAdapter
from imboni.ai.openai import problem_of as openai_problem
from imboni.ai.types import ProviderError, Usage

PictureProvider = Literal["openai", "google"]
_TIMEOUT = 150


@dataclass(frozen=True)
class Drawer:
    model: str
    # US dollars per million tokens.
    input: float
    output: float


# The first one that a company allows and has a key for is used.
DRAWERS: dict[PictureProvider, Drawer] = {
    "openai": Drawer("gpt-image-2.6-flare", 5, 30),
    "google": Drawer("gemini-nano-banana-3", 1.5, 30),
}
# More than a square picture of this size takes.
_MOST_OUTPUT = 8_000


@dataclass(frozen=True)
class Picture:
    content: bytes
    usage: Usage


def cost_micros(provider: PictureProvider, usage: Usage) -> int:
    drawer = DRAWERS[provider]
    return math.ceil(usage.input_tokens * drawer.input + usage.output_tokens * drawer.output)


def most_it_could_cost(provider: PictureProvider, prompt: str) -> int:
    return cost_micros(provider, Usage(len(prompt) // 2 + 500, _MOST_OUTPUT))


async def draw(provider: PictureProvider, key: str, url: str, prompt: str) -> Picture:
    return await (_openai if provider == "openai" else _google)(key, url, prompt)


async def _openai(key: str, url: str, prompt: str) -> Picture:
    async with OpenAIAdapter().client(key, url, _TIMEOUT) as client:
        try:
            answer = await client.images.generate(
                model=DRAWERS["openai"].model,
                prompt=prompt,
                size="1024x1024",
                quality="medium",
                output_format="webp",
                n=1,
            )
        except openai.APIError as exc:
            raise ProviderError(openai_problem(exc)) from exc
    used = answer.usage
    # Without a count, the most it could be is charged.
    usage = Usage(used.input_tokens, used.output_tokens) if used else Usage(2_000, _MOST_OUTPUT)
    content = answer.data[0].b64_json if answer.data else None
    if not content:
        raise ProviderError("unusable_answer", usage)
    return Picture(base64.b64decode(content), usage)


async def _google(key: str, url: str, prompt: str) -> Picture:
    async with GoogleAdapter().client(key, url, _TIMEOUT).aio as client:
        try:
            answer = await client.models.generate_content(
                model=DRAWERS["google"].model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio="1:1"),
                ),
            )
        except (errors.APIError, httpx.HTTPError) as exc:
            raise ProviderError(google_problem(exc)) from exc
    used = answer.usage_metadata or types.GenerateContentResponseUsageMetadata()
    usage = Usage(
        used.prompt_token_count or 0,
        (used.candidates_token_count or 0) + (used.thoughts_token_count or 0),
    )
    candidate = answer.candidates[0] if answer.candidates else None
    for part in (candidate and candidate.content and candidate.content.parts) or []:
        if part.inline_data and part.inline_data.data and not part.thought:
            return Picture(part.inline_data.data, usage)
    # No picture usually means that it didn't want to draw this.
    raise ProviderError("declined", usage)
