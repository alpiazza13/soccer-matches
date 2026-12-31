# Soccer Matches Codebase Documentation

> This document describes the implementation currently present in the repository. It was written from the application source, configuration, migration, and test files. The `/docs` directory was intentionally excluded.

## 1. System overview

Soccer Matches is a small monorepo with two independently runnable applications:

- **Backend:** FastAPI on Python, SQLAlchemy ORM, Pydantic v2 schemas, JWT authentication, and a Football Data API synchronizer.
- **Frontend:** Next.js 16 App Router application written in TypeScript and React 19.
- **Database:** SQLAlchemy models support SQLite and PostgreSQL-style deployment. Alembic contains a baseline migration.
- **Deployment shape:** The backend can run under Uvicorn or as an AWS Lambda handler through Mangum. Match synchronization can run in-process locally or be delegated to AWS Lambda in production.

The core user experience is:

1. A user creates an account or signs in.
2. The frontend stores a bearer JWT in `localStorage`.
3. Authenticated requests retrieve matches from the backend.
4. Each user can mark matches as completed independently of other users.
5. Users can hide scores globally, or reveal an individual score temporarily.
6. A refresh action starts a match-data synchronization when the previous synchronization is not fresh.

### High-level data flow

```mermaid
flowchart LR
    UI[Next.js frontend] -->|Bearer JWT| API[FastAPI API]
    UI -->|POST sync + bearer JWT| API
    API --> DB[(SQL database)]
    API -->|Football API token| F[Football Data API]
    API -->|production only| L[AWS Lambda sync worker]
    L --> DB
    L --> F
```

## 2. Repository layout

### Root files

