from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    app_name: str = "FastAPI Starter"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    secret_key: SecretStr = Field(min_length=32)
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    database_url: str = ""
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
