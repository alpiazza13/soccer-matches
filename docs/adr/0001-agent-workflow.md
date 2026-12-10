# ADR-0001: Work with AI coding agents through a written workflow

- Status: accepted
- Date: 2026-12-10

## Context
From this point on, changes to this repo are made with an AI coding agent (Claude Code now, possibly GitHub Copilot later). Without written rules, an agent can't know what must never happen here: touching the production Supabase database, printing secrets, using up the football-data.org free tier, or deploying. Without a fixed process, the owner can't count on reviewing a plan before code is written, or on code being reviewed before it's pushed.

## Decision
The repo holds its own agent setup, committed with the code:
- `CLAUDE.md`: the hard rules, commands, and what every change must include. It's written for any agent, not only Claude.
- `.claude/skills/implement`: plan → owner approval → branch → checks → independent review → PR → walkthrough → verification. The owner merges.
- `.claude/skills/ask`: read-only questions about the code.
- `.claude/agents/reviewer.md`: the review checklist, run before every push.
- From now on, decisions are recorded as ADRs in this folder, and changes as lines in `CHANGELOG.md`.

The files use the Agent Skills format and the `.claude/` folders, which GitHub Copilot also reads. The skills describe steps in plain language rather than one tool's commands, so they can be reused if the tool changes.

## Alternatives considered
- Shared skills in the user's home folder (`~/.claude/skills`), used by every project: one copy to maintain, but invisible in the repo, and not fitted to this stack.
- No written process: less to maintain, but nothing stops an agent from hitting production or skipping review.

## Consequences
- Commits made with an agent carry a `Co-Authored-By` line when the tool adds one (Claude Code does), so the history shows which changes came after this ADR.
- The rules must be kept up to date as the app changes (e.g. a new secret or a new deploy step goes in CLAUDE.md in the same change).
- Copilot's support for Claude-format agents is partial. If the tool changes, check that the review step still runs as an independent pass, and add an `AGENTS.md` symlink to `CLAUDE.md` if the tool doesn't read it.
