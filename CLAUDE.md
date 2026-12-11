# CLAUDE.md — rules for working in this repo

These rules are for any AI coding agent working here (Claude Code, GitHub Copilot, or another tool), not only Claude.

Soccer Matches ("Matches Queue") is a FastAPI + SQLAlchemy backend (`backend/`), a Next.js frontend (`frontend/`), Alembic migrations (`alembic/`), and a Postgres database on Supabase in production. [docs/CODEBASE.md](docs/CODEBASE.md) describes how it all works: read its headings, then the sections that touch your task, before making changes.

## Hard rules
1. **Never touch production data.** Production is the Supabase database. Don't point local dev, tests or scripts at it, and don't run `alembic upgrade`/`downgrade` or `python -m app.scripts.sync_db` against it. Only the owner runs anything against production. Watch out: all backend config is `Settings` in `backend/app/config.py`, and importing `app.database` (so almost anything under `backend/app`, and Alembic) reads `backend/.env` through `get_settings()` for every setting not set as an environment variable: the database URL, `SECRET_KEY`, the football API token, `ENV`. It finds that file by absolute path, so it doesn't matter which folder you run from. So any test or script you run starts with `PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only`, which makes `get_settings()` skip `backend/.env` entirely and uses a throwaway database (the test command under Commands does this). Tests use the test database in `backend/tests/conftest.py` (SQLite, or a local Postgres with `TEST_DATABASE_URL`) only through the `get_db` override in its fixtures, so a new test that uses `TestClient(app)` without those fixtures, run without those variables, would reach the configured database.
2. **Never print or commit secrets.** The secrets live in `backend/.env` and `frontend/.env.local`: `DATABASE_URL`, `SECRET_KEY`, `FOOTBALL_DATA_API_TOKEN`. To check config, print only key names or yes/no results (e.g. "`DATABASE_URL` points at Supabase: no"), never values. New settings go in `backend/.env.example` with a placeholder value. Git hooks scan every commit and push with gitleaks ([ADR-0005](docs/adr/0005-secret-scanning-with-gitleaks.md)): never bypass them with `--no-verify`. If one blocks, remove the value; for a false positive, follow [working_with_agents.md](docs/working_with_agents.md#secret-scanning) and say so in the PR.
3. **The football-data.org API is free-tier: 10 requests a minute.** Tests mock it (see `conftest.py`). Don't call the real API unless the owner approves a manual check.
4. **Don't deploy.** Merging to `main` deploys the frontend automatically (AWS Amplify). It also changes what the scheduled GitHub Actions workflow (`.github/workflows/weekly-query.yml`) runs against production twice a week: `backend/app/scripts/weekly_query.py`, what it imports (`config.py`, `database.py`, `models.py`), and the packages in `backend/requirements.txt`. Backend deploys go through the `Deploy backend` workflow (`.github/workflows/deploy-backend.yml`, [docs/hosting/github_actions_deploy.md](docs/hosting/github_actions_deploy.md)), which only the owner triggers and approves; the manual procedure ([docs/hosting/deploying_latest_backend_docker_container.md](docs/hosting/deploying_latest_backend_docker_container.md)) is the fallback, also the owner's. Agents never trigger, re-run or approve that workflow (`gh workflow run`, `gh run rerun`, the API), never change its GitHub environment, never run AWS CLI commands that change anything, and never `docker push`.
5. **Every per-user route requires the JWT** (`get_current_user`) and reads or writes only the current user's rows (`user_matches`). Checks happen on the server, not only by hiding things in the UI.
6. **Schema changes need an Alembic migration** in `alembic/versions/`, with a working `downgrade()`. The owner applies it to production.

## Commands
Run from the repo root (the main folder or a worktree) unless noted. The Python virtualenv is `venv/` at the root; in a worktree it's a link to the main folder's.
- Backend tests: `cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY=test-only ../venv/bin/python -m pytest -q` (one file: add `tests/test_main.py`). The variables turn off `backend/.env` loading entirely, so no real token or database can be used, and the command also works on a fresh clone.
- Backend tests against Postgres (production's database; CI runs both): start a throwaway server once with `docker run --rm -d --name test-postgres -p 5433:5432 -e POSTGRES_PASSWORD=postgres postgres:16`, then add `TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5433/postgres` to the test command. `conftest.py` refuses any host but `localhost`, `127.0.0.1` or `postgres` (and any query string), and uses its own database `test_<branch>` on that server (created if missing), so parallel worktrees don't drop each other's tables. Tests marked `postgres_only` are skipped on SQLite.
- Frontend lint: `cd frontend && npm run lint`. **It reports 4 errors already on `main`.** Don't add new ones; fixing those 4 is a separate task (#16). Until then CI runs lint without blocking.
- Frontend types: `cd frontend && npx tsc --noEmit`.
- Frontend build (CI runs it; worth running locally when a change touches build config or dependencies): `cd frontend && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run build`.
- Secret scan: `sh scripts/hooks/gitleaks.sh range origin/main..HEAD` (needs `brew install gitleaks`; prints only rule ID, file, line, commit and fingerprint, never values). The git hooks in `.githooks/` run the same script on every commit and push once `core.hooksPath` is set, which `scripts/worktree.sh new` does.
- CI: `.github/workflows/ci.yml` runs the backend tests (Python 3.13) and the frontend `npm ci`, `tsc`, lint and build (Node from `frontend/.nvmrc`) on every pull request and push to `main`. It needs no secrets. `gh pr checks <n>` shows the result. Both `backend` and `frontend` must pass before merging ([ADR-0003](docs/adr/0003-ci-required-before-merge.md)); GitHub enforces it once the owner has set up the ruleset ([how-to](docs/working_with_agents.md#ci-and-merging)). `gh api repos/{owner}/{repo}/rules/branches/main` (read-only) lists the active rules; `[]` means GitHub doesn't enforce them yet.
- Run locally: backend `cd backend && ../venv/bin/uvicorn app.main:app --reload` (port 8000; it uses `backend/.env` on purpose, so first check, without printing the value, that `DATABASE_URL` doesn't point at Supabase); frontend `cd frontend && npm run dev` (port 3000). More in [docs/backend/local_testing.md](docs/backend/local_testing.md).

## Every change
- Backend tests pass, `tsc` is clean, and lint has no new errors, locally and in CI on the PR.
- New backend logic gets pytest tests in `backend/tests/`. Mock the football API and use the existing fixtures.
- Update the docs **in the same change**: the affected sections of `docs/CODEBASE.md`, and the how-to docs under `docs/backend`, `docs/frontend` or `docs/hosting` if commands or setup changed.
- A significant or hard-to-reverse decision gets a new ADR in `docs/adr/` (copy `0000-template.md`).
- Add a line to `CHANGELOG.md`.
- Nothing is pushed unreviewed. Before every push, an independent review runs over the unreviewed commits, following `.claude/agents/reviewer.md`.

## Git workflow
- One branch per feature or fix, created from an up-to-date `origin/main`: `feature-<short-name>`, `fix-<short-name>` or `chore-<short-name>`.
- Each branch is worked on in its own git worktree (`scripts/worktree.sh new <branch>` creates `.claude/worktrees/<branch>`), never by switching branches in the main folder, which stays on `main`: several agent sessions may run at once ([ADR-0002](docs/adr/0002-parallel-sessions-in-worktrees.md)). Before every commit, check you're on your own branch in your own worktree. Only one session runs the dev servers (ports 8000 and 3000) at a time. How-to for the owner: [docs/working_with_agents.md](docs/working_with_agents.md).
- The `/implement` skill (`.claude/skills/implement/SKILL.md`) encodes this workflow: plan approval, review, PR, walkthrough. The `/ask` skill (`.claude/skills/ask/SKILL.md`) answers questions about the code without changing it.
- Small commits with conventional messages (`feat:`, `fix:`, `docs:`, `chore:`, `test:`). Never commit to `main`.
- Never force-push, rewrite history or merge. Merging is the owner's.

## Conventions
- Pydantic v2 schemas (`backend/app/schemas.py`) at the API boundary. SQLAlchemy models live in `backend/app/models.py`.
- Time-dependent code takes a `TimeProvider` (`backend/app/utils/time_provider.py`) so tests can control the clock.
- Frontend: TypeScript, App Router, Tailwind. API calls use `NEXT_PUBLIC_API_URL`.
