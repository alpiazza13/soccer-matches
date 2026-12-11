# ADR-0004: Backend configuration through one pydantic-settings class

- Status: accepted
- Date: 2026-12-10

## Context
Backend configuration was read in several places: `load_dotenv()` in `database.py` and `dependencies.py` (and its own copy in `alembic/env.py`), `os.getenv` in `config.py`, `utils/security.py`, `football_api.py` and the scripts, and CORS origins hardcoded in `main.py`. Tests changed it by patching module constants. Three things depend on how loading works and must not break silently:
- CLAUDE.md's test command turns `.env` off with `PYTHON_DOTENV_DISABLED=1` so no test can reach the real database or token.
- The scheduled GitHub Actions job imports `app.database`/`app.models` with only `DATABASE_URL` set.
- Alembic, run by the owner against production, must not quietly fall back to a local database when `DATABASE_URL` is forgotten.

## Decision
- All backend configuration is `Settings` in `backend/app/config.py` (pydantic-settings), read through a cached `get_settings()`. Routes that need it take `Depends(get_settings)`; values needed at import (CORS origins, `SECRET_KEY`, the engine URL) are read from `get_settings()` at import.
- Environment variables win over `backend/.env`, which is found by absolute path (not relative to the working folder) and ignored entirely when `PYTHON_DOTENV_DISABLED` is truthy, with python-dotenv's set of truthy values. Unknown `.env` keys are ignored.
- Secrets are optional in `Settings` and checked where they're used: `utils/security.py` still fails at import without `SECRET_KEY`; `FootballAPIClient` fails when constructed without a token.
- Code that must not run on the default SQLite URL (Alembic online migrations, the scheduled job) checks `Settings.is_set("database_url")`, i.e. that a non-empty value came from the environment or `.env`.
- A `DATABASE_URL` that is set but empty (how a missing GitHub Actions secret arrives) makes `database.py` raise at import. It deliberately doesn't fall back to the SQLite default, so an empty value can't make the API Lambda start on a local file.

## Alternatives considered
- Keep `load_dotenv()` plus `os.getenv`: no types or defaults in one place, and tests keep patching module constants.
- `env_file=".env"` in `model_config` (the usual pydantic-settings setup): relative to the working folder, so Alembic and the scheduled job (run from the repo root) would miss `backend/.env`, and `PYTHON_DOTENV_DISABLED` would be ignored.
- Leave `alembic/env.py` on its own `load_dotenv()`: one fewer change to the production migration path, but two copies of the loading rules. The owner chose to move it to settings with the explicit `DATABASE_URL` check.

## Consequences
- One table of settings and defaults (CODEBASE §12); a new setting is one field plus a placeholder in `backend/.env.example`.
- `.env` values are no longer copied into `os.environ`: code must read `get_settings()`, never `os.getenv`, or it won't see them.
- Settings read at import need a process restart (a Lambda cold start) to change; tests that change the environment must call `get_settings.cache_clear()`.
- `CORS_ORIGINS` from the environment is a JSON list and replaces the defaults; a malformed value fails at startup rather than widening CORS.
