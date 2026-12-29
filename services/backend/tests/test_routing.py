"""Which model is chosen, and why. Plain rules, so no database is needed."""

from dataclasses import replace
from uuid import uuid4

import pytest

from imboni.ai.models import MODELS, cost_micros
from imboni.ai.providers import Providers
from imboni.ai.types import Usage
from imboni.modules.intelligence.routing import Choice, Need, Situation, choose, judge_complexity
from imboni.modules.intelligence.vault import Vault
from tests.conftest import ENCRYPTION_KEY

EVERY = ("anthropic", "openai", "google")
NOW = Situation(EVERY, "any_provider", "advanced", 100_000_000)
NEED = Need(None, None, "standard", 4_000, 8_000)


def picked(need=NEED, now=NOW):
    found = choose(need, now)
    return found.model.code if isinstance(found, Choice) else found.code


@pytest.mark.parametrize(
    ("complexity", "tier"),
    [("simple", "economy"), ("standard", "standard"), ("complex", "advanced")],
)
def test_harder_work_gets_a_better_model(complexity, tier):
    assert MODELS[picked(replace(NEED, complexity=complexity))].tier == tier


def test_the_profiles_model_wins_until_its_provider_fails():
    need = replace(NEED, model="claude-opus-5-6")
    assert picked(need) == "claude-opus-5-6"
    failing = replace(NOW, unhealthy=("anthropic",))
    assert MODELS[picked(need, failing)].provider != "anthropic"
    assert picked(need, replace(failing, fallback="none")) == "claude-opus-5-6"
    same = replace(NOW, fallback="same_provider", tried=("claude-opus-5-6",))
    assert MODELS[picked(need, same)].provider == "anthropic"


def test_plan_budget_and_provider_limits():
    hard = replace(NEED, complexity="complex")
    assert MODELS[picked(hard, replace(NOW, max_tier="standard"))].tier == "standard"
    wanted = replace(NEED, model="claude-opus-5-6")
    only = replace(NOW, max_tier="economy", fallback="none")
    assert picked(wanted, only) == "ai_model_not_allowed"
    # With little money left, a cheaper model does it. With none, nothing does.
    assert MODELS[picked(hard, replace(NOW, money_left=30_000))].tier != "advanced"
    assert picked(hard, replace(NOW, money_left=10)) == "ai_budget_reached"
    assert picked(NEED, replace(NOW, usable=())) == "ai_awaiting_credentials"
    assert MODELS[picked(NEED, replace(NOW, usable=("google",)))].provider == "google"
    assert picked(replace(NEED, characters=9_000_000)) == "ai_awaiting_credentials"


def test_complexity_is_judged_by_plain_rules():
    assert judge_complexity("analysis", "") == "complex"
    assert judge_complexity("summary", "short") == "simple"
    assert judge_complexity("general", "short") == "standard"


def test_cost_estimates():
    opus, haiku = MODELS["claude-opus-5-6"], MODELS["claude-haiku-5-5"]
    assert cost_micros(opus, Usage(1000, 1000)) == 24_000
    assert cost_micros(opus, Usage(0, 0, cache_read_tokens=1000)) == 200
    assert cost_micros(haiku, Usage(200_000, 0)) == 100_000  # the higher price for long input


def test_a_stand_in_can_only_run_on_this_machine():
    with pytest.raises(RuntimeError):
        Providers({}, "https://example.com")


def test_a_saved_key_opens_only_for_its_company_and_provider():
    vault, tenant = Vault(ENCRYPTION_KEY), uuid4()
    sealed = vault.encrypt(tenant, "openai", "sk-secret")
    assert b"secret" not in sealed
    assert vault.decrypt(tenant, "openai", sealed) == "sk-secret"
    for other, provider in ((uuid4(), "openai"), (tenant, "google")):
        with pytest.raises(Exception):  # noqa: B017 - any failure will do
            vault.decrypt(other, provider, sealed)
