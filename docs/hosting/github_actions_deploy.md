# Deploying the backend from GitHub Actions

`.github/workflows/deploy-backend.yml` builds the backend image and points **both** Lambdas at it (`soccer-match-tracker-api` and `soccer-match-tracker-sync-worker`), the same result as the [manual deploy](deploying_latest_backend_docker_container.md), which stays as the fallback. Why it works this way: [ADR-0006](../adr/0006-backend-deploy-through-ci-with-oidc.md).

- **Only you run it.** It has no automatic trigger: you start it in the Actions tab, and it then waits for your approval before touching AWS. Agents never trigger or approve it (CLAUDE.md rule 4). The approval stops other people and unattended runs; it can't stop an agent session that uses your `gh` login, which could start and approve a run through the API. For agents, rule 4 (and `.claude/settings.json`'s deny on `gh workflow run`, which only covers that one command) is the control.
- **No stored AWS keys.** Each run gets credentials that expire after an hour. GitHub signs a token saying "this run is in the `production` environment of `alpiazza13/soccer-matches`", and AWS exchanges it for a role that can do only this deploy (this is called OIDC).
- **Migrations are not part of it.** If the change has one, run it against production yourself first, with the API Lambda's `DATABASE_URL` ([database.md](../backend/database.md#applying-a-migration-to-production)): a plain `alembic upgrade head` reaches your local database, not production.

A run, without `image_tag`:
1. `test`: the backend job from `ci.yml` (the suite on SQLite, then on Postgres), on the commit being deployed.
2. `deploy`: waits for your approval, then:
   - checks that the run is on `main` and the configuration is complete (names only);
   - signs in to AWS, builds `backend/` for arm64 and pushes it tagged `<commit SHA>`;
   - checks in ECR that the tag exists and is a single image (Lambda rejects multi-image indexes), before touching either Lambda;
   - updates both Lambdas to `<commit SHA>`, one after the other, waiting until each update finishes;
   - checks both now run the same image digest;
   - calls `/health` and expects `{"status":"healthy"}`;
   - only then moves ECR's `latest` tag to that image. So `latest` is always the last image that deployed and passed `/health`, which is what the manual fallback deploys.

The repo is public, so the run's logs are too. The workflow masks the AWS account ID (`***`) everywhere in them; the region, repository and function names and the API URL do appear (variables aren't masked). So never put an ARN or the account ID in a variable: only in the secret.

## One-time setup

Do these in order, signed in to the AWS console as your admin user, in **us-east-2**. Use the console for steps 1–2: the terminal's IAM user (the one the manual deploy uses) may not be allowed to create, or even read, IAM providers and roles. Replace `<ACCOUNT_ID>` with your 12-digit account ID (top right menu in the console) in the JSON below; don't commit the edited JSON.

### 1. Let AWS trust GitHub's tokens (OIDC identity provider)

IAM → **Identity providers** → **Add provider**:
- Provider type: **OpenID Connect**
- Provider URL: `https://token.actions.githubusercontent.com`
- Audience: `sts.amazonaws.com`

**Add provider.** If the console says **A provider with this URL already exists** (there is one per account, maybe from an earlier project), open that provider instead and check its **Audiences** include `sts.amazonaws.com` (**Actions → Add audience** if not).

### 2. The deploy role

