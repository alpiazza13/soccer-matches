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

4. Navigate to `soccer-match-tracker-api` lambda, go to **Code**, click **Deploy new image**, make sure `arm64` is selcted under **Architecture**, click **Browse images** and select latest, click **Save**. Do the same for `soccer-match-tracker-sync-worker`