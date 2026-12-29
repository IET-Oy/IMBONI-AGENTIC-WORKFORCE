"""The models this product knows, what they can do and what they cost.

Prices are list prices in US dollars per million tokens, so every cost is an estimate: the
provider's invoice decides. Anthropic: its published price table, 10 December 2026. OpenAI and
Google: the LiteLLM price list on 29 December 2026, which cites the providers' own pages.
"""

import math
from dataclasses import dataclass
from typing import Literal

from imboni.ai.types import Tier, Usage

ProviderCode = Literal["anthropic", "openai", "google"]
Capability = Literal["tools", "structured_answers", "effort", "temperature"]
_ALL: frozenset[Capability] = frozenset({"tools", "structured_answers", "effort"})


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float
    # Above this many input tokens, the whole request costs more.
    long_from: int | None = None
    long_input: float = 0
    long_output: float = 0


@dataclass(frozen=True)
class ModelInfo:
    code: str
    provider: ProviderCode
    name: str
    tier: Tier
    price: Price
    context_tokens: int = 1_000_000
    capabilities: frozenset[Capability] = _ALL


_LIST = (
    ModelInfo("claude-opus-5-6", "anthropic", "Claude Opus 5.6", "advanced", Price(4, 20, 0.2)),
    ModelInfo("claude-sonnet-5-6", "anthropic", "Claude Sonnet 5.6", "standard", Price(2, 10, 0.1)),
    ModelInfo(
        "claude-haiku-5-5",
        "anthropic",
        "Claude Haiku 5.5",
        "economy",
        # No published cache price here, so a cached token counts in full.
        Price(0.1, 0.5, 0.1, 100_000, 0.5, 2.5),
    ),
    ModelInfo(
        "gpt-6.3-astra",
        "openai",
        "GPT-6.3 Astra",
        "advanced",
        Price(8, 40, 0.4, 272_000, 16, 60),
        922_000,
    ),
    ModelInfo(
        "gpt-6.2-sol",
        "openai",
        "GPT-6.2 Sol",
        "standard",
        Price(2, 10, 0.1, 272_000, 4, 15),
        922_000,
    ),
    ModelInfo(
        "gpt-6-luna",
        "openai",
        "GPT-6 Luna",
        "economy",
        Price(0.1, 0.5, 0.01, 272_000, 0.2, 0.75),
        922_000,
    ),
    ModelInfo("gemini-4-carbon", "google", "Gemini 4 Carbon", "advanced", Price(4, 20, 0.2)),
    ModelInfo(
        "gemini-4-hydrogen", "google", "Gemini 4 Hydrogen", "standard", Price(1.5, 7.5, 0.075)
    ),
    ModelInfo(
        "gemini-3.5-flash-lite",
        "google",
        "Gemini 3.5 Flash-Lite",
        "economy",
        Price(0.3, 2.5, 0.03),
    ),
)
MODELS: dict[str, ModelInfo] = {model.code: model for model in _LIST}
DEFAULT_MODEL = "claude-opus-5-6"
# Writing to a cache costs a quarter more than ordinary input.
_CACHE_WRITE = 1.25


def cost_micros(model: ModelInfo, usage: Usage) -> int:
    """Millionths of a dollar, rounded up. One dollar per million tokens is one micro per token."""
    price = model.price
    total_input = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    long = price.long_from is not None and total_input > price.long_from
    per_input = price.long_input if long else price.input
    per_output = price.long_output if long else price.output
    per_read = price.cache_read * (per_input / price.input)
    return math.ceil(
        usage.input_tokens * per_input
        + usage.cache_write_tokens * per_input * _CACHE_WRITE
        + usage.cache_read_tokens * per_read
        + usage.output_tokens * per_output
    )


def most_it_could_cost(model: ModelInfo, characters: int, max_tokens: int) -> int:
    # Two characters a token is more tokens than almost any text really has.
    return cost_micros(model, Usage(0, max_tokens, cache_write_tokens=characters // 2 + 500))
