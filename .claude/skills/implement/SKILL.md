---
name: implement
description: End-to-end workflow for building a feature or fixing a bug in this repo — read the request, check prerequisites, propose a plan (or reproduce the bug) and wait for approval, implement on a branch, run checks and an independent review, open a PR, offer a commit-by-commit walkthrough, and give the owner verification steps. Use when the owner says /implement, or asks to build a feature or fix a bug (e.g. "implement issue #12", "add a filter by league", "fix: kick-off times are an hour off").
argument-hint: "<issue number | path or name of a feature doc | feature description | fix: bug description>"
---

# /implement — feature or bug, end to end

The owner's request is in the arguments (free text). Follow the phases below **in order**. Phases marked **STOP** end your turn: wait for the owner before continuing. Never skip a STOP because the work "looks obvious".

Throughout, CLAUDE.md's hard rules apply: no production data, no secrets in output, no real football API calls without approval, no deploys.

## Parallel sessions (always on)
The owner may run several `/implement` sessions at once, all started in the main folder ([ADR-0002](../../../docs/adr/0002-parallel-sessions-in-worktrees.md)). So every session follows these rules, even when it looks like the only one:
- **The main folder stays on `main`.** Phases 0–2b run there, read-only for git: `git fetch` and `git pull` on `main` are fine; never `git switch`, commit, stash, or leave edits there. Code work happens only in this session's own worktree, created in Phase 3.
- **Every commit lands on this session's branch.** Before each commit, check `git branch --show-current` prints this session's branch and that the working folder is its worktree (`git rev-parse --show-toplevel`). If either is wrong, stop: don't commit, and don't move the changes yourself; tell the owner. This check matters most in tools that can drift back to the main folder.
- **The dev servers run in one session at a time.** The backend uses port 8000, and the frontend port 3000, which is the only origin the backend's CORS allows. Before starting one, check the port (`lsof -nP -iTCP:3000 -sTCP:LISTEN`, same for 8000; then `lsof -p <pid> -a -d cwd` shows which folder runs it). If another session holds it, tell the owner which worktree; never stop another session's server. Worktrees share the main folder's `backend/.env`, so their dev servers also share the local database. The Docker Compose stack (`docker compose up`) holds the same two ports plus 5434, so the same rule applies: check `docker compose ls` (which folder's stack runs) as well as `lsof`; a stack that loses the race fails with "port is already allocated" and starts nothing. Run `docker compose down -v --rmi local` in this worktree before removing it, if it ran the stack.
- **Migrations chain.** Alembic migrations point at the previous one (`down_revision`), so two branches that each add one create two "heads" once both merge. Before adding a migration, check open PRs for others (`gh pr list`, then `gh pr diff <n> --name-only | grep alembic/versions`) and say in the PR if one exists. After every merge of `main` into the branch, `PYTHON_DOTENV_DISABLED=1 venv/bin/alembic heads` from the repo root (it reads only the files, no database) must show exactly one head; if it shows two, stop and ask the owner.
- **Shared numbers.** Before creating an ADR, check the highest number on `origin/main` **and** in open PRs, and say in the PR if another open PR uses the next one.

## Writing for the owner
- Every question or decision you put to the owner includes **background** (where the thing is used), a **concrete example** (e.g. a realistic match record or API response), the **options with trade-offs**, and your **recommendation**. Explain jargon in plain words. A terse one-line question is not acceptable.
- Keep status updates short; put the detail where a decision needs it.

## Phase 0 — Work out what to do
1. Classify the request: **feature** (a GitHub issue, a doc under `docs/`, or a description) or **bug** (a description, an error, failing behavior, or an issue).
2. Resolve the instructions:
   - An issue number → `gh issue view <n> --comments`.
   - A path, or a loose doc name → that file, or search `docs/` (file names and headings).
   - A description → the description itself. If it's ambiguous enough that two reasonable builds would differ, ask in Phase 2.
   - Several matches or none → ask the owner which one. Don't guess.
3. Read:
   - **Always:** `CLAUDE.md` in full, and the headings of `docs/CODEBASE.md`.
   - **Feature:** the CODEBASE sections for every area the change touches (plus §8 Authentication and security if it touches routes or users), and the code and tests in those areas.
   - **Bug:** only the CODEBASE sections that describe the affected behavior, plus the code and tests around it.
   - **Other docs and ADRs:** only those that are relevant (e.g. `docs/hosting/` for deployment, `docs/backend/database.md` for migrations).
