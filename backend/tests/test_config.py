"""
Tests for app.config: how settings are loaded, CORS from settings, and that the
scheduled job and Alembic keep working (or refusing) with only what they're given.
"""

import sys
from pathlib import Path

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine

import app.config as config
from app.config import DEFAULT_CORS_ORIGINS, Settings, get_settings
from app.database import Base
from app.main import app
from tests.isolated_process import BACKEND_DIR, REPO_ROOT
from tests.isolated_process import run_isolated as _run

SETTING_VARS = [
    "DATABASE_URL",
    "SECRET_KEY",
    "FOOTBALL_DATA_API_TOKEN",
    "ENV",
    "LAMBDA_FUNCTION_NAME",
    "CORS_ORIGINS",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "LOGIN_MAX_FAILURES",
    "LOGIN_WINDOW_MINUTES",
]


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """No setting comes from the real environment or the real backend/.env (it
    points at a file that doesn't exist), and the settings cache is cleared before
    and after, so other tests see the normal settings again."""
    for name in [*SETTING_VARS, "PYTHON_DOTENV_DISABLED"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "missing.env")
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


@pytest.fixture
def env_file(tmp_path, clean_env):
    """A throwaway .env that get_settings() reads instead of backend/.env."""
    path = tmp_path / ".env"
    path.write_text(
        "SECRET_KEY=from-file\n"
        "DATABASE_URL=sqlite:///from-file.db\n"
        "SUPABASE_URL=https://unknown-key.example\n"
    )
    clean_env.setattr(config, "ENV_FILE", path)
    return path


# --- .env loading -----------------------------------------------------------


def test_env_file_is_backend_dotenv_whatever_the_cwd():
    assert config.ENV_FILE == BACKEND_DIR / ".env"


def test_env_file_is_read(env_file):
    settings = get_settings()
    assert settings.secret_key == "from-file"
    assert settings.database_url == "sqlite:///from-file.db"


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "t", "yes", "y"])
def test_python_dotenv_disabled_skips_env_file(env_file, clean_env, value):
    assert env_file.exists()  # it would be read without the flag
    clean_env.setenv("PYTHON_DOTENV_DISABLED", value)
    settings = get_settings()
    assert settings.secret_key is None
    assert settings.database_url == "sqlite:///./soccer_tracker.db"


@pytest.mark.parametrize("value", ["0", "false", "no", ""])
def test_python_dotenv_disabled_falsy_values_still_read_env_file(env_file, clean_env, value):
    clean_env.setenv("PYTHON_DOTENV_DISABLED", value)
    assert get_settings().secret_key == "from-file"


def test_environment_variable_wins_over_env_file(env_file, clean_env):
    clean_env.setenv("SECRET_KEY", "from-environment")
    assert get_settings().secret_key == "from-environment"
    assert get_settings().database_url == "sqlite:///from-file.db"


def test_unknown_env_file_keys_are_ignored(env_file):
    settings = get_settings()  # SUPABASE_URL is in the file; must not raise
    assert not hasattr(settings, "supabase_url")


def test_get_settings_is_cached(clean_env):
    first = get_settings()
    assert first.secret_key is None  # the real backend/.env was not read
    assert get_settings() is first


# --- values -------------------------------------------------------------------


def test_defaults(clean_env):
    settings = Settings()
    assert settings.database_url == "sqlite:///./soccer_tracker.db"
    assert settings.secret_key is None
    assert settings.football_data_api_token is None
    assert settings.env == "local"
    assert settings.use_lambda_for_sync is False
    assert settings.lambda_function_name == "soccer-match-tracker-sync-worker"
    assert settings.cors_origins == DEFAULT_CORS_ORIGINS
    assert settings.access_token_expire_minutes == 60 * 24
    assert settings.login_max_failures == 5
    assert settings.login_window_minutes == 15


def test_login_limits_from_environment(clean_env):
    clean_env.setenv("LOGIN_MAX_FAILURES", "3")
    clean_env.setenv("LOGIN_WINDOW_MINUTES", "60")
    settings = Settings()
    assert (settings.login_max_failures, settings.login_window_minutes) == (3, 60)


@pytest.mark.parametrize(
    "fields",
    [
        {"login_max_failures": 0},
        {"login_window_minutes": 0},
        # Longer than the one day failed attempts are kept.
        {"login_window_minutes": 60 * 24 + 1},
    ],
)
def test_login_limits_out_of_range_are_refused(clean_env, fields):
    with pytest.raises(ValidationError):
        Settings(**fields)


@pytest.mark.parametrize(
    "env, expected",
    [("production", True), ("Production", True), ("local", False), ("development", False)],
)
def test_use_lambda_for_sync(clean_env, env, expected):
    clean_env.setenv("ENV", env)
    assert Settings().use_lambda_for_sync is expected


