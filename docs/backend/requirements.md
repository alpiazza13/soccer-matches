# Backend requirements

Two files in `backend/`, both pinned (`name==version`, dependencies included), split by issue #15 ([ADR-0009](../adr/0009-backend-lint-types-and-split-requirements.md)):

| File | What it holds | Who installs it |
|---|---|---|
| `requirements.txt` | What the app needs to run: FastAPI, SQLAlchemy, psycopg2, pydantic-settings, pwdlib, PyJWT, requests, mangum, boto3, and their dependencies | the Lambda image (`backend/Dockerfile`), the scheduled job (`weekly-query.yml`), CI's `frontend` job (to generate the OpenAPI schema) |
| `requirements-dev.txt` | `-r requirements.txt` plus pytest and its plugins, httpx (FastAPI's `TestClient`), PyYAML (tests read workflow files), ruff, mypy and type stubs, uvicorn, alembic | your venv, CI's `backend` job, the Compose image (`backend/Dockerfile.dev`) |

## Set up or refresh the venv

From the repo root (the venv is `venv/`, shared by every worktree):
```
venv/bin/pip install -r backend/requirements-dev.txt
```
Run it again after pulling a change to either file. Installing never removes a package that left the files; that is harmless.

## Add a package

1. `venv/bin/pip install <name>`, then `venv/bin/pip show <name>` for its version and `Requires:`.
2. Something `app/` imports at run time → `requirements.txt`. A tool for tests, linting, the dev server or migrations → `requirements-dev.txt`. Add every new dependency it pulled in too, pinned, in the same file (or `requirements.txt` if the runtime already needs it).
3. Check that a fresh venv from the file has everything and nothing conflicts: `python3.13 -m venv /tmp/rq && /tmp/rq/bin/pip install -r backend/requirements-dev.txt && /tmp/rq/bin/pip check`, then run the tests with `/tmp/rq/bin/python`.
4. A runtime change: build the Lambda image locally (`docker build -t backend-check backend/`, **never push**) and import the app in it: `docker run --rm --entrypoint python -e PYTHON_DOTENV_DISABLED=1 -e DATABASE_URL=sqlite:// -e 'SECRET_KEY=test-only-not-a-secret-32-bytes!' backend-check -c "import app.main, app.scripts.sync_db"`.

A change to `requirements.txt` reaches production twice: with the next backend deploy, and on the scheduled job's next run after merge (it installs the file each time). Say so in the PR.

alembic is dev only: neither Lambda runs migrations. The owner runs them from the venv ([database.md](database.md#applying-a-migration-to-production)), and Compose's `migrate` service from the dev image.
