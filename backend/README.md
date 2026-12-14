# Soccer Match Tracker - Backend

FastAPI backend for the Soccer Match Tracker application. How it works: [docs/CODEBASE.md](../docs/CODEBASE.md).

## Setup

From the repo root:

1. Create the virtualenv (it lives at the repo root, `venv/`) and install dependencies:
```bash
python -m venv venv
venv/bin/pip install -r backend/requirements-dev.txt
```

2. Create `backend/.env` from `backend/.env.example` and fill in the values (football-data.org token, local database URL, secret key):
```bash
cp backend/.env.example backend/.env
```

## Running the server

First check, without printing it, that `DATABASE_URL` in `backend/.env` doesn't point at Supabase (see [docs/backend/local_testing.md](../docs/backend/local_testing.md)). Then:
```bash
cd backend && ../venv/bin/uvicorn app.main:app --reload
```

The API is at `http://localhost:8000`.

## API endpoints

The full, always-current list is generated from the code. With the server running:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

What each route does: [docs/CODEBASE.md §3](../docs/CODEBASE.md#3-backend-application).

## Testing

From the repo root:
```bash
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/python -m pytest -q
```

The variables turn off `backend/.env` loading and use a throwaway database, so the tests never reach a real database or the football API. Don't run a bare `pytest`. More options: [docs/backend/local_testing.md](../docs/backend/local_testing.md) and [tests/README.md](tests/README.md).

Lint, formatting and types, as CI runs them (settings in `pyproject.toml`; `ruff check --fix .` and `ruff format .` fix what they can):
```bash
cd backend && ../venv/bin/ruff check . && ../venv/bin/ruff format --check . && ../venv/bin/mypy
```