IAM → **Roles** → **Create role** → **Custom trust policy**, and paste:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::<ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:alpiazza13/soccer-matches:environment:production"
        }
      }
    }
  ]
}
```

The `sub` line is the important one: only jobs in this repo's `production` environment can use the role. Not another repo, not a pull request, not a job without the environment (and the environment accepts only `main`, after your approval: step 3).

**Next** → skip adding permissions → **Next** → Role name: `soccer-match-tracker-github-deploy` (the same prefix as the project's other AWS resources) → **Create role**.

Open the role → **Add permissions** → **Create inline policy** → **JSON**, and paste:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "EcrLogin",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "EcrPushToBackendRepository",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:InitiateLayerUpload",
        "ecr:UploadLayerPart",
        "ecr:CompleteLayerUpload",
        "ecr:PutImage",
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer"
      ],
      "Resource": "arn:aws:ecr:us-east-2:<ACCOUNT_ID>:repository/soccer-match-tracker-backend"
    },
    {
      "Sid": "UpdateTheTwoLambdas",
      "Effect": "Allow",
      "Action": [
        "lambda:UpdateFunctionCode",
        "lambda:GetFunction",
        "lambda:GetFunctionConfiguration"
      ],
      "Resource": [
        "arn:aws:lambda:us-east-2:<ACCOUNT_ID>:function:soccer-match-tracker-api",
        "arn:aws:lambda:us-east-2:<ACCOUNT_ID>:function:soccer-match-tracker-sync-worker"
      ]
    }
  ]
}
```

Policy name: `deploy-backend` → **Create policy**. `ecr:GetAuthorizationToken` can't be limited to one repository (AWS rule); everything else is: push to and read the one repository (reading and `PutImage` also move the `latest` tag), and update and read the two functions. It can't change their configuration, environment variables or permissions, invoke them, or delete anything.

Copy the role's **ARN** from its summary page (`arn:aws:iam::<ACCOUNT_ID>:role/soccer-match-tracker-github-deploy`) for step 3.

### 3. The `production` environment in GitHub

GitHub → the repo → **Settings** → **Environments** → **New environment** → name `production` → **Configure environment**:
1. **Required reviewers**: tick, add yourself. Leave **Prevent self-review** unticked (you both start and approve runs). **Save protection rules**.
2. **Deployment branches and tags**: **Selected branches and tags** → **Add deployment branch or tag rule** → `main`. A run started on any other branch is rejected before it can get AWS credentials.
3. **Environment secrets** → **Add environment secret**: `AWS_DEPLOY_ROLE_ARN` = the role ARN from step 2. A secret rather than a variable because GitHub hides secrets in logs, and the ARN contains the account ID.
4. **Environment variables** → **Add environment variable**, one each:

| Name | Value |
|---|---|
| `AWS_REGION` | `us-east-2` |
| `ECR_REPOSITORY` | `soccer-match-tracker-backend` |
| `API_FUNCTION_NAME` | `soccer-match-tracker-api` |
| `SYNC_FUNCTION_NAME` | `soccer-match-tracker-sync-worker` |
| `API_BASE_URL` | the API Gateway endpoint, no trailing `/health` (API Gateway → `soccer-match-tracker-gateway` → **Invoke URL**, or `aws apigatewayv2 get-apis --region us-east-2 --query "Items[?Name=='soccer-match-tracker-gateway'].ApiEndpoint \| [0]" --output text`) |

Check, read-only (prints names only): `gh api repos/alpiazza13/soccer-matches/environments/production/variables --jq '.variables[].name'` lists the five variables, and `gh api repos/alpiazza13/soccer-matches/environments/production/secrets --jq '.secrets[].name'` lists `AWS_DEPLOY_ROLE_ARN`.

## Deploying

After the PR is merged **and CI has passed on the merge commit** (`/implement` checks this for you), and after any migration:
1. GitHub → **Actions** → **Deploy backend** → **Run workflow**. Branch: `main`. Leave **image_tag** empty. **Run workflow**. (Or `gh workflow run deploy-backend.yml --ref main` from your terminal.)
2. `test` runs (about 2 minutes). Then the run shows **Waiting for review**: open it → **Review deployments** → tick `production` → **Approve and deploy**. Approving deploys the commit shown at the top of the run, the latest `main` when you started it.
3. `deploy` takes a few minutes. Green means: both Lambdas run the same new image and `/health` answered. The **Choose the image tag** step shows the tag (the commit SHA), and **Check both run the same image** the digest.
4. Sign in on matchesqueue.com and check the match list loads.

