"""IncidentIQ API — Application Settings.

All settings are loaded from environment variables.
Never hardcode secrets here — use .env file for local development.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_ignore_empty=True,  # Ignore extra env vars (don't fail on unknown)
    )

    # -------------------------------------------------------------------------
    # Application
    # -------------------------------------------------------------------------
    APP_NAME: str = "IncidentIQ"
    APP_VERSION: str = "0.1.0"
    WORKER_HEALTH_PORT: int | None = Field(default=None, ge=1, le=65535)
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # -------------------------------------------------------------------------
    # Database
    # -------------------------------------------------------------------------
    DATABASE_URL: str = (
        "postgresql+psycopg2://incidentiq:changeme_local_dev_only@localhost:5434/incidentiq_dev"
    )
    DATABASE_ASYNC_URL: str = (
        "postgresql+asyncpg://incidentiq:changeme_local_dev_only@localhost:5434/incidentiq_dev"
    )

    # Connection pool settings
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30

    # -------------------------------------------------------------------------
    # JWT Authentication
    # -------------------------------------------------------------------------
    SECRET_KEY: str = "dev_secret_key_incidentiq_super_secret_for_local_development_only_12345"
    REFRESH_SECRET_KEY: str = (
        "dev_refresh_secret_key_incidentiq_super_secret_for_local_development_67890"
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    JWT_ALGORITHM: str = "HS256"

    # -------------------------------------------------------------------------
    # GitHub Integration
    # -------------------------------------------------------------------------
    GITHUB_APP_ID: str | None = None
    GITHUB_PRIVATE_KEY: str | None = None
    GITHUB_WEBHOOK_SECRET: str = ""
    ALERTMANAGER_TOKENS: dict[str, str] = {}  # Project UUID to receiver token
    NOTIFICATION_WORKER_ENABLED: bool = True
    GITHUB_CLIENT_ID: str | None = None
    GITHUB_CLIENT_SECRET: str | None = None
    GITHUB_CHECK_RUN_ENABLED: bool = True
    GITHUB_DRY_RUN: bool = True

    # -------------------------------------------------------------------------
    # LLM Provider
    # -------------------------------------------------------------------------
    LLM_PROVIDER: Literal["ollama", "openai"] = "ollama"

    # Ollama settings
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "mistral:7b"

    # OpenAI settings (optional)
    OPENAI_API_KEY: str | None = None
    OPENAI_MODEL: str = "gpt-4o-mini"

    # LLM generation parameters
    LLM_TEMPERATURE: float = 0.1
    LLM_MAX_TOKENS: int = 2048
    LLM_TIMEOUT_SECONDS: int = 240

    # -------------------------------------------------------------------------
    # Embedding Model
    # -------------------------------------------------------------------------
    EMBEDDING_PROVIDER: Literal["sentence_transformers", "ollama", "openai", "mock"] = "ollama"
    EMBEDDING_MODEL: str = "all-minilm"
    EMBEDDING_DIMENSION: int = 384

    # -------------------------------------------------------------------------
    # API Server
    # -------------------------------------------------------------------------
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_DEBUG: bool = False

    # CORS — semicolon-separated in env var, converted to list
    CORS_ORIGINS: str = "http://localhost:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS origins from comma-separated string."""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    # -------------------------------------------------------------------------
    # Rate Limiting
    # -------------------------------------------------------------------------
    RATE_LIMIT_RCA_PER_HOUR: int = 10
    RATE_LIMIT_API_PER_MINUTE: int = 60

    # -------------------------------------------------------------------------
    # Background Jobs
    # -------------------------------------------------------------------------
    JOB_ZOMBIE_TIMEOUT_SECONDS: int = 300

    # -------------------------------------------------------------------------
    # Vector Search
    # -------------------------------------------------------------------------
    VECTOR_SIMILARITY_THRESHOLD: float = 0.5
    VECTOR_RETRIEVAL_LIMIT: int = 20
    VECTOR_TOP_K: int = 5

    # -------------------------------------------------------------------------
    # SMTP & Email Notifications
    # -------------------------------------------------------------------------
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 1025
    SMTP_USER: str | None = None
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_TLS: bool = False
    SMTP_FROM: str = "alerts@incidentiq.local"
    NOTIFICATION_ENABLED: bool = True
    NOTIFICATION_DEFAULT_RECIPIENT: str = "oncall@incidentiq.local"
    NOTIFICATION_DRY_RUN: bool = False

    # -------------------------------------------------------------------------
    # Computed properties
    # -------------------------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT == "development"

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.ENVIRONMENT == "production":
            if "dev_secret_key" in self.SECRET_KEY or len(self.SECRET_KEY) < 32:
                raise ValueError(
                    "In production environment, SECRET_KEY must be a secure random key with at least 32 characters."
                )
            if (
                "dev_refresh_secret_key" in self.REFRESH_SECRET_KEY
                or len(self.REFRESH_SECRET_KEY) < 32
            ):
                raise ValueError(
                    "In production environment, REFRESH_SECRET_KEY must be a secure random key with at least 32 characters."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Get cached application settings.

    Using lru_cache ensures settings are only loaded once per process lifecycle.
    In tests, call get_settings.cache_clear() to reset between test cases.
    """
    return Settings()  # type: ignore[call-arg]


# Convenience alias for use in FastAPI dependencies
settings = get_settings()
