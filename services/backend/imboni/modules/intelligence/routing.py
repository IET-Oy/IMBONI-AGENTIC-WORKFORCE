"""Chooses a model. Plain code with recorded reasons: no model has a say in it."""

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Literal

from imboni.ai.models import MODELS, Capability, ModelInfo, ProviderCode, most_it_could_cost
from imboni.ai.types import TIERS, Effort, Tier

Category = Literal["general", "writing", "summary", "analysis", "planning"]
Complexity = Literal["simple", "standard", "complex"]
FallbackRule = Literal["none", "same_provider", "any_provider"]

_TIER: dict[Complexity, Tier] = {
    "simple": "economy",
    "standard": "standard",
    "complex": "advanced",
}
_EFFORT: dict[Complexity, Effort] = {"simple": "low", "standard": "medium", "complex": "high"}


@dataclass(frozen=True)
class Need:
    # The model set in the profile. None: choose one that suits the work.
    model: str | None
    effort: Effort | None
    complexity: Complexity
    # Filled in from the request.
    characters: int = 0
    max_tokens: int = 0
    capabilities: frozenset[Capability] = frozenset({"structured_answers"})

    @property
    def effort_used(self) -> Effort:
        return self.effort or _EFFORT[self.complexity]


@dataclass(frozen=True)
class Choice:
    model: ModelInfo
    reason: str


@dataclass(frozen=True)
class Refused:
    """No model fits, and why."""

    code: Literal["ai_awaiting_credentials", "ai_model_not_allowed", "ai_budget_reached"]
    reason: str


@dataclass(frozen=True)
class Situation:
    usable: Collection[ProviderCode]
    fallback: FallbackRule
    max_tier: Tier
    money_left: int
    # Providers whose latest requests all failed.
    unhealthy: Collection[ProviderCode] = field(default=())
    # Models that already failed for this request.
    tried: Collection[str] = field(default=())


def judge_complexity(category: Category, text: str) -> Complexity:
    """Used when the person leaves the choice to the platform."""
    if category in ("analysis", "planning") or len(text) > 4000:
        return "complex"
    if category in ("summary", "writing") and len(text) < 600:
        return "simple"
    return "standard"


def choose(need: Need, now: Situation) -> Choice | Refused:
    wanted = MODELS.get(need.model) if need.model else None
    target = wanted.tier if wanted else _TIER[need.complexity]
    if not wanted and TIERS.index(target) > TIERS.index(now.max_tier):
        target = now.max_tier

    def distance(model: ModelInfo) -> tuple[bool, int, bool, float, str]:
        gap = TIERS.index(model.tier) - TIERS.index(target)
        # The nearest level. A better model wins a tie, then the lower price.
        return (
            model.provider in now.unhealthy,
            abs(gap),
            gap < 0,
            model.price.output,
            model.code,
        )

    candidates = [
        m
        for m in MODELS.values()
        if m.provider in now.usable
        and need.capabilities <= m.capabilities
        and need.characters // 2 + need.max_tokens <= m.context_tokens
    ]
    if not candidates:
        return Refused("ai_awaiting_credentials", "No allowed AI provider has a key.")
    order = sorted(candidates, key=distance)
    first = wanted if wanted else order[0]
    if wanted and wanted in order:
        order.remove(wanted)
        order.insert(0, wanted)
    if now.fallback == "none":
        order = [m for m in order if m.code == first.code]
    elif now.fallback == "same_provider":
        order = [m for m in order if m.provider == first.provider]
    if not order:
        return Refused(
            "ai_awaiting_credentials",
            f"{first.name} isn't available, and the company allows no replacement.",
        )

    allowed = [m for m in order if TIERS.index(m.tier) <= TIERS.index(now.max_tier)]
    if not allowed:
        return Refused("ai_model_not_allowed", "Your plan doesn't include this AI model.")
    fresh = [m for m in allowed if m.code not in now.tried]
    if not fresh:
        return Refused("ai_awaiting_credentials", "Every allowed AI model has been tried.")
    if first.code not in now.tried and first in fresh and now.fallback != "none" and wanted:
        # The chosen model stays first unless its provider is failing and another can do it.
        fresh.sort(key=lambda m: (m.provider in now.unhealthy, m.code != first.code))
    for model in fresh:
        if most_it_could_cost(model, need.characters, need.max_tokens) <= now.money_left:
            return Choice(model, _reason(model, wanted, need, now, fresh[0]))
    return Refused("ai_budget_reached", "Not enough is left of the AI budget for this request.")


def _reason(
    model: ModelInfo, wanted: ModelInfo | None, need: Need, now: Situation, first: ModelInfo
) -> str:
    if now.tried:
        return "Replacement: the model before it didn't answer"
    if model.code != first.code:
        return "A cheaper model, to stay within the budget"
    if wanted and model.code == wanted.code:
        return "Set in the profile"
    if wanted:
        return f"Replacement: {wanted.name} isn't available right now"
    return f"Suits {need.complexity} work"
