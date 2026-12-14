# Tests

Unit and integration tests for the Soccer Match Tracker backend. They use a SQLite test database, or a local Postgres when `TEST_DATABASE_URL` is set (see `docs/backend/local_testing.md`), through the `get_db` override in `conftest.py`, and mock the football-data.org API.

## Running tests

From the `backend` folder, always with these three variables at the start. They turn off `backend/.env` loading and use a throwaway database, so no test can reach a real database or use the real API token:
```bash
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/python -m pytest -q
```

Add to the end of that command:
- One file: `tests/test_football_api.py`
- One test: `"tests/test_football_api.py::TestFootballAPIClient::test_get_matches_success"`
- Verbose output: `-v`
- Coverage: `--cov=app --cov-report=html`

## Test structure

What each file covers: [docs/CODEBASE.md §11](../../docs/CODEBASE.md#11-tests).

New tests use the fixtures in `conftest.py`. A test that builds its own `TestClient(app)` without them would use whatever database is configured.
