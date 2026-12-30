"""The only way to reach an AI provider. Knows how to ask; never decides who may ask."""

import logging
from collections.abc import Mapping
from typing import Self
from urllib.parse import urlsplit

from imboni.ai.anthropic import AnthropicAdapter
from imboni.ai.embedding import MeaningProvider, Role, Vectors, embed
from imboni.ai.google import GoogleAdapter
from imboni.ai.models import ProviderCode
from imboni.ai.openai import OpenAIAdapter
from imboni.ai.pictures import Picture, PictureProvider, draw
from imboni.ai.types import Adapter, ProviderError, Reply, Request
from imboni.core.config import Settings

log = logging.getLogger("imboni")

ADAPTERS: dict[ProviderCode, Adapter] = {
    "anthropic": AnthropicAdapter(),
    "openai": OpenAIAdapter(),
    "google": GoogleAdapter(),
}
NAMES: dict[ProviderCode, str] = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "google": "Google Gemini",
}


class Providers:
    """Holds the platform's own keys. A company's key is passed in for one call at a time."""

    def __init__(
        self, platform_keys: Mapping[ProviderCode, str | None], test_server: str | None = None
    ) -> None:
        if test_server and urlsplit(test_server).hostname not in ("127.0.0.1", "localhost"):
            raise RuntimeError("The stand-in for AI providers must run on this machine")
        self.platform_keys = {code: key for code, key in platform_keys.items() if key}
        self._test_server = test_server

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        keys = {
            "anthropic": settings.imboni_anthropic_api_key,
            "openai": settings.imboni_openai_api_key,
            "google": settings.imboni_google_api_key,
        }
        return cls(
            {code: key.get_secret_value() if (key := keys[code]) else None for code in ADAPTERS},
            settings.imboni_ai_test_server,
        )

    @property
    def simulated(self) -> bool:
        """Answers come from a stand-in, not from a real provider. Always shown to people."""
        return self._test_server is not None

    def _url(self, provider: ProviderCode) -> str:
        if self._test_server:
            return f"{self._test_server}/{provider}"
        return ADAPTERS[provider].default_url

    async def respond(self, provider: ProviderCode, key: str, request: Request) -> Reply:
        try:
            return await ADAPTERS[provider].respond(key, self._url(provider), request)
        except ProviderError as exc:
            # The cause can describe our account, so it goes to the log only.
            log.error("%s request failed (%s): %s", provider, exc.problem, exc.__cause__)
            raise

    async def embed(
        self, provider: MeaningProvider, key: str, texts: list[str], role: Role
    ) -> Vectors:
        try:
            return await embed(provider, key, self._url(provider), texts, role)
        except ProviderError as exc:
            log.error("%s indexing failed (%s): %s", provider, exc.problem, exc.__cause__)
            raise

    async def draw(self, provider: PictureProvider, key: str, prompt: str) -> Picture:
        try:
            return await draw(provider, key, self._url(provider), prompt)
        except ProviderError as exc:
            log.error("%s drawing failed (%s): %s", provider, exc.problem, exc.__cause__)
            raise

    async def check(self, provider: ProviderCode, key: str) -> None:
        await ADAPTERS[provider].check(key, self._url(provider))