- `package.json` defines the monorepo package metadata and identifies `frontend` as the AWS Amplify app root.
- `docker-compose.yml` runs the app locally: `db` (`postgres:16` on host port 5434; every port is published on 127.0.0.1 only; a named volume, a healthcheck; `docker/postgres-init/01-create-test-db.sql` also creates a `test` database for `TEST_DATABASE_URL`), the one-off `migrate` (`alembic upgrade head`) and `seed` (`app.scripts.seed_dev`) services, `backend` (`backend/Dockerfile.dev`, `uvicorn --reload`, `backend/app` mounted) and `frontend` (`frontend/Dockerfile.dev`, `next dev`, the source folders mounted). Every setting is inline (`ENV=local`, `PYTHON_DOTENV_DISABLED=1`, a dev `SECRET_KEY`, the football token from the shell if set); `backend/.env` and `frontend/.env.local` are never mounted, and each `Dockerfile.dev.dockerignore` limits its build to the dependency files. It has no fixed project name, so each folder (worktree) gets its own stack and volume and a second running stack fails on the ports ([local_testing.md](backend/local_testing.md#run-the-whole-app-with-docker-compose), [working_with_agents.md](working_with_agents.md#parallel-sessions)).
- `alembic.ini` points Alembic at `alembic/` and contains a placeholder SQLAlchemy URL for offline migration configuration.
- `README.md` introduces the app and lists its tech stack in one place (CLAUDE.md's "Every change" keeps it in step when a technology is added, replaced or dropped).
- `CODEBASE.md` is this implementation reference.
- `.gitignore` excludes Python environments (its Python `lib/` rule has an exception for `frontend/lib/`), Node dependencies, build output, databases, environment files, caches, IDE artifacts, agent worktrees, and Claude Code's personal permission choices (`.claude/settings.local.json`).
- `.vscode/settings.json` adds `backend` to Python import paths and points the editor at `backend/venv/bin/python`.
- `.github/workflows/ci.yml` checks every pull request and push to `main`: backend lint, formatting and types (ruff, mypy) and tests on Python 3.13, and the frontend's `npm ci`, a check that `frontend/types/api.ts` matches the backend's OpenAPI schema (it regenerates the file and fails on any difference), `tsc`, lint (an error fails the job), the component tests (`npm test`) and production build; its `secrets` job scans the new commits (a pull request's commits that its base branch doesn't have, or the commits pushed to `main`) with `scripts/hooks/gitleaks.sh range`, using a pinned gitleaks release whose SHA-256 it checks before running it, and a checkout with the full history and no stored token; its `compose` job runs `docker compose config --quiet` (Compose accepts `docker-compose.yml`; `--quiet` never prints the resolved file) and `docker compose build` (both dev images, nothing started), checked out without a stored token. It uses no secrets. Its `backend`, `frontend`, `secrets` and `compose` jobs must pass before merging ([ADR-0003](adr/0003-ci-required-before-merge.md)), enforced by a repository ruleset on `main` that the owner sets up ([working_with_agents.md](working_with_agents.md#ci-and-merging)). `ci.yml` is also a reusable workflow (`workflow_call` with `backend_only`, which skips the `frontend` job; `secrets` and `compose` run only on pull requests and pushes, so they're skipped there too), so the deploy runs the same backend tests without a copy; its concurrency group includes the workflow name, so that call never waits behind the CI run on `main` for the same commit. `.github/workflows/deploy-backend.yml` deploys the backend to both Lambdas ([ADR-0006](adr/0006-backend-deploy-through-ci-with-oidc.md), [github_actions_deploy.md](hosting/github_actions_deploy.md)): manual trigger only, from `main`, behind the `production` environment's approval. It runs `ci.yml`'s backend job, then on an arm64 runner signs in to AWS with an OIDC role, builds `backend/` and pushes it tagged with the commit SHA, checks in ECR that it's a single image (not an index, which Lambda rejects), updates both Lambdas to that tag, compares their digests, calls `/health`, and only then moves `latest` to that image (so `latest`, which the manual fallback deploys, is always the last good deploy). With `image_tag` set it rolls back to that existing tag without testing or building (and moves `latest` back). Account-specific values are the environment's variables, plus the role ARN as a secret (the account ID is masked in the public logs). `.github/workflows/weekly-query.yml` is the scheduled job that runs `backend/app/scripts/weekly_query.py` against production, on Python 3.13 with `backend/requirements.txt` (runtime only), its actions pinned like `ci.yml`'s and its token read-only (`permissions: contents: read`).
- `.git-blame-ignore-revs` lists formatting-only commits (the backend's `ruff format`, #15); `git config blame.ignoreRevsFile .git-blame-ignore-revs` makes `git blame` skip them (GitHub's blame view does by itself).
- `CLAUDE.md` and `.claude/` hold the rules, skills and reviewer for AI coding agents (`.claude/settings.json` is shared; `.claude/settings.local.json` is personal and gitignored); `scripts/worktree.sh` creates and removes a git worktree per agent session ([working_with_agents.md](working_with_agents.md)) and sets `core.hooksPath`; `remove` warns, with the command to run, when the worktree's Docker Compose stack left containers, its volume or images behind (found by the `com.docker.compose.project` label; a stack whose containers were started from another folder is left alone; silent without Docker, and never changes the exit status).
- `scripts/gen-api-types.sh` (`npm run gen:api` in `frontend/`) generates `frontend/types/api.ts` from the backend's OpenAPI schema: it imports `app.main` with `.env` loading off, a throwaway SQLite URL and a dummy `SECRET_KEY` (no server, no database), writes `app.openapi()` to a temporary file, and runs `openapi-typescript` on it with `--default-non-nullable false` (a field with a default is required only if the schema says so; §5). Python is `$PYTHON`, else the repo's `venv/`, else `python3`.
- `.githooks/` (`pre-commit`, `commit-msg`, `pre-push`) runs `scripts/hooks/gitleaks.sh`, which scans staged changes, commit messages and commit ranges (changes, merge resolutions and messages) for secrets with gitleaks' default rules and prints only rule ID, file, line and fingerprint (`scripts/hooks/finding.tmpl`). Active once `core.hooksPath` is `.githooks`; CI's `secrets` job runs the same script on every pull request and push to `main`, for commits made without the hooks ([ADR-0005](adr/0005-secret-scanning-with-gitleaks.md), [working_with_agents.md](working_with_agents.md#secret-scanning)).

### Backend

- `backend/app/main.py` calls `configure_logging()` and creates the FastAPI application (an `ErrorBodiesFastAPI`): CORS, the validation-error handler, `/` and `/health`, the routers, and the Lambda `handler`.
- `backend/app/api/routes/` holds the HTTP routes by area, one `APIRouter` each: `users.py` (sign-up, login, profile, deletion, settings), `matches.py` (match list, completion toggle) and `sync.py` (sync trigger and status).
- `backend/app/api/openapi.py` defines `ErrorBodiesFastAPI`, whose OpenAPI schema documents every error body as `ErrorDetail` (§3, "Error bodies in the OpenAPI schema").
- `backend/app/api/deps.py` defines the dependency aliases the routes use: `DbSession` (a database session from `get_db`) and `CurrentUser` (the JWT-authenticated user from `get_current_user`).
- `backend/app/config.py` defines `Settings`, the one typed source of backend configuration (see §12), plus the sync constants `DEFAULT_SYNC_START_DATE` and `LOOKBACK_DAYS`.
- `backend/app/logging_config.py` defines `configure_logging()` (§12, Logging).
- `backend/app/database.py` creates the SQLAlchemy engine, the declarative base (`class Base(DeclarativeBase)`), session factory, and FastAPI database dependency.
- `backend/app/models.py` defines database tables and relationships.
- `backend/app/schemas.py` defines Pydantic request and response models.
- `backend/app/services/football_api.py` integrates with `api.football-data.org`.
- `backend/app/services/sync_service.py` manages synchronization freshness metadata.
- `backend/app/services/matches.py` builds the match list query (`matches_page_query`, a `select()`), shared by `GET /matches` and `explain_matches`.
- `backend/app/services/user_matches.py` sets a user's completion state for a match (`set_match_done`, an upsert).
- `backend/app/services/login_attempts.py` counts failed sign-ins per email for `POST /token`'s brute-force protection (§3, `login_attempts` in §4).
- `backend/app/scripts/sync_db.py` contains match synchronization, upserts, and the Lambda/CLI wrapper (`sync_data`, the sync Lambda's handler, which calls `configure_logging()`).
- `backend/app/scripts/explain_matches.py` seeds made-up data into a local `explain_*` Postgres database and runs `EXPLAIN ANALYZE` on the match list query (a local tool; how-to in `docs/backend/local_testing.md` §5).
- `backend/app/scripts/seed_dev.py` upserts 2 made-up competitions, 12 teams and 30 matches (dated from today, UTC: 26 finished before, 4 scheduled after; external ids from 990001/990101/99000001, far from football-data.org's) through the sync's own `upsert_*` functions, so re-runs update the same rows. It refuses any database but a Postgres on `localhost`, `127.0.0.1` or `db` (`check_local_postgres_url`). The Compose `seed` service runs it on every `up`.
- `backend/app/utils/security.py` implements password hashing (pwdlib: Argon2, plus bcrypt for older hashes) and JWT authentication (PyJWT).
- `backend/app/utils/local_postgres.py` defines `check_local_postgres_url()`, the one check that a URL can only reach a local Postgres (local host, no query string, `PGHOSTADDR`/`PGSERVICE` unset), used by the test suite and `explain_matches` before they empty tables.
- `backend/app/utils/time_provider.py` supplies injectable time abstractions used by the API client, `seed_dev` (`UtcDatetimeProvider`), `POST /token` (`get_utc_clock`, a dependency tests override) and tests.
- `backend/Dockerfile` builds an AWS Lambda-compatible Python 3.13 image.
- `backend/Dockerfile.dev` builds the Compose backend image (`python:3.13-slim` plus `requirements-dev.txt`, for uvicorn and alembic; the code is mounted at run time). `backend/Dockerfile.dev.dockerignore` sends only the two requirements files to Docker.
- `backend/requirements.txt` pins the runtime dependencies (the Lambda image and the scheduled job); `backend/requirements-dev.txt` adds tests, ruff, mypy, uvicorn and alembic ([requirements.md](backend/requirements.md), [ADR-0009](adr/0009-backend-lint-types-and-split-requirements.md)).
- `backend/pyproject.toml` holds the ruff and mypy settings only (not a package). ruff: line length 100, rules `E,W,F,I,UP,B,SIM,RUF`. mypy: `app/`, the pydantic plugin, `check_untyped_defs`. Both exclude `app/scripts/weekly_query.py`, which runs against production and is kept as it is.
- `backend/pytest.ini` configures pytest discovery and strict markers.

### Frontend

- `frontend/app/layout.tsx` defines the root layout, fonts, metadata, and `UserProvider`.
- The app ships no icon: the bundled head (`app/favicon.ico`, `icon.png`, `apple-icon.png`, #77) and its `scripts/gen-icons.mjs` were removed when users got their own icons (§9). So `/favicon.ico` is a `404`, and every page's HTML has one `<link rel="icon" href="/no-icon.png">` (`NO_ICON` in `lib/noIcon.ts`, set as `metadata.icons` in `app/layout.tsx`), a path that never existed: the browser shows its generic page icon until `TabIcon` adds the user's, and never falls back to `/favicon.ico`, which a browser may still have cached as the old head. There is no `frontend/public/` folder.
- `frontend/app/page.tsx` implements the authenticated match-list screen and unauthenticated login screen.
- `frontend/context/UserContext.tsx` owns the JWT and persisted score-visibility preference.
- `frontend/components/UserLogin.tsx` implements login and account creation forms.
- `frontend/components/MatchCard.tsx` renders one match and manages optimistic completion updates.
- `frontend/components/RefreshButton.tsx` starts synchronization and displays freshness information.
- `frontend/components/Select.tsx` is a native `<select>` with its own chevron, 10px in from the right border (the browser's arrow is hidden with `appearance-none`); the Sort and Competition dropdowns use it (#77).
- `frontend/types/api.ts` is generated (`npm run gen:api`, never edited by hand): `paths` (every route with its parameters, body and responses) and `components["schemas"]` (every Pydantic schema), from the backend's OpenAPI schema.
- `frontend/types/matches.ts` gives short names to the generated schemas the components use: `Match`, `Team`, `Competition`, `Score` and `SyncStatus`.
- `frontend/lib/api.ts` is the typed API client (§9).
- `frontend/app/globals.css` imports Tailwind CSS and establishes global colors and typography.
- `frontend/Dockerfile.dev` builds the Compose frontend image (`node:24-slim`, `npm ci` from the lockfile, so `node_modules` has Linux binaries; the source is mounted at run time). `frontend/Dockerfile.dev.dockerignore` sends only the package files to Docker.
- `frontend/.nvmrc` pins the Node major version (24) that CI uses; `frontend/package.json` also declares `engines.node >=20.9`, Next.js 16's minimum.
- `frontend/package.json`, `frontend/tsconfig.json`, `frontend/next.config.ts`, `frontend/eslint.config.mjs`, and `frontend/postcss.config.mjs` configure the Next.js, TypeScript, ESLint, and Tailwind toolchain.
- `frontend/vitest.config.mts` and `frontend/tests/` hold the component tests (§11). They aren't mounted into the Compose frontend container.

### Database migration

- `alembic/env.py` imports the backend metadata for autogeneration and, for online migrations, takes the database URL from `get_settings()`; it refuses to run if `DATABASE_URL` isn't set (see §10 item 5).
- `alembic/versions/c1fd413d454f_recreate_initial_schema_baseline.py` creates the initial tables and indexes.
- `alembic/versions/48b3ee4b29cf_advance_team_and_competition_id_sequences.py` (data only, Postgres only) sets `teams_id_seq` and `competitions_id_seq` to `max(id) + 1`, past the ids the sync inserted before #31; its downgrade changes nothing on purpose (moving them back would bring the collision back).

## 3. Backend application

### Application construction and middleware

`backend/app/main.py` creates a FastAPI app named `app` (an `ErrorBodiesFastAPI`, a `FastAPI` subclass from `app/api/openapi.py`; see "Error bodies in the OpenAPI schema" below) with title `Soccer Match Tracker API`, version `1.0.0`, and an empty lifespan context. It defines only `/` and `/health` itself and includes three routers from `backend/app/api/routes/`: `users`, `matches` and `sync`, each with one OpenAPI tag of the same name (the groups on `/docs`). It also creates `handler = Mangum(app)` for AWS Lambda/API Gateway integration.

Routes declare their dependencies with the aliases in `backend/app/api/deps.py`: `db: DbSession` for a database session and `current_user: CurrentUser` for authentication. Authentication is per route, not per router, because `POST /users`, `POST /token` and `GET /api/matches/sync/status` are public. Every route except `/` and `/health` has a Pydantic `response_model` (§5).

CORS allows the origins in the `cors_origins` setting (§12), read once when `main.py` is imported. By default:

- `http://localhost:3000`
- `https://matchesqueue.com`
- `https://www.matchesqueue.com`
- `https://main.d1hthutgtmryew.amplifyapp.com`

Credentials, all methods, and all headers are enabled. Starlette's `CORSMiddleware` answers browser preflight requests (`OPTIONS` with `Origin` and `Access-Control-Request-Method`) itself, before routing: `200` with the origin echoed for an allowed origin, `400` without CORS headers otherwise. There is no `OPTIONS` route, so a plain `OPTIONS` request without those headers gets `405`.

### Public and authenticated routes

| Method | Path | Authentication | Behavior |
|---|---|---:|---|
| `GET` | `/` | No | Returns API name, version, and `"docs": "/docs"`, the generated OpenAPI page that lists every route. |
| `GET` | `/health` | No | Returns `{ "status": "healthy" }`. |
| `GET` | `/matches` | Yes | Returns paginated matches with the current user’s `is_done` state, newest or oldest first, optionally for one competition, searched by team name, or between two dates. |
| `GET` | `/matches/count` | Yes | Returns `{ "count": n }`, how many matches `GET /matches` gives with the same filters over all its pages (#80). |
| `GET` | `/competitions` | Yes | Returns the stored competitions, by name (the match list's filter). |
| `POST` | `/users` | No | Validates and creates a user, returning a public user profile. |
| `POST` | `/token` | No | Accepts OAuth2 form fields `username` and `password`; `username` is treated as the email. `429` after too many failures for that email. |
| `POST` | `/api/matches/sync` | Yes | Requires a valid bearer JWT, then runs or dispatches a match synchronization unless data is fresh. |
| `GET` | `/api/matches/sync/status` | No | Returns the last synchronization time and freshness. |
| `GET` | `/users/me` | Yes | Returns the authenticated user. |
| `DELETE` | `/users/me` | Yes | Deletes the authenticated user and cascaded user-match rows and icon. |
| `PUT` | `/users/settings` | Yes | Updates the `hide_scores` preference. |
| `PUT` | `/users/me/icon` | Yes | Sets the user's own icon, replacing any earlier one. Body `{ "data_url": "data:image/png;base64,…" }`: a square PNG, 16–512 px a side, at most 100 KB (`413` over it, `422` for anything else, SVG included). Returns the profile. |
| `GET` | `/users/me/icon` | Yes | Returns `{ "data_url": … }`, the user's icon, or `404` if they have none. |
| `DELETE` | `/users/me/icon` | Yes | Removes the user's icon (none is fine too). Returns the profile. |
| `POST` | `/matches/{match_id}/status` | Yes | Creates or updates the current user’s completion state for a match. |

#### Match retrieval

`GET /matches` accepts:

- `hide_done`, default `false`
- `limit`, default `20`, from `1` to `100`
- `sort`, `date_desc` (default, newest first) or `date_asc` (oldest first) (#54; the `MatchSort` enum, §5)
- `competition_id`, a competition's `external_id` (e.g. `2021`), may be repeated to select several competitions: only matches in any selected competition come back. An unknown id is ignored; if none match, the result is `[]`, not `404`.
- `search`, at most 50 characters (#74): only matches whose home or away team's `name`, `short_name` or `tla` contains it, ignoring case (`ars` finds `Arsenal FC` and `ARS`; `hove` finds `Brighton & Hove Albion FC`). The route trims it, and an empty or blank one means no search. The 50 is checked before trimming, so 51 spaces is a `422` (`Invalid search: String should have at most 50 characters`). A NUL character is a `422` too (`Invalid search: must not contain NUL`): Postgres's driver refuses one, which would otherwise be a `500`. `%` and `_` are matched literally (`100%` finds only a team with `100%` in its name). It combines with every other parameter, so a Load More with a search continues the same search.
- `date_from` and `date_to` (#80), each optional: only matches with `date_from <= utc_date < date_to` (the start included, the end not). A value without a time zone is UTC; one with a time zone (`…Z`, `…-05:00`) is converted to UTC wall-clock time first, like the cursor. The frontend sends the start of the local "From" day and the start of the day after the local "To" day (§9). A range whose `date_from` isn't before `date_to` (backwards, or empty: the same instant, even written in two zones) is a `422` with `Invalid date range: date_from must be before date_to`; a malformed date is a `422` (`Invalid date_from: …`). They combine with every other parameter, so Load More stays inside the range.
- `before_utc_date` and `before_match_id` (with `date_desc`), or `after_utc_date` and `after_match_id` (with `date_asc`): the cursor for the next page, the `utc_date` and `external_id` of the last match of the previous page, sent together. Only matches strictly after it in the list's order come back: older ones newest first, newer ones oldest first. Without them, the first page.

Values outside those ranges, an unknown `sort`, or a malformed cursor, return `422` (e.g. `Invalid limit: Input should be greater than or equal to 1`); one cursor parameter without the other returns `422` with `Invalid cursor: send before_utc_date and before_match_id together` (or `after_…`), and a cursor that doesn't fit the order (`after_*` with `date_desc`, `before_*` with `date_asc`) returns `422` with `Invalid cursor: use before_* with sort=date_desc, after_* with sort=date_asc`. An old client that sends neither `sort` nor `after_*` gets exactly what it got before #54. A cursor (`before_utc_date` or `after_utc_date`) with a time zone (`…Z`, `…+01:00`) is converted to UTC wall-clock time first, because the column holds naive UTC and Postgres would otherwise compare it in the session's time zone; the API sends `utc_date` with `Z` (since #80; before, without a time zone), and the frontend sends it back as received. A date whose UTC time falls outside the years 1 to 9999 (`0001-01-01T00:00:00+05:00`) is a `422` (`Invalid before_utc_date: date out of range`, and the same for `date_from` and `date_to`), not a `500`.

There is no `offset` (removed in #48; an unknown query parameter is ignored, so an old client sending one gets the first page). Offset paging skipped a match: with `hide_done=true`, ticking a match makes the server's filtered list one shorter, so `offset + 20` started one match too late, once per tick. A cursor names a position in the list, so ticks, and matches added by a sync, shift nothing.

The query (`matches_page_query()` in `services/matches.py`, a `select()` the route runs with `db.execute()`; it needs no session, so `explain_matches` compiles the same statement) outer-joins `matches` to `user_matches` for the authenticated user. This preserves matches with no user-specific row and converts a missing completion value to `false`. Results are sorted by `utc_date` descending, then `external_id` descending (both ascending with `date_asc`), so matches that kick off at the same time keep one order across pages (sorted by `utc_date` alone, a page boundary among them could skip or repeat one). The cursor filter is `utc_date <= d AND (utc_date < d OR (utc_date = d AND external_id < e))`, or with `date_asc` the mirror image `utc_date >= d AND (utc_date > d OR (utc_date = d AND external_id > e))`; the first part is a plain range on the index. A single competition uses `competition_id = (SELECT id FROM competitions WHERE external_id = :c)`; multiple competitions use `competition_id IN (SELECT id FROM competitions WHERE external_id IN (:c1, :c2, …))`. Both are plain filters on the rows the index scan reads. The search is `home_team_id IN (t) OR away_team_id IN (t)`, where `t` is `SELECT id FROM teams WHERE lower(name) LIKE '%' || lower(:s) || '%' ESCAPE '/' OR …` for `short_name` and `tla` (SQLAlchemy's `icontains(…, autoescape=True)`, which escapes `%`, `_` and `/` in the text): a subquery, not a join, so it adds no rows and leaves the plan as it is, a filter on the rows the index scan reads. `teams` has a few hundred rows, so it needs no index of its own; a `pg_trgm` index is the option if it ever does. Case folding differs between the databases for letters outside A–Z: Postgres lowercases `É` (in production, `ATLÉTICO` finds `Atlético`), SQLite doesn't. Neither ignores accents: `atletico` doesn't find `Atlético` (that would take Postgres's `unaccent`). `external_id` is nullable in the model but always set in practice (the sync writes it, and `MatchSchema` already requires it as `match_id`, so a match without one would fail `GET /matches` anyway). On Postgres the plan reads `ix_matches_utc_date` backwards and stops after `limit` rows, looking each one up in `uq_user_matches_user_id_match_id`, instead of scanning and sorting every match (#10; before/after `EXPLAIN ANALYZE` in that PR). An Incremental Sort on top re-sorts only the matches that share a `utc_date`, so the tiebreaker doesn't make it read more. A Load More page starts with `Index Cond: (utc_date <= …)`: Postgres jumps to the cursor's place in the index instead of walking down to it, so every page costs the same. With 200,000 made-up matches (`explain_matches`, #48), the first page and a page halfway down each read 21 rows from the index, in under 0.1 ms; an offset of 100,000 would have read 100,000 rows to get there. Oldest first reads the same index forwards (`Index Scan using ix_matches_utc_date`, and `Index Cond: (utc_date >= …)` on a Load More page), at the same cost (#54). With `hide_done=true` it reads further down the index for each done match it skips, and with `competition_id` or `search` for each other competition's or team's match: with 200,000 matches spread over 5 competitions, a competition's first page read 112 rows (91 removed by the filter), in under 0.1 ms. A rare competition (the Euros, the World Cup), or a search for one team (about 40 matches a season in a few thousand), reads more, up to the whole table when it has fewer than 20 matches; at production's size (a few thousand matches) that's still a small scan, and an index on `(competition_id, utc_date)` would fix it if it ever matters. Because a user has at most one row per match, the join never repeats a match.

The filters (`hide_done`, repeated `competition_id`, `search`, `date_from`, `date_to`) are one FastAPI dependency in `routes/matches.py` (`match_filters()`, which checks the NUL and the date range and trims `search`), and one query helper in `services/matches.py` (`_filtered()`), shared with `GET /matches/count`, so the list and the count always apply the same filters. The dates are `Match.utc_date >= date_from` and `Match.utc_date < date_to`, a plain range on `ix_matches_utc_date` the planner combines with the cursor's.

`GET /matches/count` (#80) takes those filters (no `limit`, `sort` or cursor) and returns `MatchCountResponse`, `{ "count": 347 }`: `matches_count_query()`, a `SELECT count(matches.id)` over the same outer join and filters, so `hide_done` counts with the current user's own `is_done` (another user's ticks change nothing). It requires the JWT, and refuses what the list refuses (`422`). A database error is logged with its traceback (`Counting matches in the database failed`) and answered `500` `{"detail": "Internal server error"}`, as `GET /matches` does (`Reading matches from the database failed`). It reads every match the filters keep rather than one page; at production's size (a few thousand matches) that's a small scan. The frontend asks for it with each first page, for its "Showing 20 of 347 matches" line (§9).

When `hide_done=true`, rows whose user-specific `is_done` value is `true` are filtered out. The current implementation requires a JWT even though older test comments mention guest access.

`GET /competitions` (#54) returns every row of `competitions` as `CompetitionSchema` (`external_id`, `name`, `code`), ordered by `name` then `external_id`. The sync creates the rows, so these are the competitions it has stored, matches or not. It requires the JWT like the match list, although nothing in it is per user. The frontend fills its competition filter from it (§9).

#### Account creation and login

`POST /users` accepts an email and a password of at least 12 characters (`422` otherwise). Email validation is performed by `EmailStr`; duplicate emails return `400`. Passwords are Argon2-hashed before insertion (§8) and are never included in the response. The account's `created_at` is set to the current UTC time (`get_utc_clock`, so tests fix it) and isn't returned either (#73).

`POST /token` uses `OAuth2PasswordRequestForm`, so clients must submit URL-encoded `username` and `password` fields. The user is looked up by email, the password is verified, and a bearer JWT whose subject is the user's id is returned. It doesn't check the password's length, so accounts created before the 12-character minimum (#11) still sign in. If the stored hash is an old bcrypt hash, or Argon2 with other settings, a successful login replaces it with a current Argon2 hash and commits (`verify_and_update`), so hashes move to Argon2 as people sign in. Invalid credentials return `401` with a `WWW-Authenticate: Bearer` header. A username longer than 254 characters (the longest valid email) gets that `401` straight away.

**Brute-force protection** (#12, [ADR-0008](adr/0008-login-attempts-in-postgres.md); `services/login_attempts.py`). Failed sign-ins are counted per email exactly as typed, in the `login_attempts` table (§4), so every Lambda instance sees the same count and cold starts don't reset it. Before the password is checked, the route:

1. Writes this attempt's row (email, IP from `request.client.host`, which Mangum fills from API Gateway's `sourceIp`; time from `get_utc_clock`) and commits.
2. Counts the email's other rows newer than `login_window_minutes` (default 15). If there are `login_max_failures` (default 5) or more, it deletes its own row again and returns `429` with `Retry-After` (seconds until the oldest failure that counts ages out, at least 1) and `{"detail": "Too many failed sign-in attempts. Try again in 13 minutes."}` (minutes rounded up; "1 minute"). The correct password is refused too. A refused attempt isn't stored, so it doesn't extend the block.
3. Otherwise checks the password. On failure the row stays as the failure, and rows older than a day are deleted (no cron job). On success all of the email's rows are deleted, in the same commit as a rehash.

Writing the row first makes concurrent attempts count against each other: of 20 guesses sent at once, the k-th to commit sees at least k − 1 others, so at most 5 reach the password check. Example: failures at 10:00, 10:02, 10:03, 10:05 and 10:06 block the email until 10:15; a request at 10:07 gets `Retry-After: 480` and "Try again in 8 minutes." Unknown emails are counted the same way, so a `429` doesn't show whether an account exists. The email isn't lowercased: sign-up keeps the case before the `@` and login matches exactly, so `Bob@x.com` and `bob@x.com` can be two accounts, and a shared count would let one clear the other's failures by signing in (ADR-0008); a case variant matches no account and never reaches a password check. Not limited per IP. Trade-off (ADR-0008): anyone who knows an email can keep it locked by sending 5 wrong passwords every 15 minutes. A `500` during the password check (`HashGenerationError`) leaves its row, so it counts as a failure. The browser can't read `Retry-After` from another origin (CORS doesn't expose it), so the frontend shows `detail`; `UserLogin` already displays it (§9). The OpenAPI schema documents `401` and `429` with an `ErrorDetail` body (`{"detail": str}`), like every error body ("Error bodies in the OpenAPI schema" below).

#### User-specific completion state

`POST /matches/{match_id}/status?is_done=true|false` treats the path ID as the Football Data API’s `external_id`, not the database primary key (unknown ID: `404`). It then calls `set_match_done()` (`services/user_matches.py`), which writes the current user's row in one statement: `INSERT … ON CONFLICT (user_id, match_id) DO UPDATE SET is_done, last_updated … WHERE user_matches.is_done != excluded.is_done`. Two requests at once can't both insert, because the unique constraint turns the second into an update; re-sending the same status matches the `WHERE` and changes nothing. It builds the statement with `postgresql.insert` or `sqlite.insert`, chosen from the session's dialect, and raises `RuntimeError` on any other database. The route returns the external match ID and the requested state.

The list endpoint uses the same user-specific row to populate `MatchSchema.is_done`; one user’s completion state therefore does not affect another user.

#### Synchronization endpoints

The sync freshness key is `matches_sync`. Freshness defaults to a five-minute window. `POST /api/matches/sync` first checks freshness:

- Fresh: returns success with `Data is already fresh.`
- Local/non-production: calls `perform_sync` synchronously and answers with how it ended (its return value, §7; #50):
  - `SUCCESS`: `Database synced successfully`.
  - `PARTIAL` (a competition couldn't be fetched, or a match was skipped): `success: true`, `Database synced, but some matches were skipped.`
  - `FRESH` (another sync ran between the route's freshness check and `perform_sync`'s own): `Data is already fresh.`
  - `FAILED`: `500` with `{"detail": "Failed to sync with Football API. Check server logs."}`. `perform_sync` has already recorded `FAILED` with the real error in `last_error` and logged it; the route raises this `500` after its `try`, so its own `except` doesn't overwrite that error with the `500`'s text. Before #50 the route always answered `Database synced successfully` here.
- Production: invokes the configured Lambda asynchronously with event payload `{ "source": "manual_api_trigger" }` and answers `Sync started in the background.` straight away; how that sync ends shows only in `GET /api/matches/sync/status` (the frontend polls it, §9).
- Exception (e.g. the Lambda can't be invoked, or the database fails while `perform_sync` records its result): rolls back, records `FAILED` metadata with that error, and returns the same `500`.

Freshness counts any recent run, a `FAILED` or `PARTIAL` one included, so after a failed sync the route answers `Data is already fresh.` for five minutes; the frontend's button shows "Retry in N min" meanwhile (§9).

`POST /api/matches/sync` returns `{ "success": true, "message": ... }` (`SyncTriggerResponse`). `GET /api/matches/sync/status` returns the last metadata timestamp, or `null` when no record exists, the current freshness boolean, and `status`, how the last sync ended (`IN_PROGRESS`, `SUCCESS`, `PARTIAL`, `FAILED`, or `null`) (`SyncStatusResponse`). It stays public, so it doesn't include `last_error`, which can hold database error text. The timestamp is ISO 8601 with the offset the database returns: Postgres converts it to the session's timezone (UTC on Supabase by default, so `2024-01-01T12:00:00.123456Z`; a local Postgres in New York gives e.g. `…-04:00`), and a local SQLite database drops the timezone, so it has no suffix there. Pydantic writes a UTC offset as `Z`; before the router split, FastAPI wrote it as `+00:00`.

### Validation error behavior

The custom `RequestValidationError` handler returns only the first validation error. Invalid email messages are normalized to `Please enter a valid email address.`; other errors use the format `Invalid <field>: <message>`. This affects malformed user creation and other Pydantic validation failures. The body is `{"detail": "<message>"}`, not FastAPI's default list of errors.

### Error bodies in the OpenAPI schema

Every error a route sends on purpose has the same body, `ErrorDetail` (`{"detail": str}`, §5): an `HTTPException` (`400`, `401`, `404`, `429`, a route's own `500`), and the `422` above. The schema at `/openapi.json` (and `/docs`) says so, and `frontend/types/api.ts` is generated from it (§9) (#47). FastAPI documents its own default `422` body, `HTTPValidationError` (a list of `{loc, msg, type}`), on every route with parameters, so `ErrorBodiesFastAPI` (`app/api/openapi.py`) corrects the schema once, when it is first built (then cached as usual), for every route, including future ones:

- every `422` points to `ErrorDetail`, and FastAPI's `HTTPValidationError` and `ValidationError` schemas are removed;
- every route with a bearer security requirement (one that depends on `CurrentUser`/`get_current_user`) documents `401` with `ErrorDetail` ("Could not validate credentials", or "Not authenticated" without a token), unless it declares its own.

Other statuses are declared on the route with `responses=`: `POST /users` `400`, `POST /token` `401` and `429`, `POST /matches/{match_id}/status` `404`. `500` isn't documented: an unhandled exception answers with the plain text `Internal Server Error`, not JSON, so one `500` status has no single body; the JSON `500`s that `GET /matches` and `POST /api/matches/sync` raise themselves aren't declared either. Example: `GET /matches` documents `401` and `422`, both `ErrorDetail`; `GET /api/matches/sync/status` documents no error. Responses are unchanged; only the schema is.

## 4. Database model

The SQLAlchemy models are defined in `backend/app/models.py`, in SQLAlchemy 2.0 typed style (#14): every column is `Mapped[T] = mapped_column(...)` and every relationship `Mapped["X"]` or `Mapped[list["X"]]`. Nullability comes from the annotation (`Mapped[str]` is `NOT NULL`, `Mapped[str | None]` nullable), so the "required" and "optional" below are the annotations; `test_migrations.py`'s `alembic check` fails if they ever differ from the migrations. Queries use `select()` with `db.scalar()`, `db.scalars()` or `db.execute()`, not the legacy `db.query()`; the one exception is the scheduled job, `scripts/weekly_query.py`, left unchanged.

### `teams`

- `id`: integer primary key, assigned by the database (its own number, not the API's). Rows the sync stored before #31 have `id` equal to `external_id`; later rows don't, so nothing should rely on it.
- `external_id`: unique, indexed Football Data API identifier.
- `name`: required team name.
- `short_name`: optional display name.
- `tla`: optional three-letter abbreviation.

A team has two separate relationships to matches: `matches_as_home` and `matches_as_away`.

### `competitions`

- `id`: integer primary key, assigned by the database, as for `teams`.
- `external_id`: unique external competition identifier.
- `name`: competition name.
- `code`: competition code.

A competition has a one-to-many `matches` relationship.

### `matches`

- `id`: integer primary key.
- `external_id`: unique external match identifier.
- `utc_date`: required match date/time. Indexed (`ix_matches_utc_date`), because `GET /matches` sorts by it.
- `status`: API status such as `FINISHED`, `TIMED`, or `SCHEDULED`.
- `home_team_id` and `away_team_id`: foreign keys to `teams.id` (the internal id, not the API's).
- `competition_id`: foreign key to `competitions.id`.
- `score`: JSON score payload.
- `created_at`: set to the current UTC time when the row is inserted (by the ORM or by the sync's Core `insert()`); the upsert never changes it. `DateTime` without a time zone, so it holds UTC wall-clock time.

A match belongs to one competition and has home/away team relationships. It can have many `UserMatch` rows.

### `users`

- `id`: integer primary key.
- `email`: unique, indexed, required login identifier.
- `hashed_password`: required password hash: Argon2id (`$argon2id$…`, about 97 characters) for accounts created or signed in to since #11, bcrypt (`$2b$…`) for the rest until their next login (§8).
- `is_active`: defaults to `true`.
- `is_verified`: defaults to `false`; currently not enforced by authentication.
- `hide_scores`: defaults to `false`.
- `created_at`: optional, timezone-aware (`DateTime(timezone=True)`, `timestamptz` in Postgres): when the account was created, in UTC (#73). `POST /users` sets it from `get_utc_clock`; the model's `default=utc_now` covers other ORM inserts. Accounts created before #73 have `NULL`, since their sign-up time was never recorded (migration `e4a7c2b9f031` adds the column without filling it; its downgrade drops it, so on production roll the backend back first: code that maps the column fails on every read of a user without it). Not returned by the API: `UserResponse` leaves it out.

Users cascade-delete their `user_matches` rows through the ORM relationship.

### `user_icons`

The icon a user uploaded, shown only to them (in the page header and on their browser tab):

- `user_id`: primary key and foreign key to `users.id` with `ON DELETE CASCADE`, so each user has at most one row and it goes with the account (the ORM relationship `User.icon` cascades too).
- `png`: the image, a square PNG of at most 100 KB (`LargeBinary`, `bytea` in Postgres). Deferred: loading `User.icon` reads only the other columns, so the profile routes don't fetch the image.
- `updated_at`: timezone-aware, when it was last uploaded (from `get_utc_clock`). Not returned by the API.

`PUT /users/me/icon` writes it with `INSERT … ON CONFLICT (user_id) DO UPDATE` (`services/user_icons.py`; the dialect's `insert` comes from `services/upsert.py`, shared with `user_matches`), so a new upload overwrites the old image in place and two at once can't both insert. `User.has_custom_icon` (`self.icon is not None`) is what `UserResponse` sends. Migration `d73c2bf2ee28` creates the table; its downgrade drops it with every icon, so on production roll the backend back first (code that maps `User.icon` fails on every profile read without it). Images live in Postgres rather than S3 ([ADR-0010](adr/0010-user-icons-in-postgres.md)).

### `user_matches`

This is the per-user join table:

- `user_id`: required foreign key to `users.id`.
- `match_id`: required foreign key to `matches.id`.
- `is_done`: completion flag, default `false`.
- `notes`: nullable future-facing text field.
- `last_updated`: set to the current UTC time on insert and on every ORM UPDATE of the row (`onupdate`). The toggle's upsert is Core SQL, which skips `onupdate`, so it sets `last_updated` itself, and only when `is_done` changes: re-sending the same status leaves it alone. It means "status last changed". Not returned by the API.

The unique constraint `uq_user_matches_user_id_match_id` on `(user_id, match_id)` allows one row per user and match (#10). The toggle's `ON CONFLICT` relies on it, and Postgres uses its index for the match list's join. Migration `aa4f28ec7f28` added it and `ix_matches_utc_date`, after deleting duplicate rows (keeping the highest `id`; a downgrade drops both but can't restore those rows). Before it, concurrent toggles could create two rows for one match, and the match list then showed that match twice.

The current API exposes completion state but does not expose or edit `notes`.

### `login_attempts`

Failed sign-ins for `POST /token`'s brute-force protection (§3, #12). Not linked to `users`: unknown emails are counted too.

- `id`: integer primary key.
- `email`: required, the submitted username exactly as typed (not lowercased; §3).
- `ip`: optional client IP (API Gateway's `sourceIp` on Lambda).
- `attempted_at`: required, timezone-aware (`DateTime(timezone=True)`); written in UTC. SQLite drops the time zone, so the service reads naive values as UTC.

Index `ix_login_attempts_email_attempted_at` on `(email, attempted_at)` serves the per-email count; `ix_login_attempts_attempted_at` serves the delete of rows older than a day. A row is written before each password check and deleted again on success or `429`, so the rows that remain are failures (and, for a moment, attempts in flight). A success deletes all of the email's rows; each new failure deletes rows older than a day, so the table holds about a day of failures at most. Migration `b7e3c9d2a4f1` creates it; its downgrade drops the table (unlocking anyone locked out).

### `sync_metadata`

- `sync_key`: unique synchronization name.
- `last_run_at`: required timestamp.
- `status`: optional state: `IN_PROGRESS`, `SUCCESS`, `PARTIAL` (the sync finished but skipped some matches), or `FAILED`.
- `last_error`: optional text: the failure for `FAILED`; for `PARTIAL`, `Skipped <n> of <total> matches: [<external ids>]. First error (<id>): <first line of that error>`, at most 2000 characters. Cleared when a new sync starts (`IN_PROGRESS`) and on `SUCCESS`.

The synchronization service creates or updates the `matches_sync` record.

### Database initialization

`backend/app/database.py` builds the engine from `get_settings().database_url` (default `sqlite:///./soccer_tracker.db`); a set-but-empty `DATABASE_URL` raises `RuntimeError` at import instead of falling back to the default. It needs no other setting, so the scheduled job, which sets only `DATABASE_URL`, can import it and `models.py`. SQLite receives `check_same_thread=False`; other URLs receive no custom engine arguments. `get_db()` creates one session per request and closes it in a `finally` block.

## 5. Pydantic schemas and API serialization

The schemas in `backend/app/schemas.py` bridge SQLAlchemy objects, Football Data API data, and HTTP payloads.

- `TeamSchema` has a field `id` with the alias `external_id`: it reads `Team.external_id` from the ORM object, and responses send it as `external_id` (not `id`).
- `CompetitionSchema` does the same for competitions.
- `ScoreValues` allows nullable home and away integers.
- `ScoreSchema` requires `duration` and `fullTime`, permits an optional `halfTime`, and allows additional API fields such as `extraTime`.
- `MatchSchema` has a field `match_id` with the alias `external_id` (sent as `external_id`), includes nested teams and competition, and adds the user-specific `is_done` field. Its validator marks a naive `utc_date` (the column's UTC wall-clock time) as UTC, so it's sent as `2026-12-06T15:00:00Z` (#80). Before, it was sent without a zone, which a browser's `new Date()` reads as local time: every card showed the UTC clock time (15:00 UTC as 3:00 PM in New York). An aware value (the sync's, from the API's `Z`) is kept as it is.
- `UserCreate` validates email and enforces a 12-character minimum password (sign-up only; login doesn't check length).
- `Token` is the `POST /token` response (`access_token`, `token_type`).
- `UserResponse` exposes ID, email, `hide_scores` and `has_custom_icon` (whether `GET /users/me/icon` has an icon to return), not `created_at` (#73).
- `IconUpload` (`{ data_url }`, the `PUT /users/me/icon` body) and `IconResponse` (`{ data_url }`, from `GET`). The icon travels as a base64 PNG data URL in JSON both ways, so no binary body passes through API Gateway (which would need its binary media types set up). `IconUpload.data_url` has `max_length` 1,000,000, which only spares decoding a huge string; the body is read whole before that, and what bounds its size is Lambda's 6 MB request payload limit. `services/user_icons.py` checks the rest: the `data:image/png;base64,` prefix, strict base64, at most `MAX_ICON_BYTES` (100,000) decoded (`413`), the PNG signature and, from its `IHDR` header, a square of 16–512 px (`422`). It doesn't decode the pixels: the image is only ever shown back to its uploader, as `image/png`, which can't run script.
- `UserMatchResponse` exposes user ID, external match ID, and completion state.
- `MatchCountResponse` (`{ count }`) is the `GET /matches/count` response (#80).
- `MessageResponse` (`{ message }`) is the `DELETE /users/me` response; `SyncTriggerResponse` (`success`, `message`) and `SyncStatusResponse` (`last_run_at`, `is_fresh`, `status`) are the two sync responses.
- `UserSettingsUpdate` contains the `hide_scores` boolean.
- `MatchSort` (a `StrEnum`: `date_desc`, `date_asc`) is `GET /matches`' `sort` parameter; the frontend's `MatchSort` type is generated from it. `CompetitionSchema` is also the `GET /competitions` item.
- `ErrorDetail` (`{ detail }`) is never returned by a route: it documents every error body in OpenAPI (§3, "Error bodies in the OpenAPI schema").

Because `populate_by_name=True` and aliases are used, the backend’s actual serialized match key is `external_id` under normal Pydantic alias serialization, while the internal schema field is `match_id`. FastAPI serializes responses and writes the OpenAPI schema by alias, so `/openapi.json` uses the same names the responses do.

The five schemas in match responses (`MatchSchema`, `TeamSchema`, `CompetitionSchema`, `ScoreSchema`, `ScoreValues`) use the config `RESPONSE_SCHEMA` (`json_schema_serialization_defaults_required=True`). The serializer always writes a field that has a default (`is_done`, `short_name`, `winner`, …), so with this setting the OpenAPI schema marks it required, and the generated frontend types say it's always there (`is_done: boolean`, `short_name: string | null`) instead of optional. It changes only the schema: validation, defaults and responses are the same, and no schema is split into `-Input`/`-Output` variants. Request schemas don't use it, so a request field with a default stays optional (`POST /token`'s `scope`).

## 6. External football API client

`backend/app/services/football_api.py` defines `FootballAPIClient` for Football Data API v4.

### Supported competitions

The client maps these case-insensitive names to API competition IDs:

- `serie a` → `2019`
- `premier league` → `2021`
- `champions league` → `2001`
- `ligue 1` → `2015`
- `bundesliga` → `2002`
- `spanish league` → `2014`
- `world cup` → `2000`
- `euros` → `2018`

Unknown names raise `ValueError` before an HTTP request is made.

### Authentication and rate limiting

The token comes from the constructor or, if none is passed, the `football_data_api_token` setting (`FOOTBALL_DATA_API_TOKEN`, §12); with neither, construction raises `ValueError`. Requests send it as `X-Auth-Token`. The client enforces six seconds between requests, equivalent to ten requests per minute. Time and sleeping are injected through `TimeProvider`, which allows tests to advance virtual time without waiting.

### Fetching and transformation

`get_matches()` requests `/competitions/{competition_id}/matches` with `dateFrom` and `dateTo`. Missing dates default to today and the preceding seven days. Non-200 responses call `raise_for_status()`.

Each raw API match is transformed into a validated `MatchSchema` with:

- API `id` → `match_id`
- API `utcDate` → timezone-aware ISO datetime
- API home/away team objects → nested `TeamSchema` values
- API competition object → `CompetitionSchema`
- API score object → flexible `ScoreSchema`

The method returns both processed matches and raw records containing the API ID and full response object. `fetch_all_matches()` loops over all eight competitions, continues after an individual competition failure (logged with its traceback), and returns `(processed, raw, failed)`, where `failed` lists each competition that failed with its exception, so `perform_sync()` records `PARTIAL` (§7). If every competition fails (e.g. a wrong token: `403` for each), it raises `AllCompetitionsFailedError` (`All 8 competitions failed. First error (serie a): 403 Client Error: …`, chained to the first error) instead of returning nothing, which used to pass for a sync with no new matches and recorded `SUCCESS` (#50). The token is sent only as the `X-Auth-Token` header, never in the URL, so these error texts don't contain it.

## 7. Synchronization implementation

`backend/app/scripts/sync_db.py` owns the persistence pipeline.

### Date window selection

`get_sync_start_date()` finds the latest stored match and subtracts `LOOKBACK_DAYS` (seven days). If no match exists, it uses `DEFAULT_SYNC_START_DATE` (`2025-12-30`). The lookback allows recently changed or completed matches to be refreshed.

### Upserts

`upsert_competition()`, `upsert_team()`, and `upsert_match()` build PostgreSQL `INSERT ... ON CONFLICT DO UPDATE` statements keyed by `external_id`. None of them sets `id`: the database assigns it, so Postgres's id sequences advance. On Postgres an `INSERT ... ON CONFLICT DO UPDATE` uses up a sequence value even when it ends as an update, so every sync skips about two team ids and one competition id per match: gaps in `id` are expected, not lost rows. Until #31 the team and competition upserts inserted the API id as `id`, which never moved `teams_id_seq` or `competitions_id_seq`, so any row created without an id collided with a synced one (`teams_pkey`); migration `48b3ee4b29cf` moves both sequences past the ids already taken (and fails, rather than doing nothing, if a table has no id sequence).

- Competition updates name and code.
- Team updates name, short name, and TLA.
- Match updates competition, status, date, teams, and score. Its `home_team_id`, `away_team_id` and `competition_id` are internal ids, looked up by `external_id` with a subquery inside the same statement, so the match's teams and competition must be stored first (`perform_sync()` upserts them just before, in the same savepoint); if one isn't, the column is `NULL`.

The match score is converted from the Pydantic object to a dictionary before being stored in the JSON column.

### `perform_sync()` lifecycle

1. Return immediately if `matches_sync` is fresh.
2. Record `IN_PROGRESS` metadata.
3. Create a `FootballAPIClient`.
4. Compute the start date.
5. Fetch all supported competitions.
6. Upsert competition, home team, away team, and match for each result, each match inside its own SAVEPOINT (`db.begin_nested()`).
7. If any of a match's four upserts fails (a database error or any other exception), roll back to its savepoint, which undoes only that match (including a team or competition it had just written), log it as a warning (the first skipped match of a run with its traceback, later ones with the error message only), and continue with the next match. Without the savepoint, one failed statement on Postgres aborts the whole transaction: every later upsert fails and the final commit silently rolls everything back (#7).
8. Commit the matches that succeeded.
9. Record `SUCCESS` metadata, or `PARTIAL` if any competition couldn't be fetched or any match was skipped. `last_error` is then `failed_competitions_summary()` (`Couldn't fetch competitions: ['bundesliga']. First error (bundesliga): 429 Client Error: …`), `skipped_summary()` (every skipped `external_id` and the first line of the first error), or both joined by a space, at most 2000 characters in all; the same text is logged as a warning. Both use `first_line()` (`app/utils/errors.py`): an error's first line, or its type name, which drops a database error's SQL and parameters.
10. On an outer failure (no token, every competition failed, a database error), roll back and record `FAILED` metadata with the error's text.

`perform_sync()` returns how it ended, a `SyncOutcome`: `FRESH` (step 1), `SUCCESS`, `PARTIAL` or `FAILED`, the last three as recorded in `sync_metadata.status`. It never raises for a failed sync; only an error while recording `FAILED` itself (e.g. the database is down) escapes. The manual sync route reports the outcome (§3); `sync_data()` (the Lambda) ignores it. In production, a competition failing makes the hourly sync `PARTIAL`, so the amber line shows until the next clean run.

A `PARTIAL` or `FAILED` run still counts as a run for freshness (`get_sync_freshness()` only looks at `last_run_at`), so the next sync waits the usual five minutes.

A skipped match is retried by every later sync (hourly, around :50 past the hour) while its date is within `LOOKBACK_DAYS` of the latest stored match: the window starts there and ends today, so it moves only as new matches are stored. That is about a week after the match's date while matches are being played, and longer over breaks. If the retry succeeds, the match is stored (the status is `SUCCESS` again once no other match is skipped). If it keeps failing, it falls out of the window, is never fetched again, and the next clean sync records `SUCCESS`: the match is then missing for good, or, if an earlier sync had stored it and only its update failed, stuck with its last stored data (e.g. no final score). Only the logs of those runs name it. The frontend shows `PARTIAL` and `FAILED` under the refresh button (§9), and a CloudWatch alarm emails the owner when a run logs one of these problems (§13, [sync_alerts.md](hosting/sync_alerts.md)).

`sync_data()` creates and closes its own session and translates event payloads into a source label:

- no event → `local_script`
- `source` `aws.events` (an EventBridge rule) or `aws.scheduler` (EventBridge Scheduler) → `scheduled`
- another source → that source, defaulting to `manual`

The live hourly schedule is EventBridge Scheduler, not an EventBridge rule: its invocations carry `source` `aws.scheduler` and are logged as "triggered by scheduled" (before this was mapped, they were logged as "triggered by aws.scheduler"). No EventBridge rule targets the sync worker (default event bus, us-east-2), so the `aws.events` case isn't used in production today. When it runs: [architecture_summary.md](hosting/architecture_summary.md#dual-ingestion-triggers-automated-vs-manual).

The module’s CLI entry point refuses to run when the database URL setting contains `sqlite` (including the default), then calls `sync_data()`.

## 8. Authentication and security

`backend/app/utils/security.py` hashes passwords with `pwdlib` and signs JWTs with `PyJWT` (#11, [ADR-0007](adr/0007-pwdlib-argon2-and-pyjwt.md); before that, Passlib's bcrypt and `python-jose`).

Passwords:

- `password_hash = PasswordHash((Argon2Hasher(memory_cost=19456, time_cost=2, parallelism=1), BcryptHasher()))`. New hashes are Argon2id with OWASP's minimum settings (19 MiB, 2 passes, 1 lane), sized so a hash fits in a small Lambda. The bcrypt hasher only verifies hashes made before #11.
- `verify_and_update_password(password, hash, user_id=None)` returns `(valid, new_hash)`. `new_hash` is set when the stored hash is bcrypt or Argon2 with other settings; `POST /token` saves it (§3).
- Long passwords on bcrypt hashes: Passlib and bcrypt < 5 cut passwords to their first 72 bytes before hashing, without saying so; bcrypt 5 raises instead. So a password over 72 bytes against a bcrypt hash is checked on its first 72 bytes (`bcrypt.checkpw`), as it was stored, and if right it is rehashed whole with Argon2, after which the full password is what counts.
- Errors: a stored hash no hasher recognises (`UnknownHashError`) or a malformed one (`HashVerificationError`) counts as a wrong password (`401`); the first is logged as a warning with the user id, never the hash (the exception's own message contains it). `HashGenerationError` (the password was right but the new hash couldn't be made, e.g. Argon2 out of memory) propagates as a `500`, so it isn't mistaken for a wrong password.

Tokens:

- `SECRET_KEY` (from `get_settings()`, §12) must be set at import time; an empty value raises `RuntimeError`. PyJWT warns (`InsecureKeyLengthWarning`) when an HS256 HMAC key is shorter than 32 bytes; test and safe-run commands use a non-secret 32-byte dummy key, and pytest treats that warning as an error to prevent regressions.
- JWT algorithm is HS256.
- Tokens expire after `ACCESS_TOKEN_EXPIRE_MINUTES` (default 24 hours). There is no refresh token. After that, the frontend shows the login card on the next page load (`UserContext` checks `/users/me`) or when a match toggle, settings change, match-list fetch, sync request or account deletion gets `401`. These requests sign out only if the token that made the request is still current, so a late `401` from an earlier session cannot sign out a newer one.
- The subject (`sub`) is the user's id as a string (`"42"`). Tokens from before #11 carried the email, so they all became invalid with it (everyone signed in once).
- `get_current_user()` decodes the bearer token, requires `exp` and `sub`, converts `sub` to an integer, loads the user by id (`db.get`), and returns `401` for an invalid or expired token, a missing claim, a non-numeric subject, or a user that no longer exists.
- `/token` doesn't hash anything when the email has no account, so its response time can show whether an email is registered (unchanged by #11 and #12).
- Brute force: after `login_max_failures` (5) failed sign-ins for one email within `login_window_minutes` (15), `/token` answers `429` until the oldest ages out, counted in Postgres (§3, [ADR-0008](adr/0008-login-attempts-in-postgres.md)). Unknown emails count too.

The `is_active` and `is_verified` columns exist, but `get_current_user()` currently does not reject inactive or unverified users.

## 9. Frontend behavior

### API client and types

Every backend call goes through `api` in `frontend/lib/api.ts`, an [openapi-fetch](https://openapi-ts.dev/openapi-fetch/) client typed with the generated `paths` from `types/api.ts`, with `baseUrl` `NEXT_PUBLIC_API_URL`. A call names the route as the backend does (`api.POST('/matches/{match_id}/status', { params: { path: { match_id }, query: { is_done } } })`), so a wrong path, parameter, body or response field is a `tsc` error. It returns `{ data, error, response }`: `data` on a 2xx, otherwise `error`, the parsed body (JSON, or the text when the body isn't JSON). A network failure still throws, as `fetch` does. The components check `response.ok` and `response.status` as they used to check the `fetch` response.

- `authHeader(token)` returns the bearer header; each call that needs the JWT passes it, so public calls (`POST /token`, `POST /users`, sync status) send none.
- `errorDetail(error)` returns the `detail` message (`string`) from an error body, or `undefined`. The backend sends `{ detail: string }` for every error, a `422` included, and the generated types say so for every documented status (§3, "Error bodies in the OpenAPI schema"), so callers use it directly (`errorDetail(error) ?? 'Login failed'`). It still checks at runtime: an undocumented error (an unhandled `500`'s plain text, a gateway's HTML `502`) has no string `detail` and gives `undefined`.
- `POST /token` passes `Content-Type: application/x-www-form-urlencoded`, which makes openapi-fetch send the body as a form.

The types come from the backend: after a change to a route or a schema, `npm run gen:api` regenerates `types/api.ts` (how-to: `docs/frontend/local_testing.md`), and CI fails if the committed file differs from what the backend generates.

### Root layout

`frontend/app/layout.tsx` loads Geist fonts, imports global CSS (`app/globals.css`, whose `--background`, the body's colour, is the app's `sky-200`, so a phone's overscroll bounce shows blue, not white; it's set there because that unlayered `body` rule beats any Tailwind class on `<body>`), sets the metadata (the tab title "Matches Queue", a description, and the missing icon `NO_ICON`, §2), and wraps all pages in `UserProvider`, with `TabIcon` inside it.

`components/TabIcon.tsx` puts the signed-in user's icon (`iconUrl` from the user context) on the browser tab: while there is one, it adds a `<link rel="icon" data-user-icon>` to `<head>` with the data URL, after the layout's own link, so the browser uses it. After a reset or sign-out the link stays but points at `/no-icon.png` (`NO_ICON`, §2), a path that never existed, so it fails to load: a browser keeps showing a removed icon until the next page load, which would leave the user's picture on the tab, while an icon that fails to load makes it show its generic one. A page that never had a user icon keeps only the layout's link. It runs after the page loads and the profile and icon requests answer, so on each load the tab shows the generic icon for a moment first. An iPhone home-screen icon can't be per user, so it's the page's screenshot or a letter tile.

### User context

`frontend/context/UserContext.tsx` provides:

- `token`: current JWT or `null`.
- `hideScores`: persisted user preference.
- `isLoadingSettings`: `true` while the current token's profile is being loaded.
- `email`: the signed-in account's email from `GET /users/me` (#73), or `null` while signed out or while the current token's profile loads (never the previous user's).
- `iconUrl`: the user's own icon as a PNG data URL, or `null` (none uploaded, signed out, or still loading); kept with the token it was loaded for, like the settings, so another user's icon is never shown. `setIconUrl(url | null)` replaces it after an upload or reset without asking the backend again.

The JWT lives in `localStorage` under `soccer_access_token`, and the provider reads it with `useSyncExternalStore`, as an external store. The server render has no `localStorage`, so it renders signed out; React hydrates with that and then re-renders with the saved token, so the server's HTML and the browser's first render always agree. `setToken()` and `logout()` write `localStorage` and notify the store. The browser's `storage` event does the same for changes made in another tab, so signing in or out in one tab reaches the others.

Each time the token changes (a saved token on page load, a new sign-in, another tab), an effect validates it through `GET /users/me` and loads `hide_scores` and `email`; when the profile's `has_custom_icon` is true it then asks `GET /users/me/icon` (a profile without the field, from an older backend, counts as no icon). A failed icon request is logged and leaves no icon; it doesn't sign out. An error response or a failed request calls `logout()`; a response for a token that has since changed is ignored. The settings are kept with the token they were loaded for, and `hideScores` and `isLoadingSettings` are derived from that: while a new token's profile loads, `isLoadingSettings` is `true` (scores stay blurred) and the previous user's setting isn't used.

`setHideScores()` updates the UI optimistically and sends `PUT /users/settings`. A network error or an HTTP error response reverts the value, unless the settings now belong to another token; a `401` (expired or invalid token) also signs out through `signOutIfCurrent(token)`, which signs out only if the token that made the request is still the current one (a late `401` for a previous user says nothing about the new one).

### Login and account creation

`UserLogin` sends:

- Login: `POST /token` with URL-encoded `username=email` and `password`.
- Creation: `POST /users` with JSON `{ email, password }`. That endpoint returns the profile, not a token, so on success `handleCreate()` signs in with the same credentials through the same `signIn()` helper as login (`POST /token`) and the new user lands on the match list. If that sign-in fails, the account still exists: it shows "Account created. Please sign in." and keeps the fields filled in.

It displays backend `detail` errors (including `429`'s "Too many failed sign-in attempts. Try again in 13 minutes."; if a locked email signs up, the account is created and it shows "Account created. Please sign in."), supports showing/hiding the password, and moves focus from email to password when Enter is pressed in the email field.

### Match list page

`frontend/app/page.tsx` is a client component. Without a token it renders the login card. The page's light blue background (`sky-200`) fills the window in both states; the match list and its filters are a centred column at most 896px wide (`max-w-4xl`), so a match card stays readable on a wide screen (the header above them can be wider; see below). With a token it:

- Shows the user's own icon (`iconUrl`, the one on their tab; a data URL, so `unoptimized`) at 120 px in the margins on both sides of the header, and nothing there until they upload one (#77 showed the app's head there). Both copies are `absolute` (`right-full`/`left-full`), so they don't move the title or the controls, 24px out from the header (`mr-6`/`ml-6`) and centred 16px below its middle (`mt-4`): the header is one short row, and centred on it the top of the icon was cut off by the top of the window. They show only on windows of 1400px and up (`hidden min-[1400px]:block`): the header is at most 1088px wide and each needs 144px beside it, and narrower, the right one would add a sideways scrollbar. The "Matches Queue" title never wraps and is `blue-800`; the page background (and the login screen's) is `sky-200`. A `slate-400` line runs under the header. Small text directly on the background (the header's controls and the filter labels, "Last updated", the Load More error and the sync warnings) is `slate-600`, `red-700` or `amber-800`, each at least 4.5:1 against `sky-200` (WCAG AA); text on the white cards keeps its colours. Hide Completed, Hide Scores and Refresh Data are 12px.
- The header is one row: the "Matches Queue" title, Hide Completed, Hide Scores, Refresh Data and the account menu, centred in the header with the same 24px between each (`gap-x-6` on the header and on the controls), the title and controls centred on each other. The line under it is 8px below the row (`pb-2`) and 16px above the filters (`mb-4`). The header is as wide as the row needs (`w-fit`, up to `<main>`'s `max-w-6xl`) and at least as wide as the list and its filters (`max-w-4xl`, 896 px; it was 832 px before #77, when `<main>`'s padding was inside the same `max-w-4xl`); on a narrow window the controls wrap below the title, and wrap among themselves (`flex-wrap`): on a phone they are wider than the screen, and before they wrapped the page scrolled sideways onto white.
- `AccountMenu` (`components/AccountMenu.tsx`), at the end of the row: a round `blue-700` button showing the first letter of the user's email (always the letter, not their icon), labelled "Account menu", that opens a panel below it on the right: "Signed in as" and the email (#73; a long one is cut with an ellipsis and the full address is its tooltip), then `IconControls` (Add Icon or Change Icon, and Reset Icon), then Delete Account (the page's `deleteAccount`, which asks for confirmation) and Sign Out (red). It's a disclosure (`aria-expanded` on the button, the panel's `hidden` attribute), not an ARIA menu, so Tab moves through the items like ordinary buttons. A click outside it or Escape closes it (Escape returns focus to the button), and so do Add/Change Icon and Delete Account (which calls the page's `confirm()` a tick later, so the menu has closed behind it). The panel is 224px wide (`w-56`), right-aligned under the button: on a phone the button wraps to about 250px from the left, and at 256px the panel stuck out past the left edge. The panel is hidden, not unmounted, when closed, so `IconControls` keeps the picked picture after the menu closes.
- `IconControls` (`components/IconControls.tsx`), in the account menu: **Add Icon** (**Change Icon** once there is one) opens a file picker (`accept="image/*"`); the picked picture opens `IconCropper`, a pop-up built on [react-easy-crop](https://github.com/ValentinH/react-easy-crop) where the user drags (mouse or touch) and zooms (slider, wheel or pinch) a Circle (the default) or Square frame. Save draws the chosen area into a 128×128 canvas, clipped to a circle for Circle so the corners are transparent, and uploads it as a PNG data URL (`lib/iconImage.ts`'s `cropToPng`, usually 5–40 KB) with `PUT /users/me/icon`; on success the new icon shows at once. The backend's `detail` (e.g. "The icon must be at most 100 KB"), a connection failure, or a picture the browser can't decode (HEIC outside Safari: "This picture can't be opened here. Try a PNG or JPEG.") shows in the pop-up, which stays open; a `401` signs out. The pop-up is drawn into `<body>` (`createPortal`), so it still shows once the account menu around the buttons has closed. Focus moves to Cancel when it opens, so Escape closes it at once; Cancel or Escape closes it without uploading. A `401` also shows "Your session has expired. Please sign in again." in case another tab has signed in since (then nothing signs out here). **Reset Icon**, shown only while there is an icon, sends `DELETE /users/me/icon` and removes it; an error shows below it in the menu, until the menu is next opened (`session`, a count of openings, from `AccountMenu`); after a successful reset focus moves to Add Icon, since Reset Icon disappears. It takes the menu's button style (`buttonClassName`) and a callback that closes the menu when Add/Change Icon is pressed (`onChoose`).
- Fetches `/matches` in pages of 20.
- Sends `limit`, `hide_done` and `sort`, `competition_id` when a competition is picked, and `search` when the search box has text; Load More also sends the cursor, taken from the last match in `matches`, the last one fetched: `before_utc_date` and `before_match_id` newest first, `after_utc_date` and `after_match_id` oldest first. The last one shown would give the same page, because the server filters a match ticked since either way; the last fetched is simply the end of what the server sent.
- Deduplicates appended pages by `external_id`.
- Refreshes sync status every 30 seconds while logged in.
- Lays the filters out in one row above the list: Sort, Competition, From, To, then Search teams, which takes the rest of the row (`flex-1`). Each label sits above its control, so all five fit in the 896px column (beside their labels they needed about 1066px); on a narrow window the row wraps (two lines at 600px).
- Has a "Sort" select (Newest first / Oldest first, `sort` state, default `date_desc`) and a "Competition" checkbox dropdown above the list (#54, #84). The dropdown can select multiple competitions by name; it sends repeated `competition_id` parameters, and an empty selection means all competitions. The dropdown control matches the height of the other filter controls so their labels align. Neither filter is remembered after a reload, and signing out resets both (and the loaded competitions), so the next sign-in starts unfiltered.
- Has "From" and "To" date boxes (#80; `dateFrom` and `dateTo`, `'YYYY-MM-DD'` or empty), each optional, both days included. Days are the browser's local days, as the cards show them: `localDayStart()` sends `date_from` as the start of the From day and `date_to` as the start of the day after To, as UTC instants (in New York, From and To 6 Dec send `2026-12-06T05:00:00.000Z` and `2026-12-07T05:00:00.000Z`, so a 20:00 kick-off on 6 Dec, 01:00Z on 7 Dec, is in). A box's value is used only once it is a whole date from 1900 on (`usableDay()`): typing a year digit by digit passes through `0002`, `0020` and `0202`, which would each send a request. Each box's `min`/`max` is the other's day, and a day picked past the other box's moves that box to it, so the range is never backwards (the backend's `422`). Signing out clears them.
- Has a "Search teams" box (#74) next to them, at most 50 characters. `searchText` follows the box; `search`, what is sent, is set to its trimmed text 300 ms after typing stops (`SEARCH_DELAY_MS`), so typing a word sends one request, and a trailing space sends none. An empty box sends no `search`. Signing out clears it too.
- Shows "Showing 20 of 347 matches" ("Showing 1 of 1 match") above the list (#80): the visible matches out of `total`, from `GET /matches/count` with the same filters, asked for alongside each first page (not on Load More). Its own counter (`latestCount`) drops a late answer for previous filters; a Load More doesn't make it stale. `total` is `null` while it loads and after any failure (a `401` included, which the list handles; a backend from before #80 answers `404`), and the line is then left out; it's also left out while no match is loaded, where "No matches." shows, and while a first page loads (`loadedSearch` is `null` then): Refresh Data reloads page 1 without emptying the list, so if the new count answered first the old list's length would show over the new total ("Showing 3 of 4"). With Hide Completed on, the matches ticked since the fetch are subtracted, so the number drops at once with the ticked card.
- Numbers each `GET /matches` (`latestRequest`, a ref): only the latest may change the list or clear the loading flags. A change of sort, competition or search while a request is out (a first page, or a Load More) would otherwise let the older answer land last: the previous competition's list, or the other order's page appended to page 1. A `401` still signs out (through `signOutIfCurrent`) whichever request gets it.
- Loads the competitions from `GET /competitions` when the token changes. Any failure (a backend from before #54 answers `404`) leaves the Competition select out; it doesn't sign out, since the match list handles a `401`.
- Clears and reloads matches when the token, `hideDone`, the sort, the competition, the search or a date changes (one effect: `fetchMatches` depends on all of them, so a change to any sends one `GET /matches`).
- Shows Load More while there may be more to load: `hasMore`, set by each answer to whether it was a full page (20 matches, counted before de-duplication), and only if `matches` is non-empty. It depends on `matches`, not `visibleMatches`, so ticking every loaded match with Hide Completed on doesn't hide it (#67). After a short last page it disappears; a total that is a multiple of 20 costs one extra press, which returns `[]` and then hides it.
- A failed Load More (an error status other than `401`, or a network error) keeps the list and shows "Couldn't load more matches. Try again." under the button (`loadMoreError`, `role="alert"`); pressing it again retries, and any new fetch clears the message. Only a failed first page clears the list and hides Load More (#67).
- Says "No matches." when a first page comes back empty, or `No matches for "zzz".` with a search (#74; before, an empty list was a blank area). Only once that answer has arrived (`loadedSearch`, the search the current first page was loaded with, `null` until then): not while it loads, not after a failed first page, which still shows nothing (§10), and not in the render between a new search being set and its request going out, which would otherwise name the new search with the old empty answer. It checks `matches`, not `visibleMatches`, so ticking every loaded match with Hide Completed on doesn't show it.
- Optimistically updates completion status through `MatchCard`.
- Deletes the account through `DELETE /users/me`.
- Calls `RefreshButton` for synchronization.
- A `401` from fetching matches or deleting the account signs out the current session and shows the login card.

With `hideDone` on, the page also filters `matches` locally (`visibleMatches`). The server's filter covers every fetch; the local one hides the matches ticked since the last fetch, so they disappear at once. Paging uses the cursor rather than an offset, so these ticks don't make Load More skip anything (#48).

### Match card

`MatchCard` is one row from 640px (`sm`), with a fixed-width date column (`w-36`) and status column (`w-32`) on either side of the teams; below 640px it is two rows, the date and the status with the checkbox, then the teams and score across the full width (`order-last basis-full`), so it fits a phone (one row needed about 520px, and the page scrolled sideways onto white). The score never wraps (`whitespace-nowrap`). It displays the localized date and time (the browser's zone, from `utc_date`'s `Z`, #80: 15:00Z shows as 10:00 AM in New York) with the competition's full name under it (e.g. "Premier League", wrapping onto a second line when long; #54 showed the code, `PL`, with the name as a tooltip), home and away short names (the full name when the API sends no short name), score, status, and a completion checkbox. Completion changes are optimistic: the local card and parent list update before `POST /matches/{external_id}/status` completes; a network error or an HTTP error response (`res.ok` false) reverts both, and a `401` (expired or invalid token) also calls `signOutIfCurrent(token)` with the token that made the request.

The checkbox is labelled "Mark <home> vs <away> as done" for screen readers.

When `hideScores` is enabled, scores are blurred and individually clickable. Clicking reveals the score for that card. Turning the global setting back on hides all locally revealed scores: the card compares `hideScores` with its previous value while rendering (React's pattern for adjusting state when a prop changes), not in an effect. During initial settings loading, scores are also blurred unless locally revealed.

### Refresh button

`RefreshButton` can be pressed only when `isFresh` is false and it isn't syncing. What it says depends on the last sync's `status` (#50):

| State | Button |
|---|---|
| syncing (its own request, or `isFresh` with status `IN_PROGRESS`: the production Lambda still running) | grey, spinner, "Syncing..." |
| `isFresh` after `FAILED` or `PARTIAL` | grey, "Retry in N min" ("Retry shortly" once the time is up but `is_fresh` hasn't caught up, at the next 30-second poll) |
| `isFresh` otherwise | green, "Data Up to Date" |
| not fresh | blue, "Refresh Data" |

N is the time left in the freshness window, `lastSynced` plus `FRESHNESS_WINDOW_MS` (five minutes, a copy of the backend's `get_sync_freshness()` threshold, §3: a comment at each names the other), rounded up to whole minutes and capped at five (a browser clock behind the server's, or a SQLite timestamp without a timezone, would give more). Before #50 the button was green "Data Up to Date" for five minutes after a failed sync, above "Last sync failed". Under the "Last updated" text it shows a warning line when the last sync's `status` is `PARTIAL` (amber, "Last sync skipped some matches") or `FAILED` (red, "Last sync failed"), and nothing for any other status or when `status` is missing (a backend from before #7).

It calls `POST /api/matches/sync` with the current user's bearer JWT. On success it shows the returned message in an `alert()` and invokes the parent callback (which reloads the matches and the sync status). A `401` signs out the current session; other error responses except `429` show the error's `detail` (`errorDetail()`), or "Sync failed" when the body isn't the backend's JSON (e.g. a gateway's HTML page), and invoke the callback too, so the red line appears at once; before #50 such errors showed nothing. It converts the last sync timestamp into relative text and recomputes it and N every 15 seconds.

The component explicitly handles `429`, although the current backend sync route does not return `429` itself.

## 10. Frontend/backend contract notes

The current implementation has several important contract details and inconsistencies:

1. **Frontend types are generated:** `frontend/types/api.ts` comes from the backend's OpenAPI schema (`npm run gen:api`), and `types/matches.ts` only renames its schemas, so the frontend's `Match` has exactly the fields `MatchSchema` sends. CI regenerates the file and fails if it differs from the committed one.
2. **Schema naming relies on aliases:** Backend code uses `match_id` (and `id` on teams and competitions) internally, while responses and the OpenAPI schema use the alias `external_id`. The generated types follow the schema, so a serialization change that dropped the aliases would change `types/api.ts`, fail CI until regenerated, and then fail `tsc` wherever the frontend reads `external_id`. `test_main.py` also checks the schema against a real `GET /matches` response.
3. **Sync route authentication differs:** `POST /api/matches/sync` requires a valid bearer JWT; the frontend sends its current token. `GET /api/matches/sync/status` remains public and returns the last synchronization time, the freshness indicator and `status` (not `last_error`); the frontend shows `PARTIAL` and `FAILED` as a warning under the refresh button.
4. **PostgreSQL-specific upsert:** The completion toggle picks the Postgres or SQLite `insert` from the session's dialect (§3), so it runs the same on both. The synchronization code imports `sqlalchemy.dialects.postgresql.insert`, so the production sync path is designed for PostgreSQL. A SQLite database is the default application database, but SQLite execution of these statements is not equivalent to the PostgreSQL dialect. The tests run them on both (CI runs the suite on Postgres too). Since #31 no upsert sets `id`, so Postgres's id sequences advance (§7).
5. **Alembic URL behavior:** Online migrations use `get_settings().database_url`: the `DATABASE_URL` environment variable, else `backend/.env` (unless `PYTHON_DOTENV_DISABLED` is set). If neither sets it, `env.py` raises `DATABASE_URL is not set` instead of falling back to the local SQLite default. Offline migrations use the placeholder URL in `alembic.ini`.
6. **No explicit page-level error state:** A non-`401` failure of the first page of matches is logged and clears the list rather than showing a dedicated UI error. A failed Load More keeps the list and shows an error under the button (#67). A `401` from the match list, sync request or account deletion signs out only if the request's token is still current.
7. **Verification is modeled but inactive:** `is_verified` is stored and tested as a future concern, but account verification is not implemented.

## 11. Tests

Backend tests are under `backend/tests` and use pytest, FastAPI `TestClient`, SQLAlchemy, mocks, and a test database: a SQLite file by default, or a local Postgres when `TEST_DATABASE_URL` is set.

- `conftest.py` defines the test engine (SQLite, or Postgres through `postgres_test_db.py`), the `postgres_only` skip on SQLite, a report header naming the database, transactional sessions, sample API payloads, mock time providers (and `fixed_utc_clock(start)`, which serves a fixed time through `get_utc_clock`), authenticated headers, a persisted match fixture, and a session-wide user.
- `test_user_icons.py` covers `/users/me/icon`: no icon at first (`404`, `has_custom_icon` false); an upload is returned as sent; a second upload replaces the first (still one row, new `updated_at`); each user sees only their own icon, and one user's reset leaves the other's; `401` without a token or for a deleted account; `422` for JPEG, SVG, a URL, bad base64, non-PNG bytes, a cut-off PNG, a non-square one and sides of 8 or 1024 px; `413` over 100 KB (the old icon kept) and the exact limit; reset (repeatable); deleting the account deletes the icon; the settings response's `has_custom_icon`; and that the profile doesn't load the image (deferred). PNGs are built in the test, so no image library is needed. `test_migrations.py` covers `d73c2bf2ee28` (on Postgres also `ON DELETE CASCADE`).
- `test_login_attempts.py` covers `/token`'s brute-force protection with a fixed clock (`get_utc_clock` overridden): the 6th attempt within 15 minutes gets `429` with the right `Retry-After` and message even with the correct password, and isn't stored; login works again once the window has passed; one failure ageing out allows exactly one more attempt; a success clears the count; unknown emails are counted; a case-variant account (`bob@…` beside `Bob@…`) signing in doesn't clear the other's failures, and case variants are counted separately; other emails are unaffected; the IP is stored; a failure deletes rows older than a day; an overlong username gets `401` without a row; limits come from `Settings`; attempts in flight count against each other (`start_attempt` called 6 times before any finishes); an attempt whose row a concurrent success deleted is still refused cleanly; `Retry-After` from naive (SQLite) times and its 1-second minimum; and OpenAPI documenting `401` and `429` with `ErrorDetail`.
- `test_auth.py` covers login (success, wrong password, unknown email), the token's subject being the user's id and working on `/users/me`, `401` for tokens with an email subject, no `sub`, no `exp`, an expired `exp` or a user that doesn't exist, an old bcrypt hash signing in and being replaced by Argon2 (and not again), a failed login leaving it alone, a wrong 100-character password against a bcrypt hash giving `401`, an old account whose 96-byte password was stored cut to 72 bytes still signing in and being rehashed whole (its first 72 bytes alone then fail), an existing 6-character password still signing in, and sign-up refusing 11 characters and accepting 12, storing `created_at` from a fixed clock, and not returning it (#73).
- `isolated_process.py` (helpers, not tests) runs a fresh process with only the given variables and `.env` off (`run_isolated`), plus the paths to the backend, the repo root and `alembic`.
- `test_config.py` covers settings loading (`backend/.env` path, `PYTHON_DOTENV_DISABLED`, environment over `.env`, unknown keys ignored, defaults, `ENV`, JSON `CORS_ORIGINS`, the login limits from the environment and out-of-range values refused, `is_set`), CORS preflights from allowed and unknown origins, the absence of an `OPTIONS` route, and, in separate processes with `.env` off: the scheduled job run as the workflow runs it with only `DATABASE_URL`, its refusal without it, a clear error from the job, Alembic and the API when `DATABASE_URL` is empty, `security.py` failing without `SECRET_KEY`, and Alembic refusing without `DATABASE_URL`.
- `postgres_test_db.py` (helpers, not tests) checks `TEST_DATABASE_URL` through `app/utils/local_postgres.py` (a `postgresql` URL on `localhost`, `127.0.0.1` or `postgres`, with no query string and neither `PGHOSTADDR` nor `PGSERVICE` set, since libpq lets those override the host; else `RuntimeError` without echoing the URL), names the test database `test_<branch>` (from `git branch --show-current`; the worktree folder's name on a detached HEAD; lowercase, `[a-z0-9_]`, at most 63 characters, a longer name cut and ended with a hash of the full one) and creates it on that server if missing. The URL's own database is only used to run `CREATE DATABASE`.
- `test_postgres_test_db.py` covers that guard and naming, and (Postgres only) that preparing again reuses the existing database.
- `test_matches_service.py` runs `matches_page_query` directly for two users: each sees only their own `is_done` (`None` without a row), newest first, and `hide_done` drops only their own done matches; and oldest first, with a cursor either way, and by competition.
- `test_matches_sorting.py` covers `sort` and `competition_id` (#54): oldest first paging forward with ties by `external_id`, none skipped or repeated (and newest first unchanged, also as the default), #48's tick-between-pages reproduction oldest first, an `after_*` cursor with a time zone, the competition filter in both orders, an unknown competition giving `[]`, the filter with `hide_done` and another user's tick, a half `after_*` cursor or one that doesn't fit the sort giving `422`, an unknown `sort` giving `422`, and `GET /competitions` (`401` without a token; listed by name).
- `test_matches_search.py` covers `search` (#74): the home and the away team, by `name`, `short_name` or `tla`, any case; `%` and `_` matched literally (`e_s` doesn't find `Chelsea`); empty or blank means no search, and the text is trimmed; 51 characters is a `422`, 50 isn't, and so is a NUL character; with `competition_id` and `hide_done`; Load More pages in both orders, with ties, continue the same search; and, on the query itself, a match with no home team found through its away team.
- `test_matches_dates_and_count.py` covers `date_from`/`date_to` and `GET /matches/count` (#80): the start included and the end not, one whole UTC day, each alone, a time zone compared in UTC; a backwards or empty range (also the same instant in two zones) and a malformed date are `422` on both routes; with `competition_id`, `search` and `hide_done`; Load More staying inside the range in both orders; the count equal to every page of the list added up, for each filter; `hide_done` counting only the current user's ticks; `401` without a valid JWT; the list's `422`s on the count; `0` for no matches; a date whose UTC time is out of range is a `422`, not a `500`; `utc_date` is sent with `Z` and a cursor built from it continues the list; and a database error on either route is a logged `500` without its text.
- `test_matches_paging.py` covers `GET /matches` paging by cursor (#48): ticking a match with `hide_done` between pages skips nothing (the issue's reproduction), matches at the same time page by `external_id` with none skipped or repeated, another user's ticks shift nothing, half a cursor is a `422`, a cursor with a time zone means the same UTC time, and a cursor past the oldest match gives `[]`.
- `test_explain_matches.py` covers `explain_matches`' guard (refuses non-Postgres, non-local hosts, a query string, a set `PGHOSTADDR`/`PGSERVICE`, and databases not named `explain_*`, without echoing the URL; `main` checks before connecting), that it explains the route's own query (first page, and a Load More page with a cursor; oldest first with a competition), and (Postgres only) a small seed and explain in a throwaway `explain_<hash>` database, the Load More page reading the index from the cursor (`Index Cond: (utc_date <=`, and `>=` oldest first), for all five pages (newest and oldest first, first page and Load More, and one competition).
- `test_compose.py` reads `docker-compose.yml` without Docker: every tracked top-level entry of `frontend/` is mounted into the frontend container or listed as not needed, no service mounts a `.env` file or a whole `backend/`/`frontend/` folder or uses `env_file`, every port is published on 127.0.0.1, and there is no fixed project name.
- `test_seed_dev.py` covers `seed_dev`'s guard (refuses non-Postgres, non-local hosts including `postgres`, a query string, a set `PGHOSTADDR`/`PGSERVICE`, without echoing the URL; accepts `localhost`, `127.0.0.1`, `db`; `main` checks before connecting), the seeded rows (external ids from 990101, matches pointing at the seeded teams) and their dates for a fixed clock, that a second run the same day changes nothing and the next day moves the dates without adding rows, and that `GET /matches` lists all 30 newest first.
- `test_football_api.py` covers token requirements (explicit or from settings), competition validation, request construction, date defaults, rate limiting, API errors, extraction of nested data, preservation of extra score fields, all-competition aggregation, a failed competition returned in `failed`, and `AllCompetitionsFailedError` when all eight fail (every competition still requested; the message has the first error and no token).
- `test_models.py` covers model timestamp defaults: `created_at` per insert (ORM and Core), `last_updated` moving on each change and not on a repeated status, including through the toggle route. It patches `datetime` in `app.models` to control the clock.
- `test_migrations.py` runs Alembic for real in a separate process with only `DATABASE_URL`, on a SQLite file and, when the run uses Postgres, a fresh `test_migrations_<hash of the test database's name>` database on the same local server (force-dropped afterwards): migration `aa4f28ec7f28` deletes duplicate `user_matches` rows keeping the highest `id`, adds the constraint and index, downgrades and upgrades again; migration `b7e3c9d2a4f1` creates `login_attempts` and its two indexes, and drops them (with rows in it) on downgrade; migration `48b3ee4b29cf`, on rows stored the old way (`id` = API id: teams 1, 5, 57, competitions 2002, 2021), makes the next team and competition inserted without an id get 58 and 2022 (1 and 1 on empty tables), and its downgrade and a second upgrade succeed, and (Postgres only) it fails and stays unapplied when `teams` has no id sequence; migration `e4a7c2b9f031` adds `users.created_at` leaving an existing user's `NULL`, and its downgrade drops the column and keeps the users; and `alembic check` finds no difference between `models.py` and the schema the migrations build.
- `test_main.py` covers root and health endpoints, match serialization, user-specific completion state, authentication requirements, pagination/filtering, the `limit` bounds and a malformed cursor, validation formatting, sync execution modes, sync freshness, Lambda failures, the direct sync's answer for each outcome with the real `perform_sync()` and a mocked API (`SUCCESS` unchanged; `FAILED` is a `500` that keeps `perform_sync`'s own `last_error`; `PARTIAL` says matches were skipped; `FRESH` from a race), status responses (including `PARTIAL` without the error text), each router's routes appearing once under its OpenAPI tag, and the OpenAPI schema the frontend types come from: alias names (`external_id`, never `match_id` or `id`), fields with defaults required in response schemas but not in request bodies, every key of a real `GET /matches` response (match, team, competition, score) described by it, and the error bodies (#47): the error statuses each route documents (all `ErrorDetail`; a new route must be added to the test's list), FastAPI's `HTTPValidationError`/`ValidationError` gone, the schema built once, real `422`, `400`, `401` and `404` bodies matching `ErrorDetail`, and a made-up `ErrorBodiesFastAPI` app with a query parameter and a bearer dependency getting `422` and `401` as `ErrorDetail` without declaring them. Sync tests patch the helpers where the sync router imports them (`app.api.routes.sync.perform_sync`, `.get_sync_freshness`, …) and `boto3.client` globally.
- `test_security.py` covers Argon2id hashing with the configured settings, password verification, random salts, `verify_and_update_password` (no update for a current hash; a bcrypt hash, a hardcoded one of a made-up password, verifying and getting an Argon2 replacement; Argon2 with pwdlib's default settings upgraded; a long password against its old truncated bcrypt hash verifying and being rehashed whole; a wrong long password counting as wrong; an unknown hash counting as wrong and logged with the user id but not the hash; `HashGenerationError` propagating), JWT claims (`sub` is the id), the 24-hour default and custom expiry, and signature rejection. `conftest.py`'s `auth_headers(email)` signs a token for that user's id (a made-up id when there's no such user).
- `test_sync_db.py` covers date selection (on the test database: the default with no matches, else the latest match minus the lookback), PostgreSQL upsert statement shape, the upserts run for real (a second `upsert_match` with the same `external_id` updates the row in place; teams and competitions are renamed; no upsert sets `id`, and a match points at its teams' and competition's internal ids, also after an update changes its home team; on Postgres, a team and a competition added without an id after a sync don't collide with the synced rows, #31), database failures, event-source routing, session cleanup, sync success/failure metadata with mocks, fresh-data short-circuiting, and the no-close behavior of `perform_sync()`. It also runs `perform_sync()` for real with a mocked API (on SQLite and Postgres): a match the database refuses (a nameless team, a missing date) or that fails in Python is skipped with its own teams and competition rolled back, the matches before and after it are stored, and the sync records `PARTIAL` with every skipped id; a clean run records `SUCCESS` with no error; a failed competition makes it `PARTIAL` (with skipped matches too, both in `last_error`), and `AllCompetitionsFailedError` or no token makes it `FAILED`; what `perform_sync()` returns matches what it records, and `FRESH` when it doesn't run; and `skipped_summary()`'s and `failed_competitions_summary()`'s text, fallback and length cap. `SYNC_ALERT_PATTERN` copies the CloudWatch metric filter behind the sync email alert (#37, [sync_alerts.md](hosting/sync_alerts.md)): skipped matches, a failed competition, a failed sync and an error escaping `perform_sync()` each log one line it matches, a clean or fresh run (with `sync_data()`'s start and finish lines) logs none, and the doc holds the same pattern, so rewording a log line fails a test instead of silently silencing the alert.
- `test_sync_service.py` covers missing, stale, fresh, boundary, naive-datetime, create/update, last-run time and status metadata behavior, and (Postgres only) that `last_run_at` comes back timezone-aware with the same instant.
- `test_user_matches.py` covers one row per (user, match): toggling repeatedly through the route, `set_match_done` creating then updating, other users' rows untouched, the database refusing a duplicate row (`IntegrityError`; on Postgres naming the constraint), and refusing an unsupported dialect.
- `test_user_interactions.py` covers ORM relationships between users, matches, and user-match rows.
- `test_user_logic.py` covers account creation, duplicate/short-password validation, completion toggling, missing matches/users, per-user isolation, profile access, deletion, cascade behavior, settings changes, and the currently non-enforced verification concept.

The fixtures use a session-scoped database (all tables dropped and recreated at the start of each run) and function-scoped transactions. `db_session` follows SQLAlchemy's recipe for test suites (`join_transaction_mode="create_savepoint"`): `commit()` and `rollback()`, by the test or by the code under test (routes through `client_with_db`, `perform_sync()`), only end a SAVEPOINT inside the test's transaction, so they can't commit for real or end it early. On SQLite, two listeners on the test engine (`connect`: the driver's own transaction handling off; `begin`: emit `BEGIN`) are SQLAlchemy's documented fix for the pysqlite driver, without which `RELEASE SAVEPOINT` would commit for real. On Postgres, connections use the UTC time zone, as production does. `override_settings(**fields)` serves a custom `Settings` to routes that take `Depends(get_settings)` (the sync route), e.g. `override_settings(env="production")`. The transaction is rolled back after each test, while the shared test user is inserted once for the session.

CI (`.github/workflows/ci.yml`, `backend` job) installs `requirements-dev.txt`, runs `ruff check`, `ruff format --check` and `mypy` (each step runs even if an earlier one failed, so one run shows every problem), then runs the whole suite on every pull request and push to `main` with the same command and variables as CLAUDE.md, on Python 3.13: once on SQLite, then again on a `postgres:16` service with `TEST_DATABASE_URL`. Both runs are steps of the one `backend` job, because the `main` ruleset requires a check with exactly that name. The backend deploy workflow calls `ci.yml` with `backend_only` and runs the same job before deploying (shown there as `test / backend`). The `frontend` job checks that `types/api.ts` is up to date (it sets up Python 3.13 and installs `backend/requirements.txt`, the runtime list, which is enough to generate the schema), type-checks, lints (an ESLint error fails the job), runs the frontend tests and builds.

### Frontend tests

`frontend/tests/` holds component tests: Vitest in jsdom (`vitest.config.mts`), React Testing Library and `user-event`, with [MSW](https://mswjs.io) faking the backend at the `fetch` level. `npm test` runs them.

- `setup.ts` starts the MSW server when it is imported, not in `beforeAll`: `lib/api.ts`'s openapi-fetch client keeps the `fetch` it finds when it loads, so MSW must patch `fetch` first. A request with no handler fails the test (`onUnhandledFrame: 'error'`). After each test it unmounts, resets the handlers and clears `localStorage`.
- `server.ts` has the server (no default handlers: each test declares the responses it expects with `server.use()`), `API` (the made-up `NEXT_PUBLIC_API_URL` from `vitest.config.mts`), `makeMatch()` (a made-up `GET /matches` item) and `signIn()` (a saved token and a `GET /users/me` that accepts only it; its profile takes an optional `hide_scores` and `email`). `helpers.tsx` has two test components: `TokenProbe` shows the context's `token`, `hideScores`, `isLoadingSettings` and `email`, and `HideScoresSwitch` flips the setting.
- `MatchCard.test.tsx` covers the competition's full name (no tooltip), the optimistic tick (the box is ticked while the request is held, and posts `is_done=true` to `/matches/<external_id>/status`), the revert on a `500`, the revert and sign-out on a `401`, a revealed score hidden again when "Hide Scores" is turned back on, and the full team name shown and used in the label when the short name is missing.
- `UserLogin.test.tsx` covers sign-up (`POST /users`, then `POST /token` as a form, then `GET /users/me`, ending signed in), the user's "Hide Scores" setting loaded after sign-in, and a `422` `detail` shown with the user still signed out.
- `UserContext.test.tsx` covers a saved token kept with `hide_scores` and `email` loaded (no email while loading), the email kept when Hide Scores is switched and dropped on sign-out, no email after a Hide Scores click made before the profile loads until `/users/me` answers, a `401` from `/users/me` signing out, no request without a saved token, another tab signing out, a second user's settings (and email) not mixed with the first's while they load, and a failed settings save for the previous token neither overwriting the next user's settings nor signing them out.
- `AccountMenu.test.tsx` covers the account menu: closed at first, it opens to "Signed in as", the email, Add Icon, Delete Account and Sign Out, and closes again; with an icon its button still shows the email's first letter, and the menu has Change Icon and Reset Icon; a click outside or Escape closes it, Escape with focus back on the button; Sign Out signs out; Delete Account closes it and calls the page's handler; Add Icon closes it and the cropper still opens over the page; after Reset Icon focus is on Add Icon, and a failed reset's error is gone when the menu reopens.
- `IconControls.test.tsx` covers the user's icon with `TabIcon`, `IconControls` and the context: the icon on the tab (one `<link rel="icon">` with the data URL), pointed at `NO_ICON` (not removed) after signing out, and added after the layout's own `NO_ICON` link so the browser uses it; no request and no tab icon for a user without one, or for a profile without `has_custom_icon` (an older backend); a failed icon request leaves no icon and doesn't sign out; Add Icon (Change Icon once there is one) opens the cropper as a circle, Save uploads the cropped data URL with the JWT, closes it, shows the icon on the tab and frees the picked picture; Square crops a square; a new upload replaces the icon shown; the cropper focuses Cancel and Escape closes it; Cancel uploads nothing; a refused upload (`413`) shows the backend's message and keeps the pop-up open; a picture that can't be drawn says so; a `401` signs out, and one for a token no longer current shows "Your session has expired" instead of staying on "Saving…"; Reset Icon takes the icon off the tab and hides itself, and a failed reset keeps it and shows the error. jsdom can't load pictures or draw on a canvas, so `react-easy-crop` and `cropToPng` are stand-ins there: the real drawing was checked by hand in Chrome (a 128×128 PNG of about 5 KB with transparent corners for Circle). `server.ts`'s `signIn({ icon })` makes the profile say the user has an icon and answers `GET /users/me/icon` with it.
- `layout.test.ts` covers the root layout's metadata: the tab title is "Matches Queue", not the starter's (#77), and the icon is `NO_ICON`, not `/favicon.ico`. It stubs `next/font/google`, which only works inside Next.js's compiler.
- `Select.test.tsx` covers `Select`: still a native, labelled `<select>` that changes value and calls `onChange`, with the browser's arrow hidden, room for its own chevron, and the chevron hidden from screen readers (#77).
- `api.test.ts` covers `errorDetail`: a string `detail` returned; `undefined` for a non-string `detail` (FastAPI's default list), a body without `detail`, a text body, `undefined` and `null`.
- `RefreshButton.test.tsx` covers what the button says for each sync status (#50): "Data Up to Date" only after `SUCCESS`, "Retry in N min" after `FAILED` or `PARTIAL` (with the warning line), "Retry shortly", "Syncing..." for `IN_PROGRESS`, and pressable again once not fresh; and pressing it: the message of a partial sync shown with the bearer token sent, a `500`'s `detail` shown, a non-JSON `502` shown as "Sync failed", each followed by the reload callback.
- `page.test.tsx` covers the header: the user's own icon on both sides of the "Matches Queue" header (#77), and no image there (the account menu's button showing the email's first letter, and Add Icon but no Reset Icon in the menu) for a user without one; the signed-in email in the account menu, not under the title, with its tooltip, and gone after signing out (#73); "Hide Completed": one `GET /matches?hide_done=true`, the done match hidden, and a match ticked done while it's on disappearing at once; and paging (#48), with a fake backend that pages by cursor: ticking a match and pressing Load More skips none, and Load More sends the last fetched match as the cursor (here one ticked and hidden since); sorting and filtering (#54): "Oldest first" sends one `GET /matches` with `sort=date_asc` and shows the oldest match first, Load More oldest first sends an `after_*` cursor and skips none, a picked competition is sent as `competition_id` and "All competitions" drops it, and a failed `GET /competitions` leaves the filter out while the matches still load; a late answer for the previous competition doesn't replace the list, a late newest-first Load More isn't appended after a switch to oldest first (and Load More is enabled again), and signing out resets the sort and competition for the next sign-in; Load More itself (#67): with Hide Completed on, ticking every loaded match keeps it and it loads the next page, a `500` or a network error keeps the list and shows the error and a retry works, a sort change clears the error, a `401` signs out, and it is hidden after a short last page and with a short first page; searching (#74): typing ` bir ` sends one `GET /matches` with `search=bir` and no cursor and shows only that team's match, clearing the box shows every match again, Load More keeps `search`, a search with no result says `No matches for "zzz".`, and a longer search names itself only once its own (held) answer is in, an empty list says "No matches." but a failed first page doesn't, and signing out clears the search for the next sign-in; dates and the count (#80): From and To send the start of the local From day and of the day after To to both `GET /matches` and `GET /matches/count`, a 20:00 kick-off in New York on 6 Dec (01:00Z on 7 Dec) is in "6 Dec", clearing a box drops its parameter, a day picked past the other box's moves it along, a year still being typed (`0002`) sends nothing, Load More keeps the dates and the line goes from "Showing 20 of 25" to "25 of 25" with no second count, ticking with Hide Completed on lowers the count at once, a late count for a previous search is ignored, after Refresh Data the old list's length isn't shown over the new total while page 1 reloads, a failed count leaves the line out, and signing out clears the dates. Each page test's fake backend answers `GET /competitions` and `GET /matches/count` (its `filterRows()` applies `hide_done`, `search` and the dates as the backend does), since a request without a handler fails the test. `vitest.config.mts` sets `TZ` to `America/New_York`, so the local-day conversion is tested in a zone that isn't UTC (CI's) whatever machine runs the tests.

## 12. Configuration and runtime requirements

### Backend settings

All backend configuration is the `Settings` class in `backend/app/config.py` (pydantic-settings). Code reads it with `get_settings()`, which builds it once per process and caches it; routes that need it take `Depends(get_settings)` so tests can override it. Nothing calls `load_dotenv()` or reads `os.environ` for configuration.

Where values come from, highest priority first:

1. Environment variables (names are case-insensitive). In AWS, the Lambda configuration; in the scheduled job, the workflow's `env:`.
2. `backend/.env`, found by absolute path from `config.py`, so it's the same file whether the process starts in `backend/` (uvicorn), the repo root (Alembic, the scheduled job) or elsewhere. It isn't in the Lambda image. Keys that aren't settings (e.g. `SUPABASE_URL`) are ignored. Unlike `load_dotenv()`, its values are not copied into `os.environ`.
3. The defaults below.

If `PYTHON_DOTENV_DISABLED` is set to `1`, `true`, `t`, `yes` or `y` (any case), `backend/.env` is not read at all; this is what the test command relies on.

| Variable | Default | Used by |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./soccer_tracker.db` | `database.py`, which raises at import if it's set but empty (how a missing GitHub Actions secret arrives). The scheduled job and Alembic refuse to run if it isn't set (`Settings.is_set`); `sync_db`'s CLI refuses SQLite. |
| `SECRET_KEY` | none | `utils/security.py`, which raises `RuntimeError` at import when it's empty. Optional in `Settings` so code that only needs the database can import without it. |
| `FOOTBALL_DATA_API_TOKEN` | none | `FootballAPIClient`, which raises `ValueError` when constructed without a token passed in or set. |
| `ENV` | `local` | `production` (any case) makes `POST /api/matches/sync` invoke the worker Lambda (`Settings.use_lambda_for_sync`). |
| `LAMBDA_FUNCTION_NAME` | `soccer-match-tracker-sync-worker` | The Lambda invoked for sync in production. |
| `CORS_ORIGINS` | the four origins in §3 | `CORSMiddleware`. From the environment, a JSON list: `CORS_ORIGINS='["https://a.example","https://b.example"]'`. Replaces the defaults, doesn't add to them. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` (24 hours) | JWT lifetime in `utils/security.py`. |
| `LOGIN_MAX_FAILURES` | `5` | Failed sign-ins for one email within the window before `POST /token` answers `429` (§3). At least 1. |
| `LOGIN_WINDOW_MINUTES` | `15` | That window. 1 to 1440: failed attempts are deleted after a day, so a longer window would count fewer than it says. |

All settings are read once per process (`get_settings()` is cached, and CORS origins, `SECRET_KEY`, the token lifetime and the database URL are also captured at import), so a change takes effect only when the process starts: a Lambda picks it up in a new execution environment, which AWS starts after the configuration is saved.

### Logging

Backend modules log through `logger = logging.getLogger(__name__)` (#15): the routes (`matches.py`: a failed match list read; `sync.py`: a failed manual sync), `scripts/sync_db.py` (sync start, start date, each skipped match as a warning, the first with its traceback, the skipped summary as a warning, failures), `services/football_api.py` (each competition requested, the API's status, the match count; a failed competition with its traceback, then the next one) and `utils/security.py` (an unrecognised password hash, a warning). `except` blocks log the traceback (`logger.exception`; the sync's skipped matches are warnings, only the first with `exc_info`). Nothing logs the football token (a request header, never in the URL; whitespace is stripped from it, since a pasted newline makes `http.client` raise an error that quotes the header), `SECRET_KEY`, passwords or the database URL; `test_football_api.py` checks the token stays out of a failed request's log. Scripts that talk to a person at a terminal (`seed_dev`, `explain_matches`) keep `print`, and `weekly_query.py` is unchanged.

`configure_logging()` (`app/logging_config.py`) decides where records go and that `INFO` and above show. It runs at import of `app.main` (the API Lambda, uvicorn, tests, `gen-api-types.sh`) and at the start of `sync_data` (the sync Lambda and the CLI), and is safe to call twice. Locally the root logger has no handler, so it adds one (stderr, `time LEVEL logger: message`). On AWS Lambda the runtime has already attached a handler that sends each record to CloudWatch, with the root level at `WARNING`, where `basicConfig` does nothing; so it only sets the level to `INFO`, unless the function's logging configuration sets `AWS_LAMBDA_LOG_LEVEL` (JSON log format), which it then leaves alone. `boto3` and `botocore` stay at `WARNING` (otherwise a credentials line each time the sync route creates a client), and the API's Mangum handler runs with `lifespan="off"` (the app's lifespan does nothing, and Mangum would log five lines about it per request); its `mangum.http` access line (`GET /health 200`) stays. Records show in the API Lambda's log group (`/aws/lambda/soccer-match-tracker-api`) and the sync Lambda's own.

### Frontend environment variable

- `NEXT_PUBLIC_API_URL`: the `baseUrl` of the API client in `lib/api.ts`, so the base of every backend route. The frontend expects this value to be defined at build/runtime. CI builds with the placeholder `http://localhost:8000`; nothing calls it during the build.

The Node version is pinned in `frontend/.nvmrc` (CI reads it). Amplify's build image chooses its own Node version unless its build spec selects one (see the hosting tutorial).

### Commands represented by package configuration

Backend dependencies are listed in `backend/requirements.txt` (runtime) and `backend/requirements-dev.txt` (development); pytest uses `backend/pytest.ini`, ruff and mypy `backend/pyproject.toml`. Frontend scripts are defined in `frontend/package.json`:

- `npm run dev` starts Next.js development mode.
- `npm run build` creates a production build.
- `npm run start` serves the production build.
- `npm run lint` runs ESLint.
- `npm test` runs the frontend tests once (`vitest run`).
- `npm run gen:api` regenerates `types/api.ts` (`scripts/gen-api-types.sh`).

The backend can be run directly through the `if __name__ == "__main__"` block in `backend/app/main.py`, which launches Uvicorn on `127.0.0.1:8000`.

## 13. Operational summary

The simplest local workflow is `docker compose up --build` (§2, `docker-compose.yml`): Postgres, migrations, made-up data, backend and frontend, with no `.env` file. Without Docker, the frontend runs on port 3000 and calls the backend base URL configured by `NEXT_PUBLIC_API_URL`. The backend imports `app` from `backend/app/main.py`, requires `SECRET_KEY`, connects using `DATABASE_URL` or the SQLite default, and uses `FOOTBALL_DATA_API_TOKEN` when a synchronization actually reaches the external API.

For production, the backend image is built from `backend/Dockerfile` using the AWS Lambda Python 3.13 base image, normally by the `Deploy backend` workflow (§2), which the owner triggers and approves; the manual procedure in `docs/hosting/` is the fallback. The same image runs on both Lambdas (the API and the sync worker). Migrations are applied separately by the owner. Mangum exposes the FastAPI application through `handler`. With `ENV=production`, a manual sync request invokes the configured worker Lambda asynchronously; the worker can call `sync_data()` with an AWS event source and persist results using the shared database URL.

Sync problems are emailed to the owner (#37, set up in AWS by the owner, no app code): a CloudWatch metric filter on the sync worker's log group counts the lines a skipped match, a failed competition, a failed sync, a timeout or a crash writes (`Skipped`, `Couldn't fetch competitions`, `Sync failed`, `Sync run failed`, `Task timed out`, `Runtime exited`), an alarm on it notifies the SNS topic `soccer-match-tracker-sync-alerts`, and a second alarm fires when the sync worker hasn't been invoked for two hours. Setup, testing and what to do with an email: [sync_alerts.md](hosting/sync_alerts.md). The pattern depends on the wording of `sync_db.py`'s log lines; `test_sync_db.py` pins it (§11).

## 14. Source-level limitations to keep in mind

This document describes behavior visible in code; it does not claim that deployment infrastructure, secrets, external Lambda configuration, database provisioning, or domain DNS are present in this repository. Those concerns are not encoded in the application source inspected here.
