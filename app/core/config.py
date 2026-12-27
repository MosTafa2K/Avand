from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
PLACEHOLDER_MARKERS = ("replace", "change-me", "changeme", "test-secret")


class Settings(BaseSettings):
    app_name: str = "Avand"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    secret_key: SecretStr = Field(min_length=32)
    access_token_expire_minutes: int = Field(default=30, ge=1)
    refresh_token_expire_days: int = Field(default=7, ge=1)
    database_url: str = ""
    enable_docs: bool = True
    allowed_origins: list[str] = ["http://localhost:3000"]
    log_level: str = "INFO"
    db_pool_size: int = Field(default=20, ge=1)
    db_max_overflow: int = Field(default=20, ge=0)
    db_pool_timeout: int = Field(default=30, ge=1)
    db_pool_recycle: int = Field(default=1800, ge=0)
    redis_url: str = "redis://localhost:6379/0"
    cache_mode: Literal["off", "ttl", "invalidate"] = "off"
    cache_ttl_seconds: int = Field(default=60, ge=1)
    cache_invalidate_ttl_seconds: int = Field(default=0, ge=0)  # 0 = no expiry
    cache_single_flight: bool = True

    # Login / registration throttling
    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["redis", "memory"] = "redis"
    login_max_attempts: int = Field(default=5, ge=1)  # per IP + account
    login_max_attempts_per_ip: int = Field(default=30, ge=1)
    login_max_attempts_per_account: int = Field(default=100, ge=1)
    login_window_seconds: int = Field(default=900, ge=1)
    register_max_per_ip: int = Field(default=20, ge=1)
    register_window_seconds: int = Field(default=3600, ge=1)

    # Payments. "fake" is for development and tests only; "none" disables checkout.
    payment_provider: Literal["fake", "none"] = "fake"
    payment_webhook_secret: SecretStr = SecretStr("")
    payment_timeout_minutes: int = Field(default=15, ge=1)
    order_expiry_check_seconds: int = Field(default=60, ge=0)  # 0 = disabled

    metrics_token: SecretStr = SecretStr("")

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        enable_decoding=False,
    )

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @model_validator(mode="after")
    def check_production_safety(self):
        """Refuse to start with unsafe settings in production."""
        if not self.is_production:
            return self
        problems = []
        secret = self.secret_key.get_secret_value().lower()
        if any(marker in secret for marker in PLACEHOLDER_MARKERS):
            problems.append("SECRET_KEY is a placeholder value")
        if self.debug:
            problems.append("DEBUG must be false")
        if "*" in self.allowed_origins:
            problems.append("ALLOWED_ORIGINS must not contain '*'")
        if self.payment_provider == "fake":
            problems.append("PAYMENT_PROVIDER=fake is not allowed (use 'none' or a real gateway)")
        if len(self.metrics_token.get_secret_value()) < 16:
            problems.append("METRICS_TOKEN must be at least 16 characters")
        if not self.database_url:
            problems.append("DATABASE_URL is required")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
