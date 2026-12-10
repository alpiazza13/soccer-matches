# Changelog

Changes from [ADR-0001](docs/adr/0001-agent-workflow.md) onward. Earlier history is in `git log`.

## Unreleased
- chore: **parallel `/implement` sessions** ([ADR-0002](docs/adr/0002-parallel-sessions-in-worktrees.md)). Each session works in its own git worktree (`scripts/worktree.sh new <branch>` → `.claude/worktrees/<branch>`, sharing the main folder's `venv/` and env files, with its own `frontend/node_modules`); the main folder stays on `main`. Sessions check their branch before every commit, run the dev servers one at a time, and confirm a single Alembic head after merging `main`. `scripts/worktree.sh remove <branch>` cleans up after a merge. How-to: [docs/working_with_agents.md](docs/working_with_agents.md). Steps are plain git so other tools (GitHub Copilot) can follow them. No release needed.
- chore: **the agent workflow** ([ADR-0001](docs/adr/0001-agent-workflow.md)). `CLAUDE.md` (hard rules: no production data, no secrets in output, football API free-tier limit, no deploys; commands; what every change includes), `/implement` and `/ask` skills, and the `reviewer` agent, adapted from the budget-helper project's setup. `docs/adr/` and this changelog start here. No release needed.
