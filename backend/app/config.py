"""App settings, read from environment variables or from backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_ANALYSIS_FILE = REPO_ROOT / "shared" / "mock-analysis.json"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "mock" returns fixed AI results, so you can work without models or API keys.
    ai_mode: Literal["mock", "real"] = "mock"
    # False runs every analysis inside the request; True hands it to the job queue.
    async_jobs: bool = Field(default=False, validation_alias="ASYNC")
    database_url: str | None = None
    redis_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "claude-sonnet-4-6"
    result_ttl_seconds: int = Field(default=86400, validation_alias="RESULT_TTL_SECONDS")
    image_cache_ttl_seconds: int = Field(default=604800, validation_alias="IMAGE_CACHE_TTL_SECONDS")
    # Look the seller's CUI up in ANAF's public register (needs internet).
    anaf_check: bool = Field(default=True, validation_alias="ANAF_CHECK")
    anaf_timeout_seconds: float = Field(default=3.0, validation_alias="ANAF_TIMEOUT_SECONDS")
    anaf_cache_ttl_seconds: int = Field(default=86400, validation_alias="ANAF_CACHE_TTL_SECONDS")
    # Let the image check download from localhost and private networks. Only for local
    # testing (e.g. qa/pages in real mode); a public server must keep it off.
    allow_private_image_urls: bool = Field(
        default=False, validation_alias="ALLOW_PRIVATE_IMAGE_URLS"
    )
    # Rate limits (Redis-backed, with an in-memory fallback when Redis is down).
    rate_limit_enabled: bool = Field(default=True, validation_alias="RATE_LIMIT_ENABLED")
    analyze_rate_limit_anon: int = Field(default=20, validation_alias="ANALYZE_RATE_LIMIT_ANON")
    analyze_rate_limit_auth: int = Field(default=100, validation_alias="ANALYZE_RATE_LIMIT_AUTH")
    analyze_rate_limit_window_seconds: int = Field(
        default=3600, validation_alias="ANALYZE_RATE_LIMIT_WINDOW_SECONDS"
    )
    login_rate_limit_email: int = Field(default=5, validation_alias="LOGIN_RATE_LIMIT_EMAIL")
    login_rate_limit_ip: int = Field(default=5, validation_alias="LOGIN_RATE_LIMIT_IP")
    login_rate_limit_window_seconds: int = Field(
        default=900, validation_alias="LOGIN_RATE_LIMIT_WINDOW_SECONDS"
    )
    # Photo reuse across listings (docs/photo-reuse.md). Seller identities are stored only
    # as an HMAC keyed with this secret; set a long random value on any public server.
    seller_hash_secret: str | None = Field(default=None, validation_alias="SELLER_HASH_SECRET")
    # Stored photo fingerprints older than this are deleted and no longer matched.
    photo_reuse_retention_days: int = Field(
        default=90, validation_alias="PHOTO_REUSE_RETENTION_DAYS"
    )
    trust_proxy_headers: bool = Field(default=False, validation_alias="TRUST_PROXY_HEADERS")
    # Sign-in sessions (docs/accounts.md): a token lives this long and is renewed when used,
    # but at most once per SESSION_RENEW_AFTER_SECONDS to avoid a write on every request.
    session_ttl_days: int = Field(default=30, validation_alias="SESSION_TTL_DAYS")
    session_renew_after_seconds: int = Field(
        default=86400, validation_alias="SESSION_RENEW_AFTER_SECONDS"
    )
    session_cleanup_interval_seconds: int = Field(
        default=86400, validation_alias="SESSION_CLEANUP_INTERVAL_SECONDS"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
