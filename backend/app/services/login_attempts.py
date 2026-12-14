"""
Brute-force protection for POST /token (issue #12, ADR-0008).

Failed sign-ins are rows in `login_attempts`, so every Lambda instance sees the
same count and cold starts don't reset it. The route calls `start_attempt()`
before checking the password:

1. It writes this attempt's row and commits, then counts the email's other rows
   within the window (its own left out by id). Writing first means two requests
   at the same moment each see the other: of a burst of 20 guesses, at most
   `max_failures` get their password checked (the k-th to commit sees at least
   k - 1 others).
2. With `max_failures` or more others: the row is deleted again (a refused attempt doesn't extend
   the lockout) and `LoginBlocked` says how long to wait.
3. Otherwise the password is checked: on failure the row stays as the failure
   (`record_failure()`), on success all of the email's rows go (`clear()`).

The email is the username exactly as typed: login looks accounts up exactly, and
sign-up keeps the case before the `@`, so `Bob@x.com` and `bob@x.com` can be two
accounts. A shared lowercase count would let one of them clear the other's
failures by signing in.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import LoginAttempt

# Rows older than this are deleted when a failure is recorded, so no cron job is
# needed. `Settings` keeps the window at most this long.
RETENTION = timedelta(days=1)


class LoginBlocked(Exception):
    """Too many recent failures for this email; retry after `retry_after` seconds."""

    def __init__(self, retry_after: int):
        super().__init__(f"retry after {retry_after}s")
        self.retry_after = retry_after


@dataclass(frozen=True)
class LoginLimits:
    max_failures: int
    window: timedelta


def _as_utc(value: datetime) -> datetime:
    """SQLite gives back naive datetimes (stored as UTC); Postgres gives aware ones."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def retry_after_seconds(
    others_newest_first: list[datetime], limits: LoginLimits, now: datetime
) -> int:
    """Seconds until fewer than `max_failures` of the other attempts are within the window,
    i.e. until the `max_failures`-th newest ages out. At least 1."""
    oldest_that_counts = _as_utc(others_newest_first[limits.max_failures - 1])
    remaining = (oldest_that_counts + limits.window - now).total_seconds()
    return max(1, math.ceil(remaining))


def start_attempt(
    db: Session, email: str, ip: str | None, limits: LoginLimits, now: datetime
) -> None:
    """Record this attempt and commit; raise `LoginBlocked` (with the row removed again)
    if the email already has `max_failures` attempts within the window."""
    attempt = LoginAttempt(email=email, ip=ip, attempted_at=now)
    db.add(attempt)
    db.flush()
    # Kept before the commit: the commit expires `attempt`, and reloading it would raise
    # ObjectDeletedError if a concurrent successful sign-in has already deleted the row.
    attempt_id = attempt.id
    db.commit()

    since = now - limits.window
    others = (
        db.execute(
            select(LoginAttempt.attempted_at)
            .where(
                LoginAttempt.email == email,
                LoginAttempt.attempted_at > since,
                LoginAttempt.id != attempt_id,
            )
            .order_by(LoginAttempt.attempted_at.desc())
        )
        .scalars()
        .all()
    )

    if len(others) >= limits.max_failures:
        # By id, not db.delete(): a concurrent successful sign-in may already have removed it.
        # SQLite can reuse this id, so don't leave the expired object in the identity map.
        db.expunge(attempt)
        db.execute(delete(LoginAttempt).where(LoginAttempt.id == attempt_id))
        db.commit()
        raise LoginBlocked(retry_after_seconds(list(others), limits, now))


def record_failure(db: Session, now: datetime) -> None:
    """The attempt's row stays as a failure; delete rows older than `RETENTION`. Commits."""
    db.execute(delete(LoginAttempt).where(LoginAttempt.attempted_at < now - RETENTION))
    db.commit()


def clear(db: Session, email: str) -> None:
    """A successful sign-in resets the email's count. The caller commits."""
    db.execute(delete(LoginAttempt).where(LoginAttempt.email == email))


def blocked_message(retry_after: int) -> str:
    minutes = math.ceil(retry_after / 60)
    unit = "minute" if minutes == 1 else "minutes"
    return f"Too many failed sign-in attempts. Try again in {minutes} {unit}."
