# ADR-0005: Scan every commit and push for secrets with gitleaks, in plain git hooks

- Status: accepted
- Date: 2026-12-10

## Context
The repo is public and local files hold real secrets (`DATABASE_URL` with the database password, `SECRET_KEY`, `FOOTBALL_DATA_API_TOKEN`). Agents commit often, and until now the only guard was the reviewer reading the diff (`.claude/agents/reviewer.md` §1). A secret that reaches GitHub is exposed at once and must be rotated. Several agent sessions work at once, each in its own worktree ([ADR-0002](0002-parallel-sessions-in-worktrees.md)), so the guard has to work in all of them. budget-helper does this with gitleaks run by lefthook (its ADR-0009).

## Decision
- gitleaks with its **default rules** scans every commit's staged changes (`pre-commit`), its message (`commit-msg`), and every commit being pushed that the remote doesn't have yet (`pre-push`: its changes, with `--diff-merges=first-parent` so a merge's conflict resolution is included, and its message; this catches commits made with `--no-verify` or before the hooks were on).
- The hooks are **plain git hooks** in `.githooks/`, turned on with `core.hooksPath .githooks`. That setting is in the shared `.git/config`, and a relative path resolves in each worktree's own folder, so every worktree runs its branch's hooks. `scripts/worktree.sh new` sets it.
- All three hooks, `/implement` and the reviewer go through one script, `scripts/hooks/gitleaks.sh` (`staged`, `message <file>`, `range <git-log range>`). It prints only rule ID, file, line, commit and fingerprint, never the value or its line, because agents' output is logged. It fails closed: no gitleaks, a range git can't read (gitleaks itself exits 0 then), a gitleaks error, or a `.gitleaks.toml` blocks, and it unsets `GITLEAKS_CONFIG`/`GITLEAKS_CONFIG_TOML`, since either would replace the default rules.
- `/implement` runs `sh scripts/hooks/gitleaks.sh range origin/main..HEAD` before review and before every push, and the reviewer runs it as part of §1. The issue suggested `main..HEAD`; `origin/main` is fetched before every push, while the local `main` can lag, which adds already-merged commits to the scan.
- The one-time full-history scan uses the same script: `range --all`.
- False positives go in `.gitleaksignore` (by fingerprint) or get a `gitleaks:allow` comment, with the reason in the PR.

## Alternatives considered
- **lefthook** (budget-helper): a tidy YAML file with parallel jobs and file filters, but one more tool to install (`brew install lefthook`, `lefthook install`), and pinning its version would mean npm dependencies in the root `package.json`, which Amplify reads. For three one-line hooks it adds a tool without adding a feature. Switching later means replacing `.githooks/` with a `lefthook.yml` that calls the same script.
- **The `pre-commit` framework**: a pip install and its own YAML, and it downloads its own gitleaks build next to Homebrew's.
- **The issue's command as written** (`gitleaks git --no-banner --log-opts="main..HEAD"`): gitleaks' default output prints the secret, which would put it in the agent's log (CLAUDE.md rule 2).
- **Private-value rules** like budget-helper's `.gitleaks.private.toml`: this repo has no private names or card numbers to protect (out of scope in #18).
- **A gitleaks job in CI**: would also cover tools that don't run local hooks (e.g. a cloud agent). Not part of #18; a possible follow-up.

## Consequences
- Each machine needs `brew install gitleaks` once, and `core.hooksPath` set once (`worktree.sh new` does it). Without gitleaks, every commit is blocked with an install hint.
- Commits take about a second longer.
- Worktrees on branches made before this merged run no hooks until they merge `main`.
- The default rules don't recognize this repo's own formats (a Postgres URL with a password, a hex `SECRET_KEY`), so the reviewer still checks the diff by eye. A custom rule for those is possible later.
- Hooks are local: anything committed without them (another clone without the setting, GitHub's web editor) is caught only by review. Update (2026-12-14, #36): CI's `secrets` job runs `gitleaks.sh range` on every pull request's commits and every push to `main`, with a pinned gitleaks release checked by SHA-256 (not `gitleaks/gitleaks-action`, which has its own scan logic: no message scan, its own range, a report that can hold the value). It is a required check. A finding there is already on GitHub, so the secret is rotated either way; CI is a backstop, the hooks still come first.
