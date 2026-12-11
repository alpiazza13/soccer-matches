# Working with AI coding agents

The rules for agents are in [CLAUDE.md](../CLAUDE.md). The workflow:
- `/implement <issue | feature | fix: bug>`: plan → your approval → its own branch and worktree → checks → independent review → PR → walkthrough → verification. You merge. ([.claude/skills/implement/SKILL.md](../.claude/skills/implement/SKILL.md))
- `/ask <question>`: read-only answers about the code, with `file:line` references. ([.claude/skills/ask/SKILL.md](../.claude/skills/ask/SKILL.md))
- The reviewer checklist runs before every push ([.claude/agents/reviewer.md](../.claude/agents/reviewer.md)).

Decisions: [ADR-0001](adr/0001-agent-workflow.md) (the workflow), [ADR-0002](adr/0002-parallel-sessions-in-worktrees.md) (parallel sessions).

## CI and merging
`.github/workflows/ci.yml` runs on every pull request and every push to `main`. It has two jobs:
- `backend`: the backend tests (Python 3.13, the Lambda's version), on SQLite and then on a Postgres 16 service, as two steps of one job (a matrix would rename the required check).
- `frontend`: `npm ci`, `tsc`, lint and `npm run build` (Node from `frontend/.nvmrc`). Lint doesn't block yet: the 4 errors already on `main` would fail every run. #16 fixes them and makes it blocking.

The PR page shows the result, or run `gh pr checks <n>`. `/implement` reports it at hand-off and waits for CI on `main` to pass before suggesting a backend deploy.

**Required checks** ([ADR-0003](adr/0003-ci-required-before-merge.md)). Merging to `main` deploys the frontend, so `backend` and `frontend` must pass before GitHub allows a merge. GitHub enforces this with a repository **ruleset** that you set up once (the checks must have run at least once so GitHub can suggest them; they ran on #28):
1. GitHub → the repo → **Settings** → in the sidebar, **Rules → Rulesets** → **New ruleset → New branch ruleset**. (**Settings → Branches → Add branch ruleset** opens the same form.)
2. **Ruleset name**: `main`. **Enforcement status**: Active.
3. **Bypass list** → Add bypass → **Repository admin** (Always allow). Without this, rulesets block admins too: no emergency merges, and no direct pushes to `main` (which nobody should do anyway: CLAUDE.md).
4. **Target branches** → Add target → **Include default branch**.
5. **Rules**: keep the defaults (Restrict deletions, Block force pushes). Tick **Require status checks to pass** → **Add checks** → `backend` and `frontend` (source: GitHub Actions). Leave **Require branches to be up to date before merging** unticked (ADR-0003 says why: the run on `main` after each merge catches two PRs that only break together).
6. **Create**. Check: `gh api repos/{owner}/{repo}/rules/branches/main` lists a `required_status_checks` rule (it printed `[]` before), and an open PR with a failing check shows Merge as blocked, with only the admin bypass left.

When you bypass in an emergency, say why in the PR.

(The older "Add classic branch protection rule" works too and lets admins bypass by default, but rulesets are what GitHub now recommends and can be inspected with the command in step 6.)

## Parallel sessions
Several `/implement` sessions can run at once. Start each one in the main folder; it creates its own worktree in Phase 3. The main folder stays on `main`; `/ask` sessions can run there at the same time.

```bash
scripts/worktree.sh new feature-league-filter     # .claude/worktrees/feature-league-filter, new branch from origin/main
scripts/worktree.sh list                          # all worktrees
scripts/worktree.sh remove feature-league-filter  # after the PR is merged (run from the main folder)
```

To check a branch yourself, `cd .claude/worktrees/<branch>` and run the commands from CLAUDE.md there. Don't `git switch` in the main folder: other sessions may be using it.

What worktrees share and what each has its own:

| | Shared with the main folder | Per worktree |
|---|---|---|
| Python `venv/` | ✓ (symlink) | |
| `backend/.env`, `frontend/.env.local` | ✓ (symlinks) | |
| `.claude/settings.local.json` (Claude Code's "always allow" choices, gitignored) | ✓ (symlink, if the main folder has one when the worktree is created) | otherwise its own, deleted with the worktree |
| `frontend/node_modules` | | ✓ (`npm ci`) |
| Test database | | ✓ (`backend/test_db.sqlite`, recreated each test run) |
| Postgres test database (`TEST_DATABASE_URL`) | the server | ✓ (`test_<branch>` on it, created if missing, recreated each run) |
| Local Postgres (dev server) | ✓ | |
| Dev servers, ports 8000 and 3000 | one session at a time | |

A local Postgres server for the tests (`docs/backend/local_testing.md`) is shared too, but each test run drops all tables in its database, so `conftest.py` gives every branch its own: the branch `feature-league-filter` uses `test_feature_league_filter`. Two sessions on different branches can run the Postgres tests at once; two runs on the same branch can't. These databases stay on the server after a worktree is removed; `docker stop test-postgres` removes them all.

Because the venv is shared, a branch that changes `backend/requirements.txt` changes it for everyone once installed; reinstall from `main` after that branch is merged or dropped.
