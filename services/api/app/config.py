"""Settings validation for Muse.

Every key in the repository ``.env.example`` maps to a field here. Local
development may run on SQLite with no vendor credentials (fixture mode).
Hosted environments must supply full TLS DSNs and distinct secrets, and a
production start in fixture mode is rejected (see docs/Deployment.md).
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_ONLY_SECRET = "local-dev-only-secret-change-me-0123456789"


class Settings(BaseSettings):
    # Root .env is canonical (Compose injects it); "../../.env" lets
    # `uv run` from services/api/ find the same file locally.
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_env: str = "local"
    app_slug: str = "muse"
    app_origin: str = "http://localhost:3000"
    log_level: str = "INFO"

    session_secret: str = ""
    session_ttl_minutes: int = Field(default=480, ge=1, le=10_080)

    postgres_db: str = "muse"
    postgres_user: str = "muse_owner"
    postgres_password: str = ""
    db_runtime_user: str = "muse_app"
    db_runtime_password: str = ""
    db_host: str = "db"
    db_port: int = Field(default=5432, ge=1, le=65_535)

    database_url: str = ""
    migration_database_url: str = ""

    redis_url: str = "redis://redis:6379/0"

    integration_mode: str = "fixture"  # fixture | sandbox | live
    connected_workspace_id: str = ""
    allow_external_writes: bool = False
    http_timeout_seconds: float = Field(default=15.0, gt=0, le=300)
    max_job_attempts: int = Field(default=4, ge=1, le=20)

    otel_exporter_otlp_endpoint: str = ""

    retrieval_mode: str = "lexical"  # lexical | hybrid | vector
    retrieval_top_k: int = Field(default=5, ge=1, le=100)
    knowledge_max_mb: int = Field(default=5, ge=1, le=1024)

    zendesk_subdomain: str = ""
    zendesk_oauth_token: str = ""
    zendesk_sync_minutes: int = Field(default=15, ge=1, le=1440)

    ai_drafts_enabled: bool = False
    openai_api_key: str = ""
    openai_model: str = ""
    embedding_model: str = ""
    embedding_dimensions: int | None = Field(default=None, ge=1, le=16_384)
    model_price_table_path: str = ""
    daily_model_budget_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    max_output_tokens: int = Field(default=600, ge=1, le=128_000)
    prompt_version: str = "pilot-v1"

    @field_validator("app_env")
    @classmethod
    def _check_app_env(cls, v: str) -> str:
        if v not in {"local", "test", "staging", "production"}:
            raise ValueError("APP_ENV must be one of local|test|staging|production")
        return v

    @field_validator("integration_mode")
    @classmethod
    def _check_mode(cls, v: str) -> str:
        if v not in {"fixture", "sandbox", "live"}:
            raise ValueError("INTEGRATION_MODE must be fixture|sandbox|live")
        return v

    @field_validator("embedding_dimensions", mode="before")
    @classmethod
    def _empty_dimensions(cls, v: object) -> object:
        # .env.example ships EMBEDDING_DIMENSIONS= (unset until a model is pinned).
        return None if v == "" else v

    @field_validator("retrieval_mode")
    @classmethod
    def _check_retrieval(cls, v: str) -> str:
        if v not in {"lexical", "hybrid", "vector"}:
            raise ValueError("RETRIEVAL_MODE must be lexical|hybrid|vector")
        return v

    @property
    def is_local_like(self) -> bool:
        return self.app_env in {"local", "test"}

    @property
    def effective_session_secret(self) -> str:
        if self.session_secret:
            return self.session_secret
        if self.is_local_like:
            return DEV_ONLY_SECRET
        return ""

    @model_validator(mode="after")
    def _validate_hosting(self) -> Settings:
        if self.app_env == "production" and self.integration_mode == "fixture":
            raise ValueError("production must not start in fixture mode")
        if not self.is_local_like:
            secret = self.session_secret
            if len(secret) < 32:
                raise ValueError("SESSION_SECRET must be set (>=32 chars) outside local/test")
            if secret == DEV_ONLY_SECRET:
                raise ValueError("SESSION_SECRET must not be the local dev secret")
            if not self.app_origin.startswith("https://"):
                raise ValueError("APP_ORIGIN must be https outside local/test")
        if self.integration_mode in {"sandbox", "live"} and not self.is_local_like:
            if not self.connected_workspace_id:
                raise ValueError("CONNECTED_WORKSPACE_ID is required in sandbox/live mode")
        return self

    def _postgres_dsn(self, user: str, password: str) -> str:
        return (
            f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}"
            f"@{self.db_host}:{self.db_port}/{self.postgres_db}"
        )

    @staticmethod
    def _normalize_postgres_url(url: str) -> str:
        """Hosted providers (Neon etc.) hand out bare postgresql:// DSNs.

        SQLAlchemy would pick the psycopg2 dialect for those; pin psycopg3.
        """
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def sqlalchemy_url(self) -> str:
        """Runtime DSN: explicit DATABASE_URL wins, else split vars, else SQLite."""
        if self.database_url:
            return self._normalize_postgres_url(self.database_url)
        if self.postgres_password and self.db_runtime_password:
            return self._postgres_dsn(self.db_runtime_user, self.db_runtime_password)
        return "sqlite:///./muse_dev.db"

    @property
    def migration_url(self) -> str:
        if self.migration_database_url:
            return self._normalize_postgres_url(self.migration_database_url)
        if self.postgres_password:
            return self._postgres_dsn(self.postgres_user, self.postgres_password)
        return self.sqlalchemy_url

    @property
    def paid_ai_enabled(self) -> bool:
        """Zero budget disables paid calls (docs/Integrations.md)."""
        return (
            self.ai_drafts_enabled
            and self.integration_mode != "fixture"
            and self.daily_model_budget_usd > 0
            and bool(self.openai_api_key)
            and bool(self.openai_model)
        )

    def missing_connected_config(self) -> list[str]:
        """Required keys for sandbox/live provider checks (never for fixture)."""
        missing: list[str] = []
        if self.integration_mode == "fixture":
            return missing
        if not self.connected_workspace_id:
            missing.append("CONNECTED_WORKSPACE_ID")
        if not self.zendesk_subdomain:
            missing.append("ZENDESK_SUBDOMAIN")
        if not self.zendesk_oauth_token:
            missing.append("ZENDESK_OAUTH_TOKEN")
        if self.ai_drafts_enabled:
            if not self.openai_api_key:
                missing.append("OPENAI_API_KEY")
            if not self.openai_model:
                missing.append("OPENAI_MODEL")
        return missing


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Re-exported for callers that prefer an explicit import.
__all__ = ["DEV_ONLY_SECRET", "Settings", "get_settings"]
