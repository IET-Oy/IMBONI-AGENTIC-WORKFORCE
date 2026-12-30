"""Turns text into numbers that are close together when the meaning is close.

Anthropic offers no such model, so search by meaning needs OpenAI or Google. Prices are list
prices, from the LiteLLM price list on 30 December 2026."""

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
from imboni.ai.types import ProviderError

MeaningProvider = Literal["openai", "google"]
Role = Literal["document", "question"]
# What the database column holds. Both models can answer with exactly this many.
DIMENSIONS = 1536
MOST_AT_ONCE = 50


@dataclass(frozen=True)
class Embedder:
    model: str
    # US dollars per million tokens.
    price: float


EMBEDDERS: dict[MeaningProvider, Embedder] = {
    "openai": Embedder("text-embedding-3-small", 0.02),
    "google": Embedder("gemini-embedding-001", 0.15),
}


@dataclass(frozen=True)
class Vectors:
    values: list[list[float]]
    tokens: int


def estimated_tokens(texts: list[str]) -> int:
    return sum(len(text) // 3 + 1 for text in texts)


def cost_micros(provider: MeaningProvider, tokens: int) -> int:
    return math.ceil(tokens * EMBEDDERS[provider].price)


async def embed(
    provider: MeaningProvider, key: str, url: str, texts: list[str], role: Role
) -> Vectors:
    found = await (
        _openai(key, url, texts) if provider == "openai" else _google(key, url, texts, role)
    )
    if len(found.values) != len(texts) or any(len(v) != DIMENSIONS for v in found.values):
        raise ProviderError("unusable_answer")
    return found


async def _openai(key: str, url: str, texts: list[str]) -> Vectors:
    async with OpenAIAdapter().client(key, url, 60) as client:
        try:
            answer = await client.embeddings.create(
                model=EMBEDDERS["openai"].model,
                input=texts,
                dimensions=DIMENSIONS,
                encoding_format="float",
            )
        except openai.APIError as exc:
            raise ProviderError(openai_problem(exc)) from exc
    values = [item.embedding for item in sorted(answer.data, key=lambda item: item.index)]
    return Vectors(values, answer.usage.total_tokens)


async def _google(key: str, url: str, texts: list[str], role: Role) -> Vectors:
    async with GoogleAdapter().client(key, url, 60).aio as client:
        try:
            answer = await client.models.embed_content(
                model=EMBEDDERS["google"].model,
                contents=[types.Content(parts=[types.Part(text=t)]) for t in texts],
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT" if role == "document" else "RETRIEVAL_QUERY",
                    output_dimensionality=DIMENSIONS,
                ),
            )
        except (errors.APIError, httpx.HTTPError) as exc:
            raise ProviderError(google_problem(exc)) from exc
    # This service doesn't say how many tokens it counted.
    return Vectors(
        [list(item.values or []) for item in answer.embeddings or []], estimated_tokens(texts)
    )
