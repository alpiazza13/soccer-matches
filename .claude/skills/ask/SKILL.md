---
name: ask
description: Read-only Q&A about this repo — how something works, why it was built that way, where it lives in the code. Answers from the code with file:line references, checks the docs against the code, and can run a test or a throwaway script on made-up data to show real behavior. Never edits, commits or touches real data. Use when the owner says /ask, or asks a question about the codebase without asking for a change (e.g. "how does sync avoid duplicate matches?", "what happens when a token expires?", "why is sync done in a separate Lambda?"). If the owner reports a bug or asks for a change, use /implement instead.
argument-hint: "<question about the codebase>"
---

# /ask — questions about the codebase, read-only

The owner's question is in the arguments (free text). Follow-up questions in the same session are handled the same way. CLAUDE.md's hard rules apply throughout (no production data, no secrets in output, no real football API calls).

## 1. Read-only, always
- **Never** edit or create tracked files, commit, switch branches, stash, or create branches or worktrees. This session may run in the main folder while `/implement` sessions work in their worktrees ([ADR-0002](../../../docs/adr/0002-parallel-sessions-in-worktrees.md)); leave it exactly as you found it.
- **Allowed**: reading files, `grep`, `git log` / `show` / `blame` / `diff`, `gh issue view` / `gh pr view` / `gh pr diff`.
- **Commands you may run** to show behavior: the backend tests (`cd backend && PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/python -m pytest -q [tests/<file>::<test>]`), `npm run lint`, `npm test` and `npx tsc --noEmit` in `frontend/`, and a throwaway script as in section 3. Run them on whatever the folder you're in has checked out, and say which branch that is. Nothing else: no sync scripts, no migrations, no servers, no calls to the football API, Supabase or AWS.
- **No real data.** If the question is about data ("how many matches are in the database?"), say which command or doc would show it and let the owner run it.
- If the question turns into a change request ("ok, fix that"), don't start it here: offer to open a GitHub issue (`gh issue create`, with the owner's yes) or to switch to `/implement`.

## 2. Find the answer
1. **Read only what the question needs.** Start from CLAUDE.md, then the headings of `docs/CODEBASE.md` (`grep -n '^#'`) and the sections that touch the question. Open other docs (`docs/backend`, `docs/frontend`, `docs/hosting`, `docs/adr`) only when they're relevant.
2. **The code is the answer; the docs are the intent.** Find the code that actually runs and its tests, which are often the clearest statement of an edge case.
3. **Check the docs against the code.** When they disagree, say so plainly, with both references (e.g. "CODEBASE §7 says X; `backend/app/services/sync_service.py:88` does Y"), and say which one you think is wrong. Don't fix it; offer an issue.
4. **For "why" questions**, look for the decision: an ADR, a CHANGELOG line, `git log -S` / `git blame` on the line, and the PR it came from (`gh pr view`).

## 3. Showing behavior (read-only runs)
When seeing it run answers the question better than reading the code (an edge case, "what happens when…"), run it:
- **An existing test**: run that test file or test and show the relevant output.
- **A throwaway script** for a case no test covers: write it as `backend/.ask-<random 6 characters>.py`, run it from `backend/`, and delete it **in the same command**: `PYTHON_DOTENV_DISABLED=1 DATABASE_URL=sqlite:// SECRET_KEY='test-only-not-a-secret-32-bytes!' ../venv/bin/python .ask-xxxxxx.py; rm .ask-xxxxxx.py`. All three variables are required, not optional: importing anything under `app` loads `backend/.env` for every variable not already set, so without them the script would use the configured database, the real football API token and the real key. Afterwards check that `git status --short` shows nothing of yours left behind. Use **made-up input only**, mocks instead of real API clients, and never read `.env`.
- Say what you ran and why before showing the result.

## 4. Answer
- **Lead with the direct answer** in a sentence or two, then the detail.
- **Reference the code** as `path:line` for every claim about behavior.
- **A concrete example**: walk a realistic request or match record through the code path, step by step.
- **Explain jargon** in plain words (upsert, JWT, Alembic revision, …) the first time it comes up.
- **Say how sure you are**: "I read this in the code" versus "I'm inferring this; I didn't find where X happens". Never present a guess as a fact.
- **Note anything surprising** you found on the way (an outdated doc, a possible bug, a TODO), and offer an issue for it without fixing it.
- Keep it as short as the question allows. A small ASCII diagram helps for multi-step paths like refresh button → sync endpoint → Lambda → database.

Then wait for the next question.
