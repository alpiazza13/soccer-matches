# ADR-0002: Parallel agent sessions in git worktrees

- Status: accepted
- Date: 2026-12-10

## Context
The owner runs several `/implement` sessions at once, as in the budget-helper project. With one working folder, two sessions switch branches under each other: edits and commits land on the wrong branch, and tests run on a mix of both changes. ADR-0001 left this out to start simple; the owner wants it now.

## Decision
- Every `/implement` session works in its own git worktree, `.claude/worktrees/<branch>` (gitignored), created by `scripts/worktree.sh new <branch>` from `origin/main`. The main folder stays on `main` and is read-only for git; `/ask` sessions can run there alongside.
- A worktree shares the main folder's Python `venv/` and local env files through symlinks (and, since #20, Claude Code's `.claude/settings.local.json` if the main folder has one), and installs its own `frontend/node_modules` (`npm ci`), so a branch that changes frontend packages doesn't affect the others. Agent tests run with `.env` loading off (CLAUDE.md rule 1) on the SQLite file `backend/test_db.sqlite`, recreated each test run and relative to the folder, so each worktree has its own; only two runs in the same folder at once would share it.
- Before every commit, the session checks it's on its own branch in its own worktree.
- Only one session runs the dev servers (ports 8000 and 3000) at a time; the backend's CORS allows only port 3000.
- Branches merge `main` in before each push. Two branches that each add an Alembic migration would leave two heads, so sessions check open PRs before adding one and confirm a single head after merging `main`.
- The steps are plain git and shell, with tool shortcuts where they exist (Claude Code's `EnterWorktree`, `claude -w`), and are skipped when the tool already isolates the session (Copilot's cloud agent).

budget-helper's version (ADR-0033 there) also gives each worktree its own database tables, ports, AI limit and a lock on a shared spreadsheet. This app has none of those shared resources, so none of that is needed.

## Alternatives considered
- One session at a time: simplest, but not how the owner works.
- Separate clones per session: full isolation, but each needs its own venv and setup, and branches don't see each other locally.
- Per-worktree ports, so several dev servers can run: needs CORS changes and per-session env files, for a rare need.

## Consequences
- Starting a session costs about a minute (`npm ci`).
- A branch that changes `backend/requirements.txt` changes the shared venv when it installs; say so in the PR and reinstall after merging or abandoning it.
- Worktrees share the local database through `backend/.env`, so two sessions shouldn't run local migrations against it at the same time.
