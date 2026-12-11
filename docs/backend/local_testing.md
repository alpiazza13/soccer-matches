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
- Per-user routes need a sign-in: create a user with `POST /users`, then click **Authorize** in `/docs` and enter that email (in the "username" box) and password. Swagger gets the token from `/token` for you.

### Check a route without your `.env`
For routes that don't need data (`/`, `/health`, `/docs`), you can skip `backend/.env` entirely: the same three variables as the tests give the server a throwaway in-memory database and no API token, so it can't reach Supabase. Use another port if 8000 is taken:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only ../venv/bin/uvicorn app.main:app --port 8001
curl http://127.0.0.1:8001/    # in another terminal
```
Routes that read the database fail here (the in-memory database has no tables), and it isn't meant for the frontend, which calls the backend at `NEXT_PUBLIC_API_URL` (port 8000 when developing locally).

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
