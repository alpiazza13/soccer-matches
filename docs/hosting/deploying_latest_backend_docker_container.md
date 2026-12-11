> **The usual way to deploy is now the GitHub Actions workflow: [github_actions_deploy.md](github_actions_deploy.md)** (tests, builds the commit, updates both Lambdas, checks `/health`). Use this manual procedure as the fallback, when the workflow can't run (e.g. GitHub Actions is down, or its AWS setup is broken). It pushes only `latest`, not a commit-SHA tag, so a later workflow rollback can't select this image by SHA. The workflow moves `latest` only after a deploy passes `/health` (and back, on a rollback), so `latest` is the last image that deployed cleanly.

Deploy from the main repo folder (not a `.claude/worktrees/` worktree), on `main`, after `git pull`. Then, from the repo root (inside `backend/` it checks the wrong path and always looks clean), check that `git status backend` shows nothing to commit: the image is built from whatever code is in `backend/` where you run it, uncommitted and untracked files included, so production should match what's merged. Run every step in the same terminal window.

0. **Look up your AWS account ID** (the commands below use it). This only reads which account your AWS CLI is signed in to; it changes nothing:
    
    Bash
    
    ```
    AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
    ```
    
    _(It prints nothing when it works; if the AWS CLI isn't signed in, you'll see an error such as "Unable to locate credentials" instead: stop, sign in (`aws configure`, or `aws sso login` if you use SSO), and run it again before continuing. To skip this step, add `export AWS_ACCOUNT_ID=<your 12-digit ID>` to your `~/.zshrc`; keep the ID out of the repo.)_
    
1. **From `backend/` in that folder, compile your backend into a local Docker container image:**
    
    Bash
    
    ```
    docker build --platform linux/arm64 --provenance=false --sbom=false -t soccer-matches-backend .
    ```
    
    _(Make sure the tiny period `.` is at the very end of the command—it tells Docker to look at your current folder)._
    
2. **Tag your newly built local container so it knows exactly which AWS repository it belongs to:**
    
    Bash
    
    ```
    docker tag soccer-matches-backend:latest ${AWS_ACCOUNT_ID}.dkr.ecr.us-east-2.amazonaws.com/soccer-match-tracker-backend:latest
    ```
    
3. **Upload (Push) the container from your laptop up into the AWS cloud registry:**
    
    Bash
    
    ```
    docker push ${AWS_ACCOUNT_ID}.dkr.ecr.us-east-2.amazonaws.com/soccer-match-tracker-backend:latest
    ```
If 403 forbidden error occurs, run below to reauthenticate, and then run push command again:

	Bash
	
	```
	aws ecr get-login-password --region us-east-2 | docker login --username AWS --password-stdin ${AWS_ACCOUNT_ID}.dkr.ecr.us-east-2.amazonaws.com
	```

4. Navigate to `soccer-match-tracker-api` lambda, go to **Code**, click **Deploy new image**, make sure `arm64` is selcted under **Architecture**, click **Browse images** and select latest, click **Save**. Do the same for `soccer-match-tracker-sync-worker`, then go to step 5.

    **Or, from the terminal (same result):** point both Lambdas at the image you just pushed, by its digest rather than the `latest` tag, so both run exactly that build. Run these in the same terminal as steps 0–3 (they use `AWS_ACCOUNT_ID`). First get the digest:

    Bash

    ```
    DIGEST=$(aws ecr describe-images --region us-east-2 --repository-name soccer-match-tracker-backend --image-ids imageTag=latest --query 'imageDetails[0].imageDigest' --output text) && echo "$DIGEST"
    ```

    _It should print `sha256:` followed by 64 characters, the same digest step 3 ended with (`latest: digest: sha256:…`). If it doesn't, stop: the push didn't land. Then update both Lambdas:_

    Bash

    ```
    for fn in soccer-match-tracker-api soccer-match-tracker-sync-worker; do
      aws lambda update-function-code --region us-east-2 --function-name "$fn" --image-uri "${AWS_ACCOUNT_ID}.dkr.ecr.us-east-2.amazonaws.com/soccer-match-tracker-backend@${DIGEST}" --query LastUpdateStatus --output text \
        && aws lambda wait function-updated --region us-east-2 --function-name "$fn" \
        && echo "$fn updated" || { echo "$fn: update FAILED, stop and check"; break; }
    done
    ```

    _Each Lambda prints `InProgress`, then `<function> updated` once it's done (usually under a minute). The architecture (arm64) and the sync worker's own command (`app.scripts.sync_db.sync_data`) are kept, as with the console. If an update fails, the loop stops there. AWS error messages from either block (digest or update) can include the account ID, so don't paste them anywhere public. Keep `${…}` braces as written: in zsh a bare `$VAR:latest` reads `:l` as a lowercase modifier._

5. **Check both Lambdas run the new image** (read-only; it prints only the digest, not the account ID):

    Bash

    ```
    for fn in soccer-match-tracker-api soccer-match-tracker-sync-worker; do
      echo "$fn: $(aws lambda get-function --region us-east-2 --function-name "$fn" --query 'Code.ResolvedImageUri' --output text | sed 's/.*@//')"
    done
    ```

    _Both lines should show the same `sha256:…` as step 3. Then open the live `/health` endpoint (API Gateway `soccer-match-tracker-gateway`, us-east-2), which should return `{"status":"healthy"}`, and sign in on matchesqueue.com to check the match list loads._
