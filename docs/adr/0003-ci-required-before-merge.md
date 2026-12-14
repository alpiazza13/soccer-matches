# ADR-0003: CI on every pull request, required before merging to `main`

- Status: accepted
- Date: 2026-12-10

## Context
Until now nothing ran on pull requests; the only workflow was the scheduled `weekly-query.yml`. Merging to `main` deploys the frontend straight away (Amplify), and changes the code the scheduled job runs against production. So a broken build or a failing test was found after it went live, or not at all, unless the person merging had run every check locally. Agent sessions do run the checks, but in their own environment (local Node and Python versions, local `node_modules`), which can differ from a clean install.

## Decision
- `.github/workflows/ci.yml` runs on every pull request and every push to `main`, with two jobs:
  - `backend`: Python 3.13 (the Lambda image's version), `pip install -r backend/requirements.txt`, and the CLAUDE.md test command (`.env` loading off, throwaway SQLite database, dummy key).
  - `frontend`: Node from `frontend/.nvmrc`, `npm ci`, `npx tsc --noEmit`, `npm run lint` and `npm run build` with a placeholder `NEXT_PUBLIC_API_URL`.
- The workflow uses no secrets, a read-only token (`permissions: contents: read`) and actions pinned to commit SHAs. A new push to a PR cancels that PR's older run; runs on `main` are never cancelled, so each merge commit gets its own result.
- Lint runs with `continue-on-error` until the 4 errors already on `main` are fixed (#16). That issue makes it blocking.
- `backend` and `frontend` are **required status checks** on `main` (a repo setting the owner turns on: [working_with_agents.md](../working_with_agents.md#ci-and-merging)). "Require branches to be up to date" stays off. `/implement` merges `main` into the branch before each push, but only if `main` has moved by then, so two PRs that each pass can still break `main` once both are merged. The run on `main` after each merge catches that, and `/implement` waits for it before any backend release. Turning the setting on would force a re-merge and re-run of every open PR after each merge; not worth it for a solo repo.
- `/implement` reports `gh pr checks` at hand-off, and after a merge waits for CI to pass on the merge commit before suggesting a backend deploy or migration.

## Alternatives considered
- CI without required checks: a red ✗ still leaves Merge enabled, so the safety net depends on remembering to look. The cost of requiring them is small (an admin can bypass in an emergency).
- Blocking lint now: every run would fail on the 4 existing errors until #16. Parsing ESLint's output to fail only above 4 errors: fragile glue we'd delete soon. Leaving lint out: no lint signal at all.
- Running the tests against Postgres in CI: the tests use SQLite today; that is #6.

## Consequences
- A PR can't merge (without an admin bypass) until its backend tests pass and the frontend builds from a clean install.
- An outage or flaky install on GitHub's side blocks merging until a re-run.
- Until #16, a PR can add a lint error and still go green; the lint step's log shows it, and the reviewer checks lint locally.
- Update (2026-12-11, #16): the lint errors are fixed and lint blocks (`continue-on-error` removed; still a step of `frontend`, so no ruleset change). The `frontend` job also runs the component tests (`npm test`).
- CI's Node comes from `frontend/.nvmrc`; Amplify's Node is set separately in its build spec, so the two match only if that spec selects it (hosting tutorial, step 3).
- Python 3.13 is pinned in two places (`backend/Dockerfile` and `ci.yml`); a Lambda runtime upgrade changes both. `weekly-query.yml` still uses 3.11. Update (2026-12-13, #15, [ADR-0009](0009-backend-lint-types-and-split-requirements.md)): `weekly-query.yml` runs 3.13 too.
- Update (2026-12-14, #36): a third job, `secrets` (the gitleaks scan, [ADR-0005](0005-secret-scanning-with-gitleaks.md)), is required too; the owner adds it to the ruleset.
- Update (2026-12-14, #51): a fourth job, `compose`, validates `docker-compose.yml` (`docker compose config --quiet`) and builds the two dev images (`docker compose build`), so a change that breaks the local stack fails CI. A separate job, not a step of `backend`: it runs in parallel and the deploy (which calls `backend`) skips it. It's required too; the owner adds it to the ruleset.
