# Working with AI coding agents

The rules for agents are in [CLAUDE.md](../CLAUDE.md). The workflow:
- `/implement <issue | feature | fix: bug>`: plan → your approval → its own branch and worktree → checks → independent review → PR → walkthrough → verification. You merge. ([.claude/skills/implement/SKILL.md](../.claude/skills/implement/SKILL.md))
- `/ask <question>`: read-only answers about the code, with `file:line` references. ([.claude/skills/ask/SKILL.md](../.claude/skills/ask/SKILL.md))
- The reviewer checklist runs before every push ([.claude/agents/reviewer.md](../.claude/agents/reviewer.md)).

- Git hooks scan every commit and push for secrets ([Secret scanning](#secret-scanning)).

Decisions: [ADR-0001](adr/0001-agent-workflow.md) (the workflow), [ADR-0002](adr/0002-parallel-sessions-in-worktrees.md) (parallel sessions), [ADR-0005](adr/0005-secret-scanning-with-gitleaks.md) (secret scanning).

## CI and merging
`.github/workflows/ci.yml` runs on every pull request and every push to `main`. It has four jobs:
- `backend`: the backend tests (Python 3.13, the Lambda's version), on SQLite and then on a Postgres 16 service, as two steps of one job (a matrix would rename the required check).
- `frontend`: `npm ci`, a check that `frontend/types/api.ts` is up to date (`npm run gen:api` changes nothing), `tsc`, lint (an error fails the job; warnings don't), the component tests (`npm test`) and `npm run build` (Node from `frontend/.nvmrc`).
- `secrets`: the gitleaks secret scan of the new commits, with the same script as the git hooks ([Secret scanning](#secret-scanning)).
- `compose`: `docker compose config --quiet` (Compose accepts `docker-compose.yml`: YAML, anchors, `depends_on`), then `docker compose build` (both dev images, `backend/Dockerfile.dev` and `frontend/Dockerfile.dev`, install their packages). Nothing is started. `backend/tests/test_compose.py` checks the file's content; this checks that Docker can use it.

The PR page shows the result, or run `gh pr checks <n>`. `/implement` reports it at hand-off and waits for CI on `main` to pass before suggesting a backend deploy.

`ci.yml` can also be called by another workflow (`workflow_call`): the backend deploy (`deploy-backend.yml`) runs its `backend` job before deploying, so a change to that job changes both. Agents never trigger the deploy; you run and approve it ([github_actions_deploy.md](hosting/github_actions_deploy.md)).

**Required checks** ([ADR-0003](adr/0003-ci-required-before-merge.md)). Merging to `main` deploys the frontend, so `backend`, `frontend`, `secrets` and `compose` must pass before GitHub allows a merge. GitHub enforces this with a repository **ruleset** that you set up once (the checks must have run at least once so GitHub can suggest them; they ran on #28):
1. GitHub → the repo → **Settings** → in the sidebar, **Rules → Rulesets** → **New ruleset → New branch ruleset**. (**Settings → Branches → Add branch ruleset** opens the same form.)
2. **Ruleset name**: `main`. **Enforcement status**: Active.
3. **Bypass list** → Add bypass → **Repository admin** (Always allow). Without this, rulesets block admins too: no emergency merges, and no direct pushes to `main` (which nobody should do anyway: CLAUDE.md).
4. **Target branches** → Add target → **Include default branch**.
5. **Rules**: keep the defaults (Restrict deletions, Block force pushes). Tick **Require status checks to pass** → **Add checks** → `backend`, `frontend`, `secrets` and `compose` (source: GitHub Actions; `secrets` (#36) and `compose` (#51) were added later: in an existing ruleset, edit it and add them the same way). Leave **Require branches to be up to date before merging** unticked (ADR-0003 says why: the run on `main` after each merge catches two PRs that only break together).
6. **Create**. Check: `gh api repos/{owner}/{repo}/rules/branches/main` lists a `required_status_checks` rule (it printed `[]` before), and an open PR with a failing check shows Merge as blocked, with only the admin bypass left.

When you bypass in an emergency, say why in the PR.

(The older "Add classic branch protection rule" works too and lets admins bypass by default, but rulesets are what GitHub now recommends and can be inspected with the command in step 6.)

## Secret scanning
The repo is public and agents commit often, so gitleaks (its default rules: AWS keys, GitHub tokens, private keys, generic API keys, …) checks every change before it can leave your machine, and again in CI ([ADR-0005](adr/0005-secret-scanning-with-gitleaks.md)).

**Setup, once per machine:**
```bash
brew install gitleaks                     # then: gitleaks version  → 8.x
git config core.hooksPath .githooks       # in the main folder; scripts/worktree.sh new also does this
```
The setting lives in the shared `.git/config`, so it covers the main folder and every worktree. Each one runs the hooks from its own checked-out branch, so a worktree on a branch made before the hooks existed has none until it merges `main`.

**What runs** (all through `scripts/hooks/gitleaks.sh`):

| When | Hook | Scans |
|---|---|---|
| `git commit` | `.githooks/pre-commit` | the staged changes |
| `git commit` | `.githooks/commit-msg` | the commit message |
| `git push` | `.githooks/pre-push` | every commit being pushed that the remote doesn't have yet: its changes (merge conflict resolutions included) and its message, so it catches `--no-verify` commits |
| `/implement` and the reviewer, before every push | by hand | `sh scripts/hooks/gitleaks.sh range origin/main..HEAD` |
| every pull request and push to `main` | CI's `secrets` job | a PR's commits that `main` doesn't have (`<head> --not origin/main`), or the commits pushed to `main` (`<before>..<after>`) |

A finding blocks the commit or push and prints only the rule ID, file, line and fingerprint, never the value (agents' output is logged):
```
gitleaks: possible secret in the staged changes (values not shown):

  aws-access-token  cfg.py:1  (fingerprint cfg.py:aws-access-token:1)
```
The scripts fail closed: without gitleaks, with a range git can't read, when gitleaks errors, or when a `.gitleaks.toml` or the `GITLEAKS_CONFIG` variables would replace the default rules, they block. To scan the whole history (every branch, changes and messages) yourself: `sh scripts/hooks/gitleaks.sh range --all` ("no secrets in commits --all" when clean; it was clean when the hooks were added). Use the script rather than plain `gitleaks git`, whose output shows the matched line.

**When it blocks:**
- A real secret: remove it and commit again. If it's already in a commit (pushed or not), rotate it (a new database password, `SECRET_KEY` or token) and ask before rewriting history; agents never do either.
- A false positive (e.g. a fake key in a test): prefer changing the test value. Otherwise add `# gitleaks:allow` at the end of that line, or put the finding's fingerprint (from the output) on its own line in `.gitleaksignore` at the repo root, and say why in the PR. In a commit message, reword it instead (a message finding names the commit, e.g. `github-pat  message of commit 7844e4aa`); if that commit already exists, rewording means rewriting history, so agents ask the owner.
- Don't use `--no-verify`. If you do, the pre-push hook still scans those commits' changes and messages.

**In CI.** Hooks are local, so they don't run for commits made in GitHub's web editor, by a cloud agent, or in a clone without `core.hooksPath` or gitleaks. The `secrets` job in `ci.yml` runs the same script on GitHub, so its public log has the same value-free output. It is a backstop, not a replacement: **a finding in CI means the secret is already on GitHub, so rotate it**, whatever happens to the PR. It downloads a pinned gitleaks release (`GITLEAKS_VERSION`) and checks it against `GITLEAKS_SHA256` before running it; to upgrade, change both, taking the hash of `gitleaks_<version>_linux_x64.tar.gz` from that release's `gitleaks_<version>_checksums.txt` (`gh release download v<version> -R gitleaks/gitleaks -p '*checksums.txt'`). Keep it at the version `gitleaks version` prints locally, so CI and the hooks use the same rules. A false positive is handled as above (`.gitleaksignore` or `gitleaks:allow` in the branch); the job reads `.gitleaksignore` from what it checks out (on a pull request, the branch merged with `main`), so an entry added in the PR applies to that PR's run. The same goes for the script: a PR runs its own `scripts/hooks/gitleaks.sh`, so a PR that changes it or `.gitleaksignore` could weaken its own scan. The job catches accidental leaks; changes to those files still need a careful review (`.claude/agents/reviewer.md` §1).

gitleaks' default rules don't know this repo's own formats (a Supabase URL with a password, a hex `SECRET_KEY`), so the reviewer still reads the diff for those (`.claude/agents/reviewer.md` §1).

### Testing the hooks
After changing `.githooks/` or `scripts/hooks/`, check them in a throwaway repo, never by staging a fake secret here (one slip commits it). Paste the block below into a terminal at the root of the folder whose hooks you're testing (e.g. a worktree). It runs as one bash script that stops unless it's inside its temp repo, and deletes that repo at the end. The key and token are random, made up at run time, and appear nowhere in the repo.
```bash
bash <<'EOF'
W=$(git rev-parse --show-toplevel) || exit 1
T=$(mktemp -d) || exit 1
trap 'cd / && rm -rf "$T"' EXIT
cd "$T" && git init -q --bare remote.git && git init -q -b main repo && cd repo || exit 1
[ "$(git rev-parse --show-toplevel)" = "$(pwd -P)" ] || { echo "not in the temp repo; stopping"; exit 1; }
git config core.hooksPath .githooks && mkdir scripts && cp -R "$W/.githooks" . && cp -R "$W/scripts/hooks" scripts/ || exit 1
git remote add origin ../remote.git && git add -A && git commit -qm init && git push -q origin main || exit 1
KEY="AKIA$(LC_ALL=C tr -dc 'A-Z2-7' </dev/urandom | head -c 16)"
TOKEN="ghp_$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 36)"
echo "== 1. key in staged changes"; echo "k = \"$KEY\"" > s.py && git add s.py && git commit -q -m "add s"
echo "== 2. token in commit message"; git reset -q s.py && echo a > a.txt && git add a.txt && git commit -q -m "chore: $TOKEN"
echo "== 3. both, committed with --no-verify, then pushed"; git add s.py && git commit -q --no-verify -m "chore: $TOKEN" && git push -q origin main
echo "== 4. clean commit and push"; git reset -q --hard origin/main && echo ok > ok.txt && git add ok.txt && git commit -q -m ok && git push -q origin main
echo "== 5. unreadable range"; sh scripts/hooks/gitleaks.sh range nosuch..HEAD
EOF
```
Expected, step by step:
1. Blocked: `aws-access-token  s.py:1`.
2. Blocked: `github-pat  line 1`.
3. The commit goes in (the hooks are skipped), the push is blocked: `aws-access-token  s.py:1  commit <sha>` in the changes and `github-pat  message of commit <sha>` in the messages, with the same commit, then `failed to push`.
4. Passes: "no secrets" from each of the three hooks.
5. Blocked: git can't read the range.

Wrong: the key or token appearing anywhere in the output, a blocked step that succeeds, "no secrets" in steps 1–3, or "not in the temp repo". If you changed the output or a fail-closed check, also try what you changed (e.g. a `.gitleaks.toml` in the temp repo, or `PATH=/usr/bin:/bin` before a commit for a missing gitleaks).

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
| Git hooks setting (`core.hooksPath`, in `.git/config`) | ✓ | the hooks themselves come from each branch's `.githooks/` |
| `frontend/node_modules` | | ✓ (`npm ci`) |
| Test database | | ✓ (`backend/test_db.sqlite`, recreated each test run) |
| Postgres test database (`TEST_DATABASE_URL`) | the server | ✓ (`test_<branch>` on it, created if missing, recreated each run) |
| Local Postgres (dev server) | ✓ | |
| Dev servers, ports 8000 and 3000 | one session at a time | |
| Docker Compose stack (`docker compose up`), ports 5434, 8000 and 3000 | one session at a time (the ports), also excluding the dev servers | ✓ its own containers and database volume (named after the folder) |

The Compose stack ([local_testing.md](backend/local_testing.md#run-the-whole-app-with-docker-compose)) has no fixed project name on purpose. Compose names it after the folder it starts in, so a second worktree's `docker compose up` starts a stack of its own, which fails at once with `Bind for 127.0.0.1:5434 failed: port is already allocated`: the operating system gives a port to one process only, so two sessions starting at the same moment can't both get it. With a fixed name, the second `up` would instead recreate the running stack's containers with its own folder's code, quietly changing what the first session is testing. Before `up`, check `docker compose ls` (it shows the folder whose stack runs) and `lsof` for ports 8000 and 3000; never stop another session's stack. Before removing a worktree that ran the stack, run `docker compose down -v --rmi local` in it, or its database volume and its images (about 2 GB) stay behind (`docker volume ls`, `docker images`). `scripts/worktree.sh remove` warns when they did, and prints the command that removes them; it doesn't delete them itself.

A local Postgres server for the tests (`docs/backend/local_testing.md`) is shared too, but each test run drops all tables in its database, so `conftest.py` gives every branch its own: the branch `feature-league-filter` uses `test_feature_league_filter`. Two sessions on different branches can run the Postgres tests at once; two runs on the same branch can't. These databases stay on the server after a worktree is removed; `docker stop test-postgres` removes them all.

Because the venv is shared, a branch that changes `backend/requirements.txt` or `backend/requirements-dev.txt` changes it for everyone once installed; reinstall from `main` (`venv/bin/pip install -r backend/requirements-dev.txt`) after that branch is merged or dropped.
