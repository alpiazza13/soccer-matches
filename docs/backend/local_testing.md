# Testing the backend locally

Run these from the repo root (the main folder or a worktree). The virtualenv is `venv/` at the root.

## Run the whole app with Docker Compose
One command starts Postgres, the migrations, made-up data, the backend and the frontend ([`docker-compose.yml`](../../docker-compose.yml)). It needs Docker Desktop running, nothing else: no `venv/`, no `node_modules`, no `.env` files.
```
docker compose up --build        # from the repo root; Ctrl+C stops it (add -d to run it in the background)
```
Then open http://localhost:3000, create an account (any email and a password of at least 12 characters: the database is local and made-up) and the match list shows about 30 made-up matches.

| Service | What it does |
|---|---|
| `db` | `postgres:16`, on port **5434** of your Mac (5432 and 5433 are often taken: a Homebrew Postgres, the `test-postgres` container from §1). Its data lives in a Docker volume, so it survives restarts. A `test` database is created with it, for the tests below. |
| `migrate` | `alembic upgrade head`, then exits. |
| `seed` | `python -m app.scripts.seed_dev`, then exits: 2 competitions, 12 teams and 30 matches, all made-up (26 finished on the days before today, 4 scheduled after). It runs on every `up` and updates the same rows (through the sync's own upserts), so it never adds duplicates; the dates move with the day. It refuses any database but a Postgres on `localhost`, `127.0.0.1` or `db`. |
| `backend` | `uvicorn --reload` on port 8000, with `backend/app` mounted: edits reload it. |
| `frontend` | `next dev` on port 3000, with the source folders mounted: edits show up. |

**What it never uses.** Every setting is written in `docker-compose.yml`: a local `DATABASE_URL`, a dev-only `SECRET_KEY`, `ENV=local` (so **Refresh Data** never invokes the production sync Lambda) and `PYTHON_DOTENV_DISABLED=1`. The ports are published on `127.0.0.1` only, so nothing else on your network can reach the database (password `postgres`) or the API. `backend/.env` and `frontend/.env.local` are never mounted or sent to Docker, so the stack can't reach Supabase.

**Refresh Data.** With no football token, pressing it records a `FAILED` sync and calls nothing: a popup says "Failed to sync with Football API. Check server logs.", the button says "Retry in 5 min" (counting down) above the red "Last sync failed", and the backend log has `Sync failed` with `API token is required` (CODEBASE §3, §9). `FOOTBALL_DATA_API_TOKEN` is taken from your shell if set there: then the button calls the real API (free tier, 10 requests a minute; CLAUDE.md rule 3).

**Everyday commands** (from the repo root, or the worktree you started it in):
```
docker compose ps                       # what runs; migrate and seed show "exited (0)" when they worked
docker compose logs -f backend          # one service's output
docker compose exec db psql -U postgres -d matches     # SQL on the app's database
docker compose down                     # stop and remove the containers; the data stays
docker compose down -v                  # ... and delete the database: the next up starts empty and re-seeds
docker compose down -v --rmi local      # ... and this folder's images too (about 2 GB): before removing a worktree
docker compose up --build               # after a change to backend/requirements.txt or frontend/package-lock.json
```
A new top-level folder or config file in `frontend/` needs a line under the `frontend` service's `volumes:`, since only the source is mounted (all of `frontend/` would bring in `.env.local` and the Mac's `node_modules`). `tests/test_compose.py` fails until it has one (or is listed there as not needed).

