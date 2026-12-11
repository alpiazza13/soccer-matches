# Working with AI coding agents

The rules for agents are in [CLAUDE.md](../CLAUDE.md). The workflow:
- `/implement <issue | feature | fix: bug>`: plan → your approval → its own branch and worktree → checks → independent review → PR → walkthrough → verification. You merge. ([.claude/skills/implement/SKILL.md](../.claude/skills/implement/SKILL.md))
- `/ask <question>`: read-only answers about the code, with `file:line` references. ([.claude/skills/ask/SKILL.md](../.claude/skills/ask/SKILL.md))
- The reviewer checklist runs before every push ([.claude/agents/reviewer.md](../.claude/agents/reviewer.md)).

Decisions: [ADR-0001](adr/0001-agent-workflow.md) (the workflow), [ADR-0002](adr/0002-parallel-sessions-in-worktrees.md) (parallel sessions).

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
