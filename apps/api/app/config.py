"""Application configuration validated via Pydantic Settings."""

from functools import lru_cache
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated server-side environment configuration."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    database_url: str = Field(default="sqlite+aiosqlite:///./sourcepilot.db")
    auth_mode: str = Field(default="supabase", pattern="^(supabase|local)$")
    supabase_url: str = ""
    supabase_publishable_key: str = ""

    # Scrapingdog configuration
    scrapingdog_api_key: str = Field(default="")
    scrapingdog_base_url: str = Field(default="https://api.scrapingdog.com")
    scrapingdog_default_country: str = Field(default="in")
    scrapingdog_default_domain: str = Field(default="google.co.in")
    scrapingdog_max_concurrency: int = Field(default=8, ge=1, le=50)
    scrapingdog_run_credit_budget: int = Field(default=1500, ge=1, le=10000)
    scrapingdog_daily_credit_budget: int = Field(default=15000, ge=1, le=100000)
    scrapingdog_request_timeout_s: float = Field(default=25.0, ge=2.0, le=120.0)

    # Gemini AI configuration
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.8-flash")

    # Security & Upload guards
    max_upload_bytes: int = Field(default=10 * 1024 * 1024)  # 10 MB
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")
    cors_origin_regex: str = Field(default="")
    redact_quotations_before_llm: bool = Field(default=True)
    solver_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
