"""
Application settings, read once from environment variables and `backend/.env`.

Everything configurable goes through `Settings`. Code reads it with `get_settings()`;
routes take it as a dependency (`Depends(get_settings)`) so tests can override it.
"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# sync_db settings
DEFAULT_SYNC_START_DATE = "2025-12-30"
LOOKBACK_DAYS = 7

# Always `backend/.env`, whatever folder the process starts in (uvicorn runs from
# `backend/`, Alembic and the scheduled job from the repo root). It doesn't exist in
# the Lambda image, which gets its settings from environment variables only.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "https://matchesqueue.com",
    "https://www.matchesqueue.com",
    "https://main.d1hthutgtmryew.amplifyapp.com",
]


class Settings(BaseSettings):
    """Typed settings. Environment variables win over `.env`; names are case-insensitive."""

    # A bare `Settings()` reads no `.env`; `get_settings()` decides which file to use.
    model_config = SettingsConfigDict(env_file=None, env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./soccer_tracker.db"
    # Optional so that code which only needs the database (the scheduled job) can
    # import `app.database`/`app.models`. The code that uses them fails when unset:
    # `app.utils.security` at import, `FootballAPIClient` when constructed.
    secret_key: str | None = None
    football_data_api_token: str | None = None
    env: str = "local"
    lambda_function_name: str = "soccer-match-tracker-sync-worker"
    # From the environment, a JSON list: CORS_ORIGINS='["https://example.com"]'
    cors_origins: list[str] = DEFAULT_CORS_ORIGINS
    access_token_expire_minutes: int = 60 * 24  # 24 hours
    # Brute-force protection on POST /token (ADR-0008): this many failed sign-ins for one
    # email within the window, and further attempts get 429 until the oldest ages out.
    login_max_failures: int = Field(default=5, ge=1)
    # At most a day: failed attempts are deleted after one day, so a longer window
    # would count fewer failures than it says.
    login_window_minutes: int = Field(default=15, ge=1, le=60 * 24)

    @property
    def use_lambda_for_sync(self) -> bool:
        """In production, sync runs in the sync worker Lambda instead of the request."""
        return self.env.lower() == "production"

    def is_set(self, field: str) -> bool:
        """True if `field` has a non-empty value from the environment or `.env`,
        not its default. An empty value counts as unset."""
        return field in self.model_fields_set and bool(getattr(self, field))


def dotenv_disabled() -> bool:
    """`PYTHON_DOTENV_DISABLED` set to a truthy value turns `.env` loading off,
    with the same values python-dotenv accepts."""
    value = os.environ.get("PYTHON_DOTENV_DISABLED")
    return value is not None and value.casefold() in {"1", "true", "t", "yes", "y"}


@lru_cache
def get_settings() -> Settings:
    """The process-wide settings. Tests that change the environment call
    `get_settings.cache_clear()` (or override the dependency)."""
    return Settings(_env_file=None if dotenv_disabled() else ENV_FILE)