**Check it like CI does** (the `compose` job, #51), after editing `docker-compose.yml`, a `Dockerfile.dev`, `backend/requirements*.txt` or `frontend/package-lock.json`. Neither command starts a container or takes a port, so it works while another folder runs the stack:
```
docker compose config --quiet           # no output and exit 0, or the error (e.g. depends on undefined service "sead")
docker compose build                    # the dev images; a package an image can't install fails here
docker compose down --rmi local         # afterwards: removes this folder's images (and stops its stack, if it runs one)
```
Leave out `--quiet` only to read the resolved file yourself: it prints every value, the football token from your shell included.

**Try the sign-in lockout** (#12, CODEBASE §3). In the browser: create an account, sign out, sign in with a wrong password 5 times ("Incorrect email or password"), then a 6th time, even with the right password: "Too many failed sign-in attempts. Try again in 15 minutes." Another email still signs in. With curl, which also shows the `Retry-After` header (seconds):
```
curl -si -X POST localhost:8000/token -d 'username=you@example.com&password=wrong' | grep -iE '^HTTP|^retry-after'
docker compose exec db psql -U postgres -d matches -c "SELECT email, ip, attempted_at FROM login_attempts"   # one row per failure
docker compose exec db psql -U postgres -d matches -c "DELETE FROM login_attempts"                            # unlock everyone
```

**Watch the icons in the database** (`user_icons`, CODEBASE §4). One line per account; the icon columns are empty when it has none. `fingerprint` is a short hash of the image, so a new upload shows up as a new value on the same line (overwritten in place), Reset Icon empties the line's icon columns, and Delete Account removes the line:
```
docker compose exec db psql -U postgres -d matches -c "SELECT u.id, u.email, i.updated_at, length(i.png) AS bytes, left(md5(i.png), 8) AS fingerprint FROM users u LEFT JOIN user_icons i ON i.user_id = u.id ORDER BY u.id"
docker compose exec db psql -U postgres -d matches -c "SELECT count(*) FROM user_icons"   # at most one per account
```
Add `-c '\watch 2'` after the first command's query to re-run it every 2 seconds while you click (Ctrl-C stops it). A database app (TablePlus, Postico, DBeaver) works too: host `localhost`, port `5434`, user and password `postgres`, database `matches`.

**Tests against it.** Use the usual test command with the Compose Postgres; the tests create and use their own `test_<branch>` database there, never `matches`:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5434/test ../venv/bin/python -m pytest -q
```

**One stack at a time.** The stack holds ports 5434, 8000 and 3000, the last two the same as the dev servers in §2, so only one worktree (or the main folder) runs it at a time ([working_with_agents.md](../working_with_agents.md#parallel-sessions)). Compose names each stack after its folder, so each worktree has its own containers and its own database volume, and a second one can't start:
```
Error response from daemon: ... Bind for 127.0.0.1:5434 failed: port is already allocated
```
`docker compose ls` shows which folder's stack runs (CONFIG FILES column); a plain dev server on 8000 or 3000 shows in `lsof -nP -iTCP:8000 -sTCP:LISTEN` instead. Stop the stack where it runs (if it's yours), then `docker compose down` in the folder that failed, to remove its unstarted containers, and `up` again there. Don't set `COMPOSE_PROJECT_NAME` (in your shell or a `.env` in the repo root): it would give every folder the same stack again. Each worktree's database volume and images (about 2 GB, named after the folder) stay until `docker compose down -v --rmi local`: run it there before `scripts/worktree.sh remove`. If you forget, `remove` warns and prints the command to run (`docker compose -p <folder> down -v --rmi local`, which works without the folder while the containers exist). `docker volume ls` (`<folder>_pgdata`) and `docker images` (`<folder>-backend`, `-migrate`, `-seed` and `-frontend`: the first three are built from `backend/Dockerfile.dev`, one per service: they share the Python base layers, but each has its own copy of the installed packages) list leftovers. In the folder, `docker compose down -v --rmi local` removes them any time; the `-p <folder>` form only finds them while the stack's containers exist, so once the folder is gone after a plain `down`, remove them by name with `docker rmi`, and a volume with `docker volume rm`.

## 1. Run the test suite
The tests use a throwaway SQLite database and mock the football API, so they never touch Supabase or use your API token:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/python -m pytest -q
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
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres ../venv/bin/python -m pytest -q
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
- http://127.0.0.1:8000/docs lists every endpoint and lets you try them out (`/health`, `/matches`, `/competitions`, `/users`, `/token`, the sync routes).
- Per-user routes need a sign-in: create a user with `POST /users` (password at least 12 characters), then click **Authorize** in `/docs` and enter that email (in the "username" box) and password. Swagger gets the token from `/token` for you.

### Check a route without your `.env`
For routes that don't need data (`/`, `/health`, `/docs`), you can skip `backend/.env` entirely: the same three variables as the tests give the server a throwaway in-memory database and no API token, so it can't reach Supabase. Use another port if 8000 is taken:
```
cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/uvicorn app.main:app --port 8001
curl http://127.0.0.1:8001/    # in another terminal
```
Routes that read the database fail here (the in-memory database has no tables), and it isn't meant for the frontend, which calls the backend at `NEXT_PUBLIC_API_URL` (port 8000 when developing locally).

### Run the whole app on a throwaway Postgres, without your `.env`
To click through the app (sign up, sync status, the refresh button) without touching the database in `backend/.env`, give the server the throwaway test Postgres from §1 instead. It starts with no matches. Ports 8000 and 3000 must be free (`lsof -nP -iTCP:8000 -sTCP:LISTEN`, same for 3000): another session may be running its servers.
```
docker exec test-postgres createdb -U postgres ui_check
PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/ui_check venv/bin/alembic upgrade head   # from the repo root

# Terminal 1: backend
cd backend && PYTHON_DOTENV_DISABLED=1 ENV=local DATABASE_URL=postgresql://postgres:postgres@localhost:5433/ui_check SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/uvicorn app.main:app --port 8000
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
`app.scripts.explain_matches` fills a throwaway local Postgres database with made-up data and runs `EXPLAIN ANALYZE` on `GET /matches` (the route's own query, from `services/matches.py`), for `hide_done` false and true: the first page and a Load More page whose cursor is the match halfway down the list, newest first and oldest first, and the first page of one competition (#54). It refuses any database not on `localhost`/`127.0.0.1` or not named `explain_*` (and, like the tests, a URL query string or a set `PGHOSTADDR`/`PGSERVICE`), because `seed` empties the tables. With the test Postgres from §1 running, from the repo root:
```
docker exec test-postgres psql -U postgres -c "CREATE DATABASE explain_scratch"
export PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/explain_scratch
venv/bin/alembic upgrade head                      # or an older revision, to see the plan before a migration
(cd backend && ../venv/bin/python -m app.scripts.explain_matches seed 200000)   # --users N, default 20
(cd backend && ../venv/bin/python -m app.scripts.explain_matches explain)       # --user-id N, default 1
docker exec test-postgres psql -U postgres -c "DROP DATABASE explain_scratch"
unset PYTHON_DOTENV_DISABLED DATABASE_URL
```
What to look for: `Seq Scan on matches` plus `Sort` means every match is read and sorted; `Index Scan Backward using ix_matches_utc_date` under `Limit` means only one page is read; on the Load More page, `Index Cond: (utc_date <= …)` under it means Postgres jumps straight to the cursor (#48); oldest first shows `Index Scan using ix_matches_utc_date` (forwards) and `Index Cond: (utc_date >= …)`, and the competition page `Rows Removed by Filter` for the other competitions' matches it read past. Compare `Execution Time` at different sizes: the first grows with the table, the second doesn't, and the Load More page should cost the same as the first page. To compare before and after a migration, `alembic upgrade <previous revision>`, seed and explain, then `alembic upgrade head` and explain again (the data stays). Example output from #10 is in PR #40.
