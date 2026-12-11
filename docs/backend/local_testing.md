# Testing the backend locally

Run these from the repo root (the main folder or a worktree). The virtualenv is `venv/` at the root.

## 1. Run the test suite
The tests use a throwaway SQLite database and mock the football API, so they never touch Supabase or use your API token:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only ../venv/bin/python -m pytest -q
```
- One file: add its path, e.g. `... -m pytest -q tests/test_user_logic.py`.
- One test: `... -m pytest -q "tests/test_main.py::TestRootEndpoint::test_root_endpoint"`.
- Verbose: replace `-q` with `-v`. Coverage: add `--cov=app`.

### Against Postgres
Production runs Postgres, and CI runs the suite on both. To do the same locally, start a throwaway Postgres in Docker (port 5433, so it can't clash with a Postgres already on 5432):
```
docker run --rm -d --name test-postgres -p 5433:5432 -e POSTGRES_PASSWORD=postgres postgres:16
```
then add `TEST_DATABASE_URL` to the usual command:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres ../venv/bin/python -m pytest -q
```
- The first line of the output says which database ran: `test database: Postgres, database test_<branch>`. The tests never use the database named in the URL: each branch gets its own, created if missing, because every run drops all its tables (see `docs/working_with_agents.md`).
- The host must be `localhost`, `127.0.0.1` or `postgres`; anything else (Supabase) is refused before connecting. So is a URL with a query string (`?host=…` would override the host) or a set `PGHOSTADDR`/`PGSERVICE`.
- Tests marked `@pytest.mark.postgres_only` run only here; on SQLite they show as skipped.
- `docker stop test-postgres` deletes the server and all its test databases (`--rm`).

Always keep the three variables at the start. Without them, a plain `pytest` reads `backend/.env` (through `get_settings()` in `app/config.py`), and any test that skips the fixtures would use the database configured there.

## 2. Run the server
The server uses `backend/.env` on purpose, but a `DATABASE_URL` already set in your shell (e.g. exported in `~/.zshrc`) overrides the file. First check both, without printing the value:
```
grep -ciE '^\s*(export\s+)?DATABASE_URL=.*supabase' backend/.env
[ -n "$DATABASE_URL" ] && echo "DATABASE_URL set in the shell: yes" || echo "DATABASE_URL set in the shell: no"
```
The first should print `0` and the second `no`. If the shell has one, run `unset DATABASE_URL` in that terminal first.

Then start it:
```
cd backend && ../venv/bin/uvicorn app.main:app --reload
```
- http://127.0.0.1:8000/docs lists every endpoint and lets you try them out (`/health`, `/matches`, `/users`, `/token`, the sync routes).
- Per-user routes need a sign-in: create a user with `POST /users` (password at least 12 characters), then click **Authorize** in `/docs` and enter that email (in the "username" box) and password. Swagger gets the token from `/token` for you.

### Check a route without your `.env`
For routes that don't need data (`/`, `/health`, `/docs`), you can skip `backend/.env` entirely: the same three variables as the tests give the server a throwaway in-memory database and no API token, so it can't reach Supabase. Use another port if 8000 is taken:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only ../venv/bin/uvicorn app.main:app --port 8001
curl http://127.0.0.1:8001/    # in another terminal
```
Routes that read the database fail here (the in-memory database has no tables), and it isn't meant for the frontend, which calls the backend at `NEXT_PUBLIC_API_URL` (port 8000 when developing locally).

### Run the whole app on a throwaway Postgres, without your `.env`
To click through the app (sign up, sync status, the refresh button) without touching the database in `backend/.env`, give the server the throwaway test Postgres from §1 instead. It starts with no matches. Ports 8000 and 3000 must be free (`lsof -nP -iTCP:8000 -sTCP:LISTEN`, same for 3000): another session may be running its servers.
```
docker exec test-postgres createdb -U postgres ui_check
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/ui_check venv/bin/alembic upgrade head   # from the repo root

