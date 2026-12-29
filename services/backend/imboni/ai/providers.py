"""Connections to AI providers. The only code that talks to them.

One provider works today. OpenAI and Gemini adapters arrive with the AI engine,
together with routing and fallback between providers.
"""

import logging
from dataclasses import dataclass
from typing import Literal

import anthropic
from anthropic.types.anthropic_beta_param import AnthropicBetaParam
from pydantic import BaseModel, ValidationError

from imboni.core.errors import AppError

log = logging.getLogger("imboni")

ProviderCode = Literal["anthropic", "openai", "google"]
MODELS: dict[str, dict[str, str]] = {
    "anthropic": {
        "claude-opus-5-6": "Claude Opus 5.6",
        "claude-sonnet-5-6": "Claude Sonnet 5.6",
        "claude-haiku-5-5": "Claude Haiku 5.5",
    }
}
DEFAULT_MODEL = "claude-opus-5-6"
# These can hand a request they decline to another Claude model.
_WITH_FALLBACK = {"claude-opus-5-6", "claude-sonnet-5-6"}
_FALLBACK_BETA: list[AnthropicBetaParam] = ["server-side-fallback-2026-07-01"]
_MAX_TOKENS = 16_000

_UNAVAILABLE = AppError(
    503, "ai_unavailable", "The AI provider didn't answer. Nothing was saved. Try again."
)


@dataclass(frozen=True)
class Answer[T]:
    value: T
    model: str
    input_tokens: int
    output_tokens: int


class Anthropic:
    def __init__(self, api_key: str | None, base_url: str = "https://api.anthropic.com") -> None:
        # Both are always given, so the SDK never picks up credentials from the environment.
        self._client = (
            anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url, timeout=90, max_retries=1)
            if api_key
            else None
        )

    @property
    def ready(self) -> bool:
        return self._client is not None

    async def close(self) -> None:
        if self._client:
            await self._client.close()

    def require_ready(self) -> None:
        self._connected()

    def _connected(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            raise AppError(
                503,
                "ai_awaiting_credentials",
                "No AI provider is connected yet. The platform needs an Anthropic API key.",
            )
        return self._client

    async def write(
        self, *, model: str, system: str, prompt: str, effort: Literal["low", "medium", "high"]
    ) -> Answer[str]:
        client = self._connected()
        try:
            response = await client.beta.messages.create(
                model=model,
                max_tokens=_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": effort},
                betas=_FALLBACK_BETA if model in _WITH_FALLBACK else anthropic.omit,
                fallbacks="default" if model in _WITH_FALLBACK else anthropic.omit,
            )
        except anthropic.APIError as exc:
            raise _failure(exc) from exc
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        _check(response.stop_reason, bool(text))
        usage = response.usage
        return Answer(text, response.model, usage.input_tokens, usage.output_tokens)

    async def fill_in[T: BaseModel](
        self, shape: type[T], *, model: str, system: str, prompt: str
    ) -> Answer[T]:
        """Ask for an answer that fits a fixed shape."""
        client = self._connected()
        try:
            response = await client.beta.messages.parse(
                model=model,
                max_tokens=_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "medium"},
                output_format=shape,
                betas=_FALLBACK_BETA if model in _WITH_FALLBACK else anthropic.omit,
                fallbacks="default" if model in _WITH_FALLBACK else anthropic.omit,
            )
        except anthropic.APIError as exc:
            raise _failure(exc) from exc
        except (ValidationError, ValueError) as exc:
            log.warning("the AI provider's answer did not fit %s", shape.__name__)
            raise _UNAVAILABLE from exc
        value = response.parsed_output
        _check(response.stop_reason, value is not None)
        assert value is not None  # noqa: S101 - checked in the line above
        usage = response.usage
        return Answer(value, response.model, usage.input_tokens, usage.output_tokens)


def _check(stop_reason: str | None, has_answer: bool) -> None:
    if stop_reason == "refusal":
        raise AppError(422, "ai_declined", "The AI provider declined this request.")
    if stop_reason == "max_tokens":
        raise AppError(422, "ai_answer_too_long", "The answer was too long. Ask for less at once.")
    if stop_reason != "end_turn" or not has_answer:
        raise _UNAVAILABLE


def _failure(exc: anthropic.APIError) -> AppError:
    # The provider's own message can describe our account, so it goes to the log only.
    log.error("AI provider request failed: %s", exc)
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return AppError(
            503, "ai_credentials_rejected", "The AI provider rejected the platform's credentials."
        )
    if isinstance(exc, anthropic.RateLimitError):
        return AppError(503, "ai_busy", "The AI provider is busy. Try again in a minute.")
    return _UNAVAILABLE
