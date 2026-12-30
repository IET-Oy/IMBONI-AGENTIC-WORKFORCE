"""Settings for each process. A process is only given the credentials it needs."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class _Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class ApiSettings(_Settings):
    """Shared by the company API and the platform API."""

    supabase_url: str
    db_pool_size: int = 10

    @property
    def jwt_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"


class Settings(ApiSettings):
    database_url: str
    web_origin: str
    # Used for file storage only. Never sent to a browser.
    supabase_secret_key: SecretStr
    # Their own names, so a developer's personal key is never used by accident.
    imboni_anthropic_api_key: SecretStr | None = None
    imboni_openai_api_key: SecretStr | None = None
    imboni_google_api_key: SecretStr | None = None
    # Opens the provider keys that companies save. 32 random bytes in base64.
    imboni_encryption_key: SecretStr | None = None
    # For tests: a stand-in for every AI provider, on this machine only. Shown as simulated.
    imboni_ai_test_server: str | None = None
    # For tests: receives everything that workflows send outside. Shown as simulated.
    imboni_webhook_test_server: str | None = None


class PlatformSettings(ApiSettings):
    platform_database_url: str
    admin_origin: str


class WorkerSettings(_Settings):
    worker_database_url: str


class EngineSettings(Settings, WorkerSettings):
    """The engine finds work as the worker role and does it as the company API's role."""

    engine_workers: int = 4
    # The first wait before trying again after a temporary failure. Later ones are longer.
    engine_retry_seconds: float = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment


@lru_cache
def get_platform_settings() -> PlatformSettings:
    return PlatformSettings()  # type: ignore[call-arg]
