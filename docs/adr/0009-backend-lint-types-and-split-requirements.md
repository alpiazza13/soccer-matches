# ADR-0009: ruff and mypy gate the backend; runtime and dev requirements split

- Status: accepted
- Date: 2026-12-13

## Context
The backend had no linter, formatter or type checker, so style drifted (tabs in `database.py`, unused imports, `typing.List` next to `list`) and type mistakes reached `main` unnoticed: mypy's first run found a route reading a possibly-`None` user and an upsert typed against the wrong `Insert`. One `requirements.txt` held everything, so pytest, coverage, uvicorn and alembic went into the Lambda image, and the scheduled job installed them twice a week. Errors were printed, without tracebacks. The scheduled job ran Python 3.11, everything else 3.13 (#15).

## Decision
- `backend/pyproject.toml` configures **ruff** (lint and format; line length 100; rules `E,W,F,I,UP,B,SIM,RUF`) and **mypy** (`app/`, pydantic plugin, `check_untyped_defs`, not `strict`). CI's `backend` job runs `ruff check`, `ruff format --check` and `mypy`; a finding fails the job like a failing test, so they gate merging under ADR-0003. The one-time reformat is its own commit, listed in `.git-blame-ignore-revs`.
- `app/scripts/weekly_query.py` is excluded from all three and stays as it is: it runs against production, unwatched.
- `requirements.txt` is **runtime only** (the Lambda image, the scheduled job), every package pinned, dependencies included. `requirements-dev.txt` is `-r requirements.txt` plus tests, ruff, mypy and stubs, uvicorn and alembic. The venv, CI's `backend` job and the Compose image install the dev list.
- alembic is dev only: neither Lambda runs migrations.
- Logging goes through `logging.getLogger(__name__)`, set up once per entry point by `configure_logging()`.
- The scheduled job runs Python 3.13, with its actions pinned to the same SHAs as `ci.yml`.

## Alternatives considered
- flake8 + black + isort: three tools and three configs for what ruff does alone, much slower.
- mypy `strict`, or type-checking the tests too: hundreds of annotations to add first, for little gain on a codebase this size. Tighten later, a flag at a time.
- Lint as a warning (`continue-on-error`): findings pile up unread, as the ESLint ones did before #16.
- Line length 88 (ruff's default): 388 lines over it against 112 over 100, so a much larger reformat.
- pip-tools / uv lock files: a real improvement for pins and hashes, but a new tool in everyone's workflow; the two hand-pinned files are enough for now.
- Keeping alembic in the runtime list: harmless, but ships alembic, Mako and MarkupSafe to both Lambdas for nothing.

## Consequences
- A PR with a lint, format or type error fails CI; `ruff check --fix .` and `ruff format .` fix most of them locally.
- Adding a package means choosing the file and pinning its dependencies ([requirements.md](../backend/requirements.md)). A runtime package now also needs `pip check` and an import check in a locally built image.
- The Lambda image no longer carries test or dev-server packages, and boto3's own dependencies are pinned instead of resolved fresh at each build.
- `git blame` points through the reformat only with `blame.ignoreRevsFile` set (GitHub applies it on its own).
- On Lambda, `INFO` logs now reach CloudWatch, so the sync's per-competition lines and the first skipped match's traceback show there; log volume rises a little.
