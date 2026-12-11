# Working with AI coding agents

The rules for agents are in [CLAUDE.md](../CLAUDE.md). The workflow:
- `/implement <issue | feature | fix: bug>`: plan → your approval → its own branch and worktree → checks → independent review → PR → walkthrough → verification. You merge. ([.claude/skills/implement/SKILL.md](../.claude/skills/implement/SKILL.md))
- `/ask <question>`: read-only answers about the code, with `file:line` references. ([.claude/skills/ask/SKILL.md](../.claude/skills/ask/SKILL.md))
- The reviewer checklist runs before every push ([.claude/agents/reviewer.md](../.claude/agents/reviewer.md)).

Decisions: [ADR-0001](adr/0001-agent-workflow.md) (the workflow), [ADR-0002](adr/0002-parallel-sessions-in-worktrees.md) (parallel sessions).

## CI and merging
`.github/workflows/ci.yml` runs on every pull request and every push to `main`. It has two jobs:
- `backend`: the backend tests (Python 3.13, the Lambda's version).
- `frontend`: `npm ci`, `tsc`, lint and `npm run build` (Node from `frontend/.nvmrc`). Lint doesn't block yet: the 4 errors already on `main` would fail every run. #16 fixes them and makes it blocking.

The PR page shows the result, or run `gh pr checks <n>`. `/implement` reports it at hand-off and waits for CI on `main` to pass before suggesting a backend deploy.

**Required checks** ([ADR-0003](adr/0003-ci-required-before-merge.md)). Merging to `main` deploys the frontend, so `backend` and `frontend` must pass before GitHub allows a merge. To set it up once (GitHub lists a check only after it has run at least once, e.g. on the PR that added CI):
1. GitHub → the repo → **Settings → Branches** → **Add branch ruleset** (or "Add classic branch protection rule") for `main`.
2. Turn on **Require status checks to pass**, and add `backend` and `frontend`.
3. Leave "Require branches to be up to date before merging" off (ADR-0003 says why: the run on `main` after each merge catches two PRs that only break together).
4. Save. Check: an open PR with a failing check shows Merge as blocked.

As the repo admin you can still bypass it in an emergency; say why in the PR when you do.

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
| Local Postgres (dev server) | ✓ | |
| Dev servers, ports 8000 and 3000 | one session at a time | |

Because the venv is shared, a branch that changes `backend/requirements.txt` changes it for everyone once installed; reinstall from `main` after that branch is merged or dropped.