def test_cors_origins_from_environment_as_json_list(clean_env):
    clean_env.setenv("CORS_ORIGINS", '["https://a.example", "https://b.example"]')
    assert Settings().cors_origins == ["https://a.example", "https://b.example"]


def test_is_set_tells_configured_from_default(env_file, clean_env):
    assert get_settings().is_set("database_url")  # from the .env file
    get_settings.cache_clear()
    clean_env.setenv("PYTHON_DOTENV_DISABLED", "1")
    assert not get_settings().is_set("database_url")  # default only
    get_settings.cache_clear()
    clean_env.setenv("DATABASE_URL", "sqlite://")
    assert get_settings().is_set("database_url")  # from the environment
    get_settings.cache_clear()
    clean_env.setenv("DATABASE_URL", "")
    assert not get_settings().is_set("database_url")  # empty, like a missing CI secret


# --- CORS ---------------------------------------------------------------------


def _preflight(client: TestClient, origin: str):
    return client.options(
        "/matches",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
        },
    )


def test_cors_middleware_uses_settings_origins():
    cors = [m for m in app.user_middleware if m.cls is CORSMiddleware]
    assert len(cors) == 1
    assert cors[0].kwargs["allow_origins"] == get_settings().cors_origins


@pytest.mark.parametrize("origin", DEFAULT_CORS_ORIGINS)
def test_preflight_from_allowed_origin_is_answered(origin):
    response = _preflight(TestClient(app), origin)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "GET" in response.headers["access-control-allow-methods"]
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_preflight_from_unknown_origin_is_refused():
    response = _preflight(TestClient(app), "https://evil.example")
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_no_catch_all_options_route():
    """A non-preflight OPTIONS request reaches routing and finds no handler."""
    response = TestClient(app).options("/matches")
    assert response.status_code == 405


# --- processes that start with only some variables ------------------------------


def test_weekly_query_runs_with_only_database_url(tmp_path):
    """Mirrors .github/workflows/weekly-query.yml: run from the repo root with only
    DATABASE_URL set; no SECRET_KEY, no football token, no .env."""
    db_url = f"sqlite:///{tmp_path / 'weekly.db'}"
    Base.metadata.create_all(create_engine(db_url))

    result = _run(
        [sys.executable, "backend/app/scripts/weekly_query.py"], {"DATABASE_URL": db_url}, REPO_ROOT
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Total Matches Stored : 0" in result.stdout
    assert "Total Registered Users: 0" in result.stdout


def test_weekly_query_imports_with_only_database_url():
    result = _run(
        [sys.executable, "-c", "import app.scripts.weekly_query"],
        {"DATABASE_URL": "sqlite://"},
        BACKEND_DIR,
    )
    assert result.returncode == 0, result.stderr


def test_weekly_query_refuses_without_database_url():
    result = _run([sys.executable, "backend/app/scripts/weekly_query.py"], {}, REPO_ROOT)
    assert result.returncode == 1
    assert "Error: DATABASE_URL is not set (environment variable or backend/.env)." in result.stdout


@pytest.mark.parametrize(
    "args, cwd",
    [
        ([sys.executable, "backend/app/scripts/weekly_query.py"], REPO_ROOT),
        ([str(Path(sys.executable).parent / "alembic"), "current"], REPO_ROOT),
        ([sys.executable, "-c", "import app.main"], BACKEND_DIR),
    ],
    ids=["weekly_query", "alembic", "api"],
)
def test_empty_database_url_fails_clearly(args, cwd):
    """A set-but-empty DATABASE_URL (how a missing GitHub Actions secret arrives)
    stops at import with a clear message, never using the SQLite default."""
    result = _run(args, {"DATABASE_URL": "", "SECRET_KEY": "test-only"}, cwd)
    assert result.returncode != 0
    assert "DATABASE_URL is set but empty" in result.stderr


def test_security_still_fails_fast_without_secret_key():
    result = _run(
        [sys.executable, "-c", "import app.utils.security"],
        {"DATABASE_URL": "sqlite://"},
        BACKEND_DIR,
    )
    assert result.returncode != 0
    assert "SECRET_KEY is not set" in result.stderr


def test_alembic_refuses_without_database_url():
    """No DATABASE_URL and .env off: env.py must stop before connecting anywhere,
    instead of falling back to the local SQLite default."""
    alembic = Path(sys.executable).parent / "alembic"
    result = _run([str(alembic), "current"], {}, REPO_ROOT)
    assert result.returncode != 0
    assert "DATABASE_URL is not set" in result.stderr
