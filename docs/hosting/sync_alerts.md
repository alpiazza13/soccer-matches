# Email alerts for the hourly sync

The sync worker Lambda (`soccer-match-tracker-sync-worker`) runs every hour, at about :50 past ([architecture_summary.md](architecture_summary.md#dual-ingestion-triggers-automated-vs-manual)). When a run goes wrong, it records `PARTIAL` or `FAILED` in `sync_metadata` and writes a line to its CloudWatch log, but nothing tells you. This guide sets up two CloudWatch alarms that email you through SNS (#37):

| Alarm | Fires when | How |
|---|---|---|
| `soccer-match-tracker-sync-problems` | a run skipped matches, couldn't fetch a competition, failed, or timed out or crashed | a **metric filter** counts the sync worker's log lines that say so |
| `soccer-match-tracker-sync-not-running` | the sync worker hasn't run for two hours (e.g. the schedule was disabled) | the Lambda's built-in `Invocations` metric |

All of this is AWS setup that you do (CLAUDE.md rule 4): there is no app code, and nothing here reads or writes the database or calls the football API.

**Cost:** within the free tier (10 alarms, 10 custom metrics and 1,000 email notifications a month), so $0.

## What the alert matches

The metric filter pattern, which matches a log event containing any of these phrases (case-sensitive):

```
?"Skipped" ?"Couldn't fetch competitions" ?"Sync failed" ?"Sync run failed" ?"Task timed out" ?"Runtime exited"
```

| Situation | Example line | `sync_metadata.status` |
|---|---|---|
| Some matches couldn't be stored | `Skipped 2 of 140 matches: [1002, 1003]. First error (1002): …` | `PARTIAL` |
| A competition couldn't be fetched | `Couldn't fetch competitions: ['bundesliga']. First error (bundesliga): 429 Client Error: …` | `PARTIAL` |
| The whole sync failed (no token, every competition failed, a database error) | `Sync failed` and a traceback | `FAILED` |
| An error even while recording `FAILED` (e.g. the database is down) | `Sync run failed` and a traceback | stays `IN_PROGRESS` |
| The Lambda hit its 300-second timeout | `Task timed out after 300.00 seconds` (written by Lambda) | stays `IN_PROGRESS` |
| The Lambda process crashed (e.g. out of memory) | `Runtime exited with error: …` (written by Lambda) | stays `IN_PROGRESS` |

A run logs each of its own lines once (one `Skipped …` summary, not one per match), and the alarm only needs one. A clean run, or one that finds the data still fresh, logs none of them.

The first four lines come from `backend/app/scripts/sync_db.py` (§7 of [CODEBASE.md](../CODEBASE.md#perform_sync-lifecycle)). If they're reworded, the alert silently stops matching, so `backend/tests/test_sync_db.py` keeps a copy of this pattern (`SYNC_ALERT_PATTERN`) and checks that each situation logs a line it matches, that clean runs don't, and that both copies of the pattern in this file (above, and the command under [When an email arrives](#when-an-email-arrives)) still match it. If you change the pattern, change it in all four places: the test, the two copies in this file, and the metric filter in AWS.

## One-time setup

Do these in order, in the AWS console in **us-east-2 (Ohio)**, signed in as your admin user. The terminal's IAM user can't read SNS or metric filters (and may not be allowed to create them), so use the console; for the terminal commands under [Testing](#testing), use **CloudShell** (the `>_` icon in the console's top bar) if your terminal gets `AccessDenied`.

### 1. SNS topic and your email

SNS → **Topics** → **Create topic**:
- Type: **Standard**
- Name: `soccer-match-tracker-sync-alerts`

**Create topic**, then on the topic's page → **Create subscription**:
- Protocol: **Email**
- Endpoint: your email address

**Create subscription.** An email from `AWS Notifications <no-reply@sns.amazonaws.com>`, subject **AWS Notification - Subscription Confirmation**, arrives within a few minutes (check spam): click **Confirm subscription**. Back on the topic's **Subscriptions** tab, the status should now be **Confirmed**, not **Pending confirmation**. Until then no alert reaches you.

### 2. Metric filter on the sync worker's logs

CloudWatch → **Log groups** → `/aws/lambda/soccer-match-tracker-sync-worker` → **Actions** → **Create metric filter**:
- Filter pattern: the pattern under [What the alert matches](#what-the-alert-matches), pasted as is.
- **Test pattern**: choose **Custom log data** and paste these nine lines:
  ```
  Skipped 1 of 3 matches: [1002]. First error (1002): null value
  Couldn't fetch competitions: ['bundesliga']. First error (bundesliga): 429 Client Error
  Sync failed
  Sync run failed
  Task timed out after 300.00 seconds
  Runtime exited with error: signal: killed
  Skipping match 1002: null value
  Sync run finished (triggered by scheduled)
  Fetching matches from 2026-12-07
  ```
  **Test pattern** should report **6** matches out of 9: the first six, one per phrase. The last three are a normal run's lines (`Skipping match` is logged per match; only the `Skipped …` summary counts, once per run).

**Next**:
- Filter name: `sync-problems`
- Metric namespace: `SoccerMatchTracker` (**Create new**)
- Metric name: `SyncProblems`
- Metric value: `1`
- Default value: leave **empty**, so the metric has no data, rather than zeros, when nothing matched
- Unit: **Count**

**Next** → **Create metric filter**. It only counts log lines written from now on, not older ones.

### 3. Make the metric appear

CloudWatch's alarm wizard only lists a custom metric once it has data, and `SyncProblems` has none until a run goes wrong. So write one clearly fake line into the log group now, with the commands under [Testing → End to end](#end-to-end-a-fake-log-line) (the alarm doesn't exist yet, so no email). After 2 to 5 minutes, CloudWatch → **Metrics** → **All metrics** shows a **SoccerMatchTracker** namespace.

### 4. The sync-problems alarm

CloudWatch → **Alarms** → **Create alarm** → **Select metric** → **SoccerMatchTracker** → **Metrics with no dimensions** → `SyncProblems` → **Select metric**:
- Statistic: **Sum**; Period: **5 minutes**
- Threshold type: **Static**; whenever SyncProblems is **Greater/Equal** than `1`
- **Additional configuration**: Datapoints to alarm **1 out of 1**; Missing data treatment: **Treat missing data as good (not breaching threshold)**

**Next**:
- Alarm state trigger: **In alarm** → **Select an existing SNS topic** → `soccer-match-tracker-sync-alerts`

**Next**:
- Name: `soccer-match-tracker-sync-problems`
- Description: `A sync worker run skipped matches, couldn't fetch a competition, failed, or timed out. See docs/hosting/sync_alerts.md.`

**Next** → **Create alarm.** It starts in **Insufficient data** and moves to **OK** within a few minutes. If you create it within about 10 minutes of step 3's fake line, it may go to **In alarm** once and email you: that's the fake line, and it already proves the whole chain works.

### 5. The not-running alarm

CloudWatch → **Alarms** → **Create alarm** → **Select metric** → **Lambda** → **By Function Name** → `soccer-match-tracker-sync-worker` / **Invocations** → **Select metric**:
- Statistic: **Sum**; Period: **1 hour**
- Threshold type: **Static**; whenever Invocations is **Lower** than `1`
- **Additional configuration**: Datapoints to alarm **2 out of 2**; Missing data treatment: **Treat missing data as bad (breaching threshold)**. Lambda reports no data at all for an hour without invocations, so missing data has to count as a problem here.

**Next**: **In alarm** → `soccer-match-tracker-sync-alerts`. **Next**:
- Name: `soccer-match-tracker-sync-not-running`
- Description: `The sync worker has not run for two hours. Check the EventBridge schedule hourly-soccer-data-sync. See docs/hosting/sync_alerts.md.`

**Create alarm.** The hourly runs (and any manual refresh, which also invokes the sync worker) keep it OK.

## Testing

### Check the setup (read-only)

```sh
aws cloudwatch describe-alarms --region us-east-2 \
  --alarm-names soccer-match-tracker-sync-problems soccer-match-tracker-sync-not-running \
  --query 'MetricAlarms[].{name:AlarmName,state:StateValue,metric:MetricName,threshold:Threshold,actions:length(AlarmActions)}' \
  --output table
```

Expect both alarms, each with `actions` = 1, `state` = `OK` (or `INSUFFICIENT_DATA` in the first minutes), and metrics `SyncProblems` and `Invocations`. This doesn't print ARNs (they contain the account ID). The metric filter and the SNS subscription are checked in the console (steps 2 and 1): your terminal user can't read them.

### End to end: a fake log line

This writes one log line into the sync worker's log group, in its own stream `alert-test`, so that it can never be mistaken for a real run. It exercises the whole chain (metric filter → metric → alarm → SNS → email) without running a sync: nothing touches the database or the football API.

```sh
aws logs create-log-stream --region us-east-2 \
  --log-group-name /aws/lambda/soccer-match-tracker-sync-worker --log-stream-name alert-test
aws logs put-log-events --region us-east-2 \
  --log-group-name /aws/lambda/soccer-match-tracker-sync-worker --log-stream-name alert-test \
  --log-events "[{\"timestamp\": $(date +%s000), \"message\": \"TEST alert check: Sync failed (not a real sync)\"}]"
```

`create-log-stream` fails with `ResourceAlreadyExistsException` the second time: that's fine, skip it. `put-log-events` prints `rejectedLogEventsInfo` only if the event was refused (e.g. a timestamp in the future).

Expected, once the alarm exists (step 4): within about 5 minutes the alarm goes to **In alarm**, and an email arrives from `AWS Notifications`, subject `ALARM: "soccer-match-tracker-sync-problems" in US East (Ohio)`. A few minutes later the alarm goes back to **OK** by itself (no new data counts as good). It sends no email for that.

Optionally, remove the test stream afterwards (the metric keeps its data point):

```sh
aws logs delete-log-stream --region us-east-2 \
  --log-group-name /aws/lambda/soccer-match-tracker-sync-worker --log-stream-name alert-test
```

### The email alone

To test SNS and the email without the metric filter, for example for the not-running alarm, whose metric can't be faked:

```sh
aws cloudwatch set-alarm-state --region us-east-2 --alarm-name soccer-match-tracker-sync-not-running \
  --state-value ALARM --state-reason "Manual test of the email (docs/hosting/sync_alerts.md)"
```

The email arrives within a minute or two. The alarm goes back to OK at its next evaluation, since the sync worker is in fact running.

## When an email arrives

1. Find the lines of the last three hours (read-only; your terminal user can run this):
   ```sh
   PATTERN='?"Skipped" ?"Couldn'\''t fetch competitions" ?"Sync failed" ?"Sync run failed" ?"Task timed out" ?"Runtime exited"'
   aws logs filter-log-events --region us-east-2 \
     --log-group-name /aws/lambda/soccer-match-tracker-sync-worker \
     --start-time $(( ($(date +%s) - 3*3600) * 1000 )) --filter-pattern "$PATTERN" \
     --query 'events[].message' --output text
   ```
   (`'\''` is how a shell writes the apostrophe of `Couldn't` inside single quotes.)
2. What it usually means:
   - **`Couldn't fetch competitions`** with a `429` or `5xx` error: football-data.org refused or failed for that hour. The next run retries the same date window, so one email is usually nothing to do. If it repeats every hour, check the API's status and the token's plan.
   - **`Skipped N of M matches`**: the database refused those matches (the first error is in the line, the full one in the `Skipping match` lines just before it). Later runs retry them for about a week ([CODEBASE.md §7](../CODEBASE.md#perform_sync-lifecycle)); if the error repeats, it needs a fix.
   - **`Sync failed`**: the line's traceback says why. `API token is required` or every competition failing with `403`: check the Lambda's `FOOTBALL_DATA_API_TOKEN`. A database error: check Supabase.
   - **`Sync run failed`**, **`Task timed out`** or **`Runtime exited`**: `sync_metadata` stays `IN_PROGRESS`, which the site doesn't flag: the refresh button says "Syncing..." for five minutes, then works as usual, with no warning line. The next hourly run starts normally. That's why these three are in the alert. Check the logs around it, and Supabase if it's a database error.
   - **The not-running alarm**: EventBridge Scheduler → **Schedules** → `hourly-soccer-data-sync`: is it **Enabled**? Then the Lambda's **Monitor** tab for invocation errors.
3. The alarm goes back to OK by itself once runs are clean again. A problem that repeats every hour emails you once an hour.

## Removing it

CloudWatch → **Alarms**: delete both alarms. The log group → **Metric filters**: delete `sync-problems`. SNS → **Topics**: delete `soccer-match-tracker-sync-alerts` (this removes the subscription too). The `SyncProblems` metric disappears on its own after 15 months without data.