# Terminal 1: backend
cd backend && PYTHON_DOTENV_DISABLED=1 ENV=local DATABASE_URL=postgresql://postgres:postgres@localhost:5433/ui_check SECRET_KEY=local-only ../venv/bin/uvicorn app.main:app --port 8000
# Terminal 2: frontend (frontend/.env.local points it at port 8000)
cd frontend && npm run dev
```
Open http://localhost:3000 and create an account (any email; this database is throwaway). Set data with `psql` on the container. For example, to see the sync warning under the refresh button (CODEBASE §9; the page re-checks the status every 30 seconds):
```
docker exec test-postgres psql -U postgres -d ui_check -c "INSERT INTO sync_metadata (sync_key, last_run_at, status, last_error) VALUES ('matches_sync', now(), 'PARTIAL', 'test');"
docker exec test-postgres psql -U postgres -d ui_check -c "UPDATE sync_metadata SET status='FAILED'"    # red; 'SUCCESS' hides it
```
Don't press **Refresh Data** here: with `.env` off there is no football API token, so the sync just records `FAILED`; with `FOOTBALL_DATA_API_TOKEN` set in your shell it would call the real API (CLAUDE.md rule 3). `ENV=local` in the backend command matters too: `.env` off doesn't stop variables exported in your shell, and with `ENV=production` the sync button would invoke the production sync Lambda instead. When you're done, stop both servers (Ctrl+C) and `docker exec test-postgres dropdb -U postgres ui_check`.

### Check CORS
With the server running (port 8000, or 8001 as above), send the preflight a browser sends before an authenticated request:
```
curl -si -X OPTIONS http://127.0.0.1:8000/matches -H 'Origin: http://localhost:3000' -H 'Access-Control-Request-Method: GET' | grep -i 'HTTP/\|allow-origin'
```
Expect `HTTP/1.1 200 OK` and `access-control-allow-origin: http://localhost:3000`. With `Origin: https://evil.example` instead, expect `400` and no `allow-origin` line. The allowed origins are the `cors_origins` setting (CODEBASE §12).

## 3. Run a sync with `sync_db`
`sync_db` writes to the database in `backend/.env` and calls the real football-data.org API with your token (free tier: 10 requests a minute). Point `backend/.env` at your local database first; running it against Supabase is for the owner only.
```
cd backend && ../venv/bin/python -m app.scripts.sync_db
```
Check the terminal output, then look at the data in TablePlus or with `psql`:
```
psql matches_db
# Inside the prompt, run: SELECT * FROM matches LIMIT 5;
# To exit: \q
```

## 4. Check scripts that read `backend/.env` from the repo root
Both use the database in `backend/.env` (check it isn't Supabase first, as in section 2) and only read from it.

The scheduled job's script, run the way GitHub Actions runs it:
```
venv/bin/python backend/app/scripts/weekly_query.py
```
Expect `--- WEEKLY DATABASE SUMMARY ---` and your local counts.

Alembic's current migration version:
```
venv/bin/alembic current
```
Expect a revision id. `DATABASE_URL is not set` means neither the shell nor `backend/.env` sets it. `Can't locate revision identified by '…'` means the database is stamped with a migration this repo no longer has (e.g. from before the history reset in commit 08b58cb); fixing that (`alembic stamp`) changes the database, so it's the owner's call.

## 5. See the match list's query plan
`app.scripts.explain_matches` fills a throwaway local Postgres database with made-up data and runs `EXPLAIN ANALYZE` on the first page of `GET /matches` (the route's own query, from `services/matches.py`), for `hide_done` false and true. It refuses any database not on `localhost`/`127.0.0.1` or not named `explain_*` (and, like the tests, a URL query string or a set `PGHOSTADDR`/`PGSERVICE`), because `seed` empties the tables. With the test Postgres from §1 running, from the repo root:
```
docker exec test-postgres psql -U postgres -c "CREATE DATABASE explain_scratch"
export PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/explain_scratch
venv/bin/alembic upgrade head                      # or an older revision, to see the plan before a migration
(cd backend && ../venv/bin/python -m app.scripts.explain_matches seed 200000)   # --users N, default 20
(cd backend && ../venv/bin/python -m app.scripts.explain_matches explain)       # --user-id N, default 1
docker exec test-postgres psql -U postgres -c "DROP DATABASE explain_scratch"
unset PYTHON_DOTENV_DISABLED DATABASE_URL
```
What to look for: `Seq Scan on matches` plus `Sort` means every match is read and sorted; `Index Scan Backward using ix_matches_utc_date` under `Limit` means only the first page is read. Compare `Execution Time` at different sizes: the first grows with the table, the second doesn't. To compare before and after a migration, `alembic upgrade <previous revision>`, seed and explain, then `alembic upgrade head` and explain again (the data stays). Example output from #10 is in PR #40.
