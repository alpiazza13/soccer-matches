"""Brute-force protection on POST /token (issue #12, ADR-0008).

The clock is a fixed `MockDatetimeProvider` served through `get_utc_clock`, so the
window can be crossed without waiting. Defaults: 5 failures within 15 minutes.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from app.main import app
from app.models import LoginAttempt, User
from app.services import login_attempts
from app.services.login_attempts import LoginLimits, retry_after_seconds
from app.utils.security import hash_password
from app.utils.time_provider import get_utc_clock
from tests.conftest import MockDatetimeProvider

START = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
UNKNOWN = "nobody-here@example.com"
LIMITS = LoginLimits(max_failures=5, window=timedelta(minutes=15))


@pytest.fixture
def clock():
    provider = MockDatetimeProvider(START)
    app.dependency_overrides[get_utc_clock] = lambda: provider
    yield provider
    app.dependency_overrides.pop(get_utc_clock, None)


def login(client, email, password="wrong-password-123"):
    return client.post("/token", data={"username": email, "password": password})


def fail(client, email, times):
    for _ in range(times):
        assert login(client, email).status_code == 401


def rows(db, email=None):
    query = select(func.count()).select_from(LoginAttempt)
    if email is not None:
        query = query.where(LoginAttempt.email == email)
    return db.execute(query).scalar_one()


def test_sixth_attempt_within_window_gets_429_with_retry_after(
    client_with_db, db_session, clock, session_test_user
):
    email = session_test_user["email"]
    fail(client_with_db, email, 5)

    clock.set_datetime(START + timedelta(minutes=2))
    response = login(client_with_db, email, session_test_user["password"])

    assert response.status_code == 429
    # The first failure (10:00) ages out at 10:15: 13 minutes from 10:02.
    assert response.headers["Retry-After"] == str(13 * 60)
    assert response.json() == {
        "detail": "Too many failed sign-in attempts. Try again in 13 minutes."
    }
    # The refused attempt isn't stored, so it doesn't extend the lockout.
    assert rows(db_session, email) == 5


def test_login_allowed_again_once_the_window_has_passed(client_with_db, clock, session_test_user):
    email = session_test_user["email"]
    fail(client_with_db, email, 5)

    clock.set_datetime(START + timedelta(minutes=15))
    assert login(client_with_db, email, session_test_user["password"]).status_code == 200


def test_one_failure_ageing_out_allows_one_more_attempt(client_with_db, clock):
    for minute in range(5):  # failures at 10:00 … 10:04
        clock.set_datetime(START + timedelta(minutes=minute))
        fail(client_with_db, UNKNOWN, 1)

    clock.set_datetime(START + timedelta(minutes=15, seconds=1))  # only 10:00 has aged out
    assert login(client_with_db, UNKNOWN).status_code == 401
    response = login(client_with_db, UNKNOWN)
    assert response.status_code == 429
    # Now 10:01 is the oldest that counts: free at 10:16, 59 seconds away.
    assert response.headers["Retry-After"] == "59"
    assert response.json()["detail"] == "Too many failed sign-in attempts. Try again in 1 minute."


def test_success_clears_the_counter(client_with_db, db_session, clock, session_test_user):
    email = session_test_user["email"]
    fail(client_with_db, email, 4)
    assert login(client_with_db, email, session_test_user["password"]).status_code == 200
    assert rows(db_session, email) == 0

    fail(client_with_db, email, 5)
    assert login(client_with_db, email).status_code == 429


def test_unknown_emails_are_counted(client_with_db, db_session, clock):
    fail(client_with_db, UNKNOWN, 5)
    assert rows(db_session, UNKNOWN) == 5
    assert login(client_with_db, UNKNOWN).status_code == 429


def test_case_variant_account_cannot_reset_anothers_count(client_with_db, db_session, clock):
    """Sign-up lowercases only the domain, so `Bob@x.com` and `bob@x.com` can be two
    accounts. Signing in to one must not clear the other's failures (counted by the
    email exactly as typed, since login looks it up exactly as typed)."""
    password = "attacker-password-123"
    db_session.add_all(
        [
            User(email="Bob@example.com", hashed_password=hash_password("victims-password-123")),
            User(email="bob@example.com", hashed_password=hash_password(password)),
        ]
    )
    db_session.commit()

    fail(client_with_db, "Bob@example.com", 4)
    assert login(client_with_db, "bob@example.com", password).status_code == 200
    fail(client_with_db, "Bob@example.com", 1)

    assert rows(db_session, "Bob@example.com") == 5
    assert login(client_with_db, "Bob@example.com").status_code == 429


def test_case_variants_are_counted_separately(client_with_db, db_session, clock):
    """A variant that matches no account never reaches a password check, so it
    needs no shared count."""
    fail(client_with_db, "Someone@Example.com", 5)
    assert login(client_with_db, "Someone@Example.com").status_code == 429
    assert login(client_with_db, "someone@example.com").status_code == 401


def test_other_emails_are_not_affected(client_with_db, clock, session_test_user):
    fail(client_with_db, UNKNOWN, 5)
    assert login(client_with_db, UNKNOWN).status_code == 429
    response = login(client_with_db, session_test_user["email"], session_test_user["password"])
    assert response.status_code == 200


def test_ip_is_stored_with_the_failure(client_with_db, db_session, clock):
    fail(client_with_db, UNKNOWN, 1)
    stored = db_session.execute(select(LoginAttempt)).scalar_one()
    assert stored.ip == "testclient"  # TestClient's client host; on Lambda, API Gateway's sourceIp
    assert stored.email == UNKNOWN


def test_failure_deletes_rows_older_than_a_day(client_with_db, db_session, clock):
    db_session.add_all(
        [
            LoginAttempt(
                email="old@example.com", attempted_at=START - timedelta(days=1, seconds=1)
            ),
            LoginAttempt(email="recent@example.com", attempted_at=START - timedelta(hours=23)),
        ]
    )
    db_session.commit()

    fail(client_with_db, UNKNOWN, 1)

    assert rows(db_session, "old@example.com") == 0
    assert rows(db_session, "recent@example.com") == 1


def test_overlong_username_is_refused_without_a_row(client_with_db, db_session, clock):
    response = login(client_with_db, "a" * 250 + "@example.com")
    assert response.status_code == 401
    assert rows(db_session) == 0


def test_limits_come_from_settings(client_with_db, clock, override_settings):
    override_settings(login_max_failures=2, login_window_minutes=60)
    fail(client_with_db, UNKNOWN, 2)
    response = login(client_with_db, UNKNOWN)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(60 * 60)


def test_concurrent_attempts_count_against_each_other(db_session):
    """Attempts started but not yet finished (their password still being checked)
    already count: the 6th sees the 5 in flight and is refused."""
    for _ in range(5):
        login_attempts.start_attempt(db_session, UNKNOWN, None, LIMITS, START)
    with pytest.raises(login_attempts.LoginBlocked):
        login_attempts.start_attempt(db_session, UNKNOWN, None, LIMITS, START)
    assert rows(db_session, UNKNOWN) == 5


def test_retry_after_reads_naive_datetimes_as_utc():
    """SQLite returns stored times without a time zone."""
    naive = [START.replace(tzinfo=None) - timedelta(minutes=m) for m in range(5)]
    assert retry_after_seconds(naive, LIMITS, START) == 11 * 60


def test_retry_after_is_at_least_one_second():
    at_edge = [START - LIMITS.window] * 5
    assert retry_after_seconds(at_edge, LIMITS, START) == 1


def test_openapi_documents_401_and_429_with_a_detail_body(client_with_db):
    """The frontend's generated types (types/api.ts) come from this."""
    responses = client_with_db.get("/openapi.json").json()["paths"]["/token"]["post"]["responses"]
    for status in ("401", "429"):
        schema = responses[status]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ErrorDetail"}, status


def test_attempt_deleted_by_a_concurrent_success_does_not_fail(db_session, monkeypatch):
    """A successful sign-in for the same email can delete this attempt's row between
    its commit and its count (another request, another connection). Simulated by
    deleting the rows right after the commit: the attempt must still be counted
    and refused cleanly, not crash reloading its expired row."""
    for _ in range(5):
        login_attempts.start_attempt(db_session, UNKNOWN, None, LIMITS, START)

    real_commit = db_session.commit
    calls = []

    def commit_then_concurrent_delete():
        real_commit()
        if not calls:
            calls.append(1)
            db_session.execute(delete(LoginAttempt).where(LoginAttempt.email == UNKNOWN))
            db_session.expire_all()
            # The other 5 rows are back (the success came in between and other failures
            # followed): this attempt's own row is the one gone.
            db_session.add_all(LoginAttempt(email=UNKNOWN, attempted_at=START) for _ in range(5))
            db_session.flush()

    monkeypatch.setattr(db_session, "commit", commit_then_concurrent_delete)
    with pytest.raises(login_attempts.LoginBlocked):
        login_attempts.start_attempt(db_session, UNKNOWN, None, LIMITS, START)