4. `git fetch` and confirm the starting point: the main folder is on `main`, clean, and up to date with `origin/main` (`git pull` if it's only behind). If it's on another branch or has uncommitted edits, don't switch or stash: another session may be using it. Report it in the Phase 2 STOP; the work itself starts from `origin/main` in a worktree either way.

## Phase 1 — Prerequisites
Work out what this task needs from the owner's machine or accounts **before** writing code, and check what you can:
- Toolchain: `venv/bin/python --version` (3.13, as in CI and the Lambda image), `gitleaks version` (8.x; without it the git hooks block every commit), the backend tests run, and `node -v` against `frontend/.nvmrc` (CI's Node; a different major version is worth mentioning, since CI may then disagree with a local run). Don't check or install the main folder's `frontend/node_modules`: each worktree installs its own (`scripts/worktree.sh new`).
- Config: which keys in `backend/.env` and `frontend/.env.local` the task needs, checked **by name only** (e.g. `grep -c '^SECRET_KEY=' backend/.env`), plus value-free checks of what matters, such as whether `DATABASE_URL` points at Supabase (yes/no). Never print values.
- Services: a local Postgres if the task needs one beyond the SQLite tests, and Docker if it touches the backend image.
- For a bug: only what's needed to reproduce it.

This phase only **finds** what's missing; fixing it happens with the owner in Phase 2b. In the Phase 2 message, include a short checklist: what's missing, why the task needs it, and which phase needs it.

## Phase 2 — Plan (feature) or reproduce (bug) — **STOP**
**Feature**: propose a plan:
- What gets built, file by file (backend routes/services/models/schemas, migration, frontend components/types), mapped to each part of the request.
- The tests you'll write, especially edge cases (another user's data, API errors, stale vs. fresh sync, time zones).
- Whether it needs an Alembic migration, and what the owner will have to run in production after merging.
- The docs that will change (CODEBASE sections, how-to docs, the README's Tech stack if a technology changes, CHANGELOG) and whether an ADR is warranted.
- Gaps or ambiguities in the request, and any additions you think are needed (say why).
- Decision questions, in the format under "Writing for the owner".

**Bug**:
1. Reproduce it first: write a failing test (or the smallest command) that shows the bug, run it, and show it failing.
2. Explain the root cause, with file:line references.
3. Propose the fix, and say whether the docs were wrong too.

Then **STOP** and wait for approval. If the owner answers questions without explicitly approving, confirm the final plan before starting.

## Phase 2b — Prerequisites, together with the owner — **STOP**
Once the decisions are settled, and before any branch or code, go through the prerequisites one at a time. Re-derive the list first: the decisions may have changed it.
1. **Do the safe local ones yourself and say so**: things that are local, non-destructive and easy to undo (e.g. `pip install -r backend/requirements-dev.txt` into the shared `venv/`). Never run `npm install` in the main folder: it can rewrite `frontend/package-lock.json` there, and the main folder must stay clean. Frontend packages are installed per worktree in Phase 3. Nothing destructive without asking.
2. **Guide the owner through the rest**, one step per message when a step depends on the one before: why it's needed, the exact edit or command, and what they should see afterwards. Edits to `.env` files and anything needing their login are the owner's to do. Suggest commands with the `!` prefix where the tool supports it.
3. **Verify each prerequisite yourself** once the owner says it's done, with value-free checks (key names, yes/no results, counts), and show the results as a table.

Then **STOP** and wait for the go-ahead. If the task needs nothing from the owner's machine or accounts, say so in one line and continue to Phase 3 without stopping.

## Phase 3 — Implement
- Create this session's worktree and move into it. Pick the branch name: `feature-<short-name>`, `fix-<short-name>` or `chore-<short-name>` (lowercase; not used by an existing branch or open PR). Then:
  1. From the main folder, run `scripts/worktree.sh new <branch>`. It creates `.claude/worktrees/<branch>` on a new branch from `origin/main`, links the shared `venv/`, the local env files and `.claude/settings.local.json` (if present), and installs the frontend packages. Show the owner its summary.
  2. Move into it, using its absolute path. In Claude Code, use the `EnterWorktree` tool with that path. In VS Code, the owner opens that folder in its own window and the session continues there. In a terminal agent, `cd` into it. From here every command runs there; never go back to the main folder to work.
  3. If the tool already isolates this session (a session started with `claude -w`, a VS Code background agent in its own worktree, Copilot's cloud agent), skip both steps and create the branch where you are with `git switch -c <branch>`. A `claude -w` worktree has no `venv/` link or frontend packages: tell the owner, and run the checks with the main folder's venv (`<main folder>/venv/bin/python`) and `npm ci` in `frontend/`.
  - If `worktree.sh new` fails partway, show the error, then clean up what it made (`scripts/worktree.sh remove <branch>`, or `git worktree remove` if the folder is half-made) before retrying.
- Follow CLAUDE.md's conventions: Pydantic at the boundary, logic in `services/`, `TimeProvider` for time, auth on every per-user route.
- Before writing a helper, `grep` once for one that already does the job, and use it. If what you need exists only as a private copy elsewhere, move it somewhere shared and use it in both places.
- Small conventional commits, each passing the checks where practical. Never commit to `main`, never force-push.
- Update the docs **in the same change** (CLAUDE.md "Every change").
- If you find the plan was wrong, or the docs contradict the code, stop and ask; don't silently pick one.

## Phase 4 — Verify and review
1. Run the checks from CLAUDE.md: the secret scan `sh scripts/hooks/gitleaks.sh range origin/main..HEAD` (from the worktree root; it must print "no secrets"), backend tests (with the two variables CLAUDE.md gives), `npx tsc --noEmit`, `npm test` and `npm run lint` with 0 errors (in `frontend/`).
2. Run an **independent review** following `.claude/agents/reviewer.md`. In Claude Code, launch it as the `reviewer` subagent. In a tool that can't launch subagents, do the review as a separate pass that strictly follows that file's checklist and output format, and tell the owner it wasn't independent. In the reviewer's prompt, include: the request, the owner's decisions from Phase 2, your design choices that deserve scrutiny, and the assumptions you couldn't verify.
3. Fix every finding you agree with, each as its own `fix:` commit (or a small group of related fixes). If you disagree with one, don't fix it; explain why in the PR and to the owner. Re-run the checks.
4. **No unreviewed code leaves the session.** Before **every push** to the PR branch (the first one, then review fixes, walkthrough additions, owner requests):
   - `git fetch origin main`, and if `main` moved, merge it in (`git merge origin/main`, never rebase). Resolve conflicts (usually `CHANGELOG.md`: keep both lines), check there's one Alembic head (see Parallel sessions), and re-run the checks. The merge commit goes through the reviewer like any other.
   - Run the secret scan again (`sh scripts/hooks/gitleaks.sh range origin/main..HEAD`). A finding blocks the push: remove the value in a new commit and tell the owner the rule ID and file. The value is in a commit already, so it's in the branch history: never push it, and don't rewrite history yourself; ask the owner.
   - Review all commits not reviewed yet, scoped to just those (`git log <last-reviewed>..HEAD`), with the same context as step 2 plus what changed and why.
   - Commits that touch **authentication, secrets/config, migrations or sync** are reviewed as soon as they're made, before more work is stacked on them.
   - Tell the owner each time which commits were reviewed and the verdict.

## Phase 5 — Pull request
`git push -u origin <branch>` and `gh pr create` with a body containing:
- **First line, when the request is a GitHub issue:** `Closes #<n>` for a feature, `Fixes #<n>` for a bug, so merging the PR closes the issue. One line per issue if the PR covers several. Leave it out when the request isn't an issue.
- **What was built**, by area (backend, frontend, migration, docs).
- **Deviations from the request**, and the owner's decisions.
- **Review**: the verdict, what was fixed, and anything not fixed with the reason.
- **Unverified assumptions.**
- **Checks**: the commands and their results.
- **Release** — what merging does and what the owner must do after:
  - **Frontend**: merging to `main` deploys it automatically (Amplify). Say whether this PR changes `frontend/` and so goes live on merge.
  - **Scheduled job**: changes to `.github/workflows/`, `backend/app/scripts/weekly_query.py`, what it imports (`config.py`, `database.py`, `models.py`), or `backend/requirements.txt` (the job installs it) run against production on GitHub Actions after merge, with no deploy step. Say so.
  - **Backend**: changes under `backend/` (including `requirements.txt` and `Dockerfile`) need a deploy to **both** Lambdas, which the owner runs: the `Deploy backend` workflow ([docs/hosting/github_actions_deploy.md](../../../docs/hosting/github_actions_deploy.md)), or the manual fallback ([docs/hosting/deploying_latest_backend_docker_container.md](../../../docs/hosting/deploying_latest_backend_docker_container.md)). Never trigger it yourself.
  - **Migration**: if there is one, the owner runs it against production (the deploy workflow doesn't), with the API Lambda's `DATABASE_URL` from the clipboard as [docs/backend/database.md](../../../docs/backend/database.md#applying-a-migration-to-production) shows: a plain `alembic upgrade head` reaches the local database in `backend/.env`, not production. Give the commands with the expected `alembic current` before and after. Say whether it must run before or after the backend deploy (usually before, so new code finds its columns), and whether the frontend going live on merge could call the backend before it's deployed.
  - Docs, tests and `.claude/` only: no release needed.
- End with the PR attribution line, if your tool provides one.

## Phase 6 — Hand-off — **STOP**
Tell the owner, concisely:
1. The PR link and a short summary (lead with what they asked for; flag anything surprising). Report CI status (`gh pr checks <n>`; the `backend`, `frontend`, `secrets` and `compose` jobs of `.github/workflows/ci.yml`). If a check fails, read its log (`gh run view <run-id> --log-failed`), fix it (reviewed before the push like any other commit), and say so; never hand off a red PR without explaining why. If it's still running, say so and check again before the walkthrough.
2. Offer the **commit-by-commit walkthrough**, and say the verification steps come right after it. If they decline, go straight to "Verification".
3. Remind them nothing is merged, that merging is theirs, and what the Release section says merging will do.

## Walkthrough (when the owner accepts)
1. List the commits oldest-first in a table: #, short hash, message, size (`git log --reverse --format='%h %s' main..HEAD` + `git show --stat`). Group them (e.g. "1–4 build, 5–6 review fixes"), and mention files that change more than once.
2. On each "next", show **one** commit: read its actual diff first (never describe it from memory). Explain what it does and why, with concrete examples, then "Changed later in this PR" if a later commit revises it. End with "Any questions, or "next"?".
3. Answer questions before moving on. If you notice you said something wrong earlier, correct it explicitly.
4. After the last commit, list any small gaps you noticed and offer to fix them.
5. Then move on to **Verification** without waiting to be asked.

## Verification — **STOP**
Give the owner **how to verify locally**, re-derived from the branch **as it is now** (walkthrough commits change test counts and expected output; never reuse numbers from an earlier message):
1. The exact commands and the output to expect, starting with `cd <main folder>/.claude/worktrees/<branch>` (the owner checks the branch in its worktree; `git switch` in the main folder would disturb other sessions): the checks (with current test counts), then the manual checks for the task, e.g. "start the backend and frontend, sign in, mark a match watched, refresh, and confirm it stays marked". The dev servers run in one place at a time (see Parallel sessions).
2. The best real-world check (e.g. the local app against a local Postgres), where to look, and what would count as wrong.
3. Where these commands live in the docs. If a command used during the session isn't documented, add it.
4. Offer to go through them together, running the safe ones yourself.

Then **STOP** until the owner is satisfied; remind them merging is theirs.

## After merge (when the owner says it's merged)
- Confirm with `gh pr view <n> --json state`, and, if the PR closes an issue, that it closed (`gh issue view <issue> --json state`). Then **offer** (and do it only with the owner's yes):
  1. If this worktree ran the Compose stack (`docker compose ls`, or `docker volume ls` shows `<branch>_pgdata`), run `docker compose down -v --rmi local` in it (its volume and images). Then leave the worktree (in Claude Code, `ExitWorktree` with `keep`; elsewhere, go back to the main folder or close its window). `worktree.sh` refuses to run from inside a worktree.
  2. From the main folder: `git pull` on `main`, then `scripts/worktree.sh remove <branch>`. It removes the worktree and deletes the local branch if git sees it as merged; it never deletes commits that exist only locally.
  3. Delete the remote branch if it still exists (`git push origin --delete <branch>`), then `git fetch --prune`.
- If the PR's Release section needs owner steps (backend deploy, migration), first wait for CI to pass on the merge commit itself: get its SHA (`gh pr view <n> --json mergeCommit --jq .mergeCommit.oid`), then `gh run list --workflow CI --commit <sha>`. No run listed yet means GitHub hasn't queued it: wait and check again, never fall back to the latest run on `main`. `gh run watch <run-id>` while it runs. If it fails, say so and don't suggest any release step until it's fixed. Then list the steps in order with the doc links, and offer to check the results afterwards on the live API with read-only checks: `/health` returns 200, and, since `/health` never touches the database, a public `GET` that reads what changed, if there is one. A check that writes to production (e.g. for #12, a wrong-password sign-in, which stores a failed-attempt row) is the owner's to run, or the agent's only after the owner explicitly approves that request in this session (CLAUDE.md rule 1); say which, and what it writes. A `500` there after a migration usually means it went to the wrong database: read the API Lambda's CloudWatch logs (`/aws/lambda/soccer-match-tracker-api`) for the error.
- Suggest what's next (open issues, follow-ups from this PR), and whether a fresh session is better (usually yes, after a long one).
