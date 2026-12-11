# ADR-0006: Backend deploys through a GitHub Actions workflow with OIDC

- Status: accepted
- Date: 2026-12-11

## Context
The backend runs as one Docker image on two Lambdas (`soccer-match-tracker-api` and `soccer-match-tracker-sync-worker`). Until now the owner deployed it by hand from their laptop ([manual doc](../hosting/deploying_latest_backend_docker_container.md)): ECR login, arm64 build, push `latest`, update both Lambdas. That build used whatever was in the local `backend/` folder (uncommitted files included). It skipped the tests unless the owner remembered to run them, and needed long-lived AWS access keys on the laptop. Updating only one of the two Lambdas was an easy mistake. The usual practice is for CI to test, build an image tagged with the commit, and deploy with short-lived credentials.

## Decision
- `.github/workflows/deploy-backend.yml` deploys the backend. **Manual trigger only** (`workflow_dispatch`), run by the owner, from `main` only, and gated by the GitHub `production` environment, whose required reviewer is the owner. Agents never trigger it (CLAUDE.md rule 4; `.claude/settings.json` denies `gh workflow run`).
- **Tests are reused, not copied.** `ci.yml` is also a reusable workflow (`workflow_call`, with `backend_only`), and the deploy's `test` job calls it. The backend job therefore stays in `ci.yml` under its own name: moving it into a separate reusable workflow would rename the required check `backend` to `backend / …` and block every merge under the `main` ruleset.
- **Images are tagged with the commit SHA.** Both Lambdas are updated to that tag, and then compared by digest. `latest` (what the manual fallback deploys) moves to the image only after `/health` passes, so it is always the last good deploy. A rollback is the same workflow with `image_tag` set to an earlier SHA: no test or build, just the update and checks, and `latest` moves back.
- **AWS credentials come from GitHub's OIDC token.** IAM trusts only `repo:alpiazza13/soccer-matches:environment:production`, and the role may only push to the one ECR repository and update and read the two functions. There are no stored AWS keys in GitHub.
- **No account-specific values in the repo.** Region, repository, function names and API URL are environment variables. The role ARN is an environment secret, and `mask-aws-account-id` is on, so the account ID shows as `***` in the public logs.
- **Migrations stay manual.** The owner runs `alembic upgrade head` against production before the deploy, as before.
- The manual doc stays as the fallback.

## Alternatives considered
- Deploy automatically on push to `main` (`paths: backend/**`): planned as a follow-up, once a few manual runs have worked. Until then, a bad workflow change can't deploy by itself.
- AWS access keys as GitHub secrets: long-lived, they would need rotating, and a leak would work from anywhere. OIDC credentials last an hour, and only this repo's `production` jobs can get them.
- Copying the backend job into the deploy workflow: two copies drift apart. A separate reusable workflow for the backend tests renames the required check (see above).
- Running the tests again on a rollback: slow when production is broken, and today's code says nothing about an old image.
- Running migrations from CI: needs the production `DATABASE_URL` in GitHub and a decision about ordering and failure. Out of scope for now.
- Role ARN as a plain variable (as the issue first said): variables aren't masked, so the account ID would appear in the public logs.

## Consequences
- A deploy is a click and an approval. It always builds a committed, tested `main`, updates both Lambdas, and checks `/health`.
- One-time AWS and GitHub setup for the owner ([github_actions_deploy.md](../hosting/github_actions_deploy.md)). If the role, environment or variables change, the workflow fails at **Check configuration** or at sign-in, before deploying anything.
- What the approval does and doesn't guard: it stops anyone else with write access, and any run nobody is watching. Agent sessions use the owner's `gh` token, though, so they could start a run and approve it through the API (`.../dispatches`, `.../pending_deployments`). The `gh workflow run` deny in `.claude/settings.json` blocks only the obvious command; CLAUDE.md rule 4 is the actual control for agents.
- `ci.yml` is now shared: a change to it changes both CI and the deploy's tests, and its concurrency group includes the workflow name.
- ECR keeps an image per deploy (one per SHA). Nothing expires them yet. Storage is small, but an ECR lifecycle rule may be worth adding later.
- The arm64 runner (`ubuntu-24.04-arm`) is free because the repo is public. If the repo became private, it would cost Actions minutes (or need emulation).
