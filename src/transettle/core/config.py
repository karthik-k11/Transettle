
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Transettle"
    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = (
        "postgresql+psycopg://transettle:change-me@localhost:5432/transettle"
    )
    auth_secret_key: SecretStr | None = None
    auth_access_token_minutes: int = Field(default=15, ge=1, le=60)
    monitoring_secret_key: SecretStr | None = None

    api_host: str = "127.0.0.1"
    api_port: int = 8000


@lru_cache
def get_settings() -> Settings:
    """Return a cached application settings instance."""
    return Settings()