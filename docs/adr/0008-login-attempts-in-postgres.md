# ADR-0008: Count failed sign-ins in Postgres

- Status: accepted
- Date: 2026-12-11

## Context
`POST /token` had no brute-force protection: anyone could try passwords for an email as fast as the API answered (#12). The API runs on AWS Lambda behind API Gateway. Several instances can run at once, each with its own memory, and an instance's memory is lost when it's replaced (cold start). The project runs on free or near-free tiers.

## Decision
Failed sign-ins are rows in a Postgres table, `login_attempts` (email exactly as typed, optional IP, timezone-aware time), indexed on `(email, attempted_at)` for the count and on `attempted_at` for the clean-up. Every instance reads the same rows.

- After `LOGIN_MAX_FAILURES` (5) failures for one email within `LOGIN_WINDOW_MINUTES` (15), `/token` answers `429` with `Retry-After` until the oldest failure that counts ages out. The correct password is refused too.
- Each attempt's row is written and committed **before** the password check, then the email's other rows are counted. This makes simultaneous attempts count against each other: with "count, check, then write", 20 guesses sent at once would all see 0 failures and all be checked. Over the limit, the row is deleted again, so refused attempts don't extend the block. On success, all of the email's rows are deleted.
- Unknown emails are counted the same way, so a `429` doesn't show whether an account exists.
- The email is counted exactly as typed, not lowercased (a deviation from #12, found in review). Sign-up lowercases only the domain and login looks emails up exactly, so `Bob@x.com` and `bob@x.com` can be two accounts. With a shared lowercase count, the owner of `bob@x.com` could make 4 guesses against `Bob@x.com`, sign in to their own account to clear the count, and repeat forever; their failures would also lock out the other account. An exact key is safe because a case variant matches no account and never reaches a password check. If login ever ignores case, the lookup and the count must change together.
- Each failure deletes rows older than a day, so no scheduled cleanup is needed. The window is limited to a day for that reason.
- Counting is per email only. The IP is stored, but nothing is limited by it.

## Alternatives considered
- In-memory limiter (e.g. `slowapi`): each Lambda instance would keep its own count, and a cold start resets it. An attacker gets the limit once per instance, and more instances start under load.
- AWS WAF rate-based rules: per IP, not per account, and WAF costs money each month (web ACL, rules, requests).
- API Gateway throttling: the configured 10 requests a second applies to the whole API, not to one account or one client, so it doesn't slow down guessing one account's password without throttling everyone.
- A Postgres advisory lock per email (`pg_advisory_xact_lock`): also exact under concurrency, but only on Postgres (the tests also run on SQLite) and it makes concurrent sign-ins wait on each other. Writing the row first gets the same bound without a lock.
- A shared cache (Redis, DynamoDB): another service to run and pay for. Postgres is already there.

## Consequences
- Lockout as denial of service: anyone who knows an email can keep that account locked by sending 5 wrong passwords every 15 minutes. That's accepted. The owner of the account is blocked for at most 15 minutes after the attacker stops.
- Every sign-in costs one or two extra small writes to Supabase. That's negligible at this traffic.
- Deploy order: the table must exist before the code that uses it, so the migration runs before the backend deploy. Otherwise every sign-in fails with `500`.
- Not addressed: `/token`'s response time still shows whether an email has an account (no hash when there's none), and many emails can still be tried from one IP (password spraying).
- The limits are settings (`LOGIN_MAX_FAILURES`, `LOGIN_WINDOW_MINUTES`) and can change without a code change; a Lambda picks them up in a new execution environment.