## Rolling back

Every deploy leaves its image in ECR, tagged with its commit SHA. To go back to an earlier one:
1. Find the SHA of the last good deploy: each run's title says what it deployed (`Deploy backend - <SHA>`, or `Deploy backend - rollback to <tag>`), in the Actions tab or with `gh run list --workflow deploy-backend.yml --status success` (the title column). The **Choose the image tag** step of a run shows it too.
2. **Run workflow** on `main` with **image_tag** = that full SHA. Approve as above.

A rollback skips the tests and the build (the image was tested when it was built) and points both Lambdas at that tag, then checks digests and `/health`, and moves `latest` back to that image (so the manual fallback won't redeploy the bad one). If the tag doesn't exist, the run stops at **Check the image in ECR** (`No single image tagged …`) and neither Lambda changes. The next normal deploy moves everything forward again. A migration isn't undone by a rollback: if the old code can't work with the new schema, that needs `alembic downgrade` first (yourself, as always).

## First run checklist

- [ ] Steps 1–3 done; the two `gh api` checks list the five variables and the secret.
- [ ] Run on `main` without `image_tag`; `test` passes and the run waits for approval.
- [ ] After approval: **Check configuration** passes (otherwise it names what's missing), **configure-aws-credentials** gets credentials, **Build and push** pushes the SHA tag, **Check the image in ECR** shows a `…manifest.v2+json` or `…image.manifest.v1+json` type, both Lambdas update, digests match, `/health` is healthy, **Point latest at the deployed image** prints a digest.
- [ ] In the logs, the account ID shows as `***` (e.g. in the push lines).
- [ ] matchesqueue.com: sign in, the match list loads, refresh works (the sync worker).
- [ ] Optional: a rollback run with the SHA you just deployed (a no-op that exercises the rollback path).

## Troubleshooting

- **`Not authorized to perform sts:AssumeRoleWithWebIdentity`**: the trust policy's `sub` doesn't match. It must be exactly `repo:alpiazza13/soccer-matches:environment:production`, and the job must use the `production` environment (it does). Also check the provider's audience is `sts.amazonaws.com`.
- **`Could not load credentials` / no OIDC token**: the job lacks `id-token: write`; the workflow gives it to `deploy`, so check the file wasn't changed.
- **`AccessDenied` on an `ecr:` or `lambda:` action**: the error names the action; compare the inline policy with step 2 (region, repository and function names). The log shows the account ID in such errors as `***`; the error itself, copied from AWS elsewhere, contains it, so don't paste it anywhere public.
- **The update fails with a message about the repository policy / image access**: Lambda needs the ECR repository's policy to allow `lambda.amazonaws.com` to pull. The console set this up when the functions were created; if it was removed, deploy once with the manual doc (the console adds it back).
- **`No single image tagged … in ECR`** or **`Lambda needs a single image manifest`**: nothing was deployed. For a rollback, check the SHA (the run titles list the deployed ones). After a build, the push produced an image index instead of one image (newer Docker with the containerd image store): open an issue to adjust the build step (e.g. build with Docker's classic image store), and meanwhile use the manual deploy.
- **`ImageTagAlreadyExistsException` at Point latest**: the ECR repository has tag immutability on, so `latest` can't move. Both Lambdas are already deployed and healthy. Either turn immutability off for this repository (the manual doc relies on re-pushing `latest` too) or ignore `latest`.
- **Waiting for review forever**: nobody approved. Runs wait up to 30 days, then fail.
- **`Deploys run from main only`** or **branch not allowed**: start the run on `main`.
- **`/health` fails after both updates**: the new image doesn't start (check the API Lambda's CloudWatch logs), or `API_BASE_URL` is wrong. Roll back to the previous SHA.

If the workflow itself is broken, the [manual deploy](deploying_latest_backend_docker_container.md) still works.
