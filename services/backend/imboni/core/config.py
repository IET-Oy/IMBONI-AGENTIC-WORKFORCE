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
    # Its own name, so a developer's personal key is never used by accident.
    imboni_anthropic_api_key: SecretStr | None = None


class PlatformSettings(ApiSettings):
    platform_database_url: str
    admin_origin: str


class WorkerSettings(_Settings):
    worker_database_url: str


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment


@lru_cache
def get_platform_settings() -> PlatformSettings:
    return PlatformSettings()  # type: ignore[call-arg]
