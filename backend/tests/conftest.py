"""
Pytest configuration and shared fixtures.
"""

import itertools
import os
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import Base, get_db
from app.main import app
from app.models import Competition, Match, Team
from app.schemas import (
    CompetitionSchema,
    MatchSchema,
    ScoreSchema,
    ScoreValues,
    TeamSchema,
)
from app.utils.security import create_access_token, hash_password
from app.utils.time_provider import DatetimeProvider, TimeProvider, get_utc_clock
from tests.postgres_test_db import prepare_postgres_test_database


class MockTimeProvider(TimeProvider):
    """Mock time provider for testing."""

    def __init__(self):
        self._current_time = 1000.0
        self._sleep_calls = []

    def time(self) -> float:
        return self._current_time

    def set_time(self, time: float):
        """Set the current time."""
        self._current_time = time

    def advance_time(self, seconds: float):
        """Advance the current time by the given seconds."""
        self._current_time += seconds

    def sleep(self, seconds: float) -> None:
        """Record sleep calls instead of actually sleeping."""
        self._sleep_calls.append(seconds)
        self._current_time += seconds

    def get_sleep_calls(self):
        """Get list of sleep calls."""
        return self._sleep_calls


class MockDatetimeProvider(DatetimeProvider):
    """Mock datetime provider for testing."""

    def __init__(self, initial_datetime: datetime | None = None):
        self._current_datetime = initial_datetime or datetime(2024, 1, 15, 12, 0, 0)

    def now(self) -> datetime:
        return self._current_datetime

    def set_datetime(self, dt: datetime):
        """Set the current datetime."""
        self._current_datetime = dt


@pytest.fixture
def fixed_utc_clock():
    """Factory: `fixed_utc_clock(start)` serves a `MockDatetimeProvider` at `start` through
    `get_utc_clock` (the clock routes read) and returns it; the override goes at teardown."""

    def _serve(start: datetime) -> MockDatetimeProvider:
        provider = MockDatetimeProvider(start)
        app.dependency_overrides[get_utc_clock] = lambda: provider
        return provider

    yield _serve
    app.dependency_overrides.pop(get_utc_clock, None)


@pytest.fixture
def mock_time_provider() -> MockTimeProvider:
    """Fixture providing a mock time provider."""
    return MockTimeProvider()


@pytest.fixture
def mock_datetime_provider() -> MockDatetimeProvider:
    """Fixture providing a mock datetime provider."""
    return MockDatetimeProvider()


@pytest.fixture
def mock_http_session() -> Mock:
    """Fixture providing a mock HTTP session."""
    return Mock()


@pytest.fixture
def mock_db():
    """Provides a fresh mock database session for every test."""
    return MagicMock()


@pytest.fixture
def sample_match_data() -> dict:
    """Fixture providing sample match data from API."""
    return {
        "id": 123456,
        "utcDate": "2024-01-15T15:30:00Z",
        "status": "FINISHED",
        "homeTeam": {"name": "Arsenal FC", "shortName": "Arsenal", "tla": "ARS", "id": 674},
        "awayTeam": {"name": "Chelsea FC", "shortName": "Chelsea", "tla": "CHE", "id": 3929},
        "score": {
            "fullTime": {"home": 2, "away": 1},
            "winner": "HOME_TEAM",
            "duration": "REGULAR",
            "halfTime": {"home": 1, "away": 0},
            "extraTime": {"home": 4, "away": 3},
        },
        "competition": {"id": 2001, "name": "Premier League", "code": "PL"},
    }


@pytest.fixture
def sample_api_response(sample_match_data) -> dict:
    """Fixture providing sample API response."""
    return {"matches": [sample_match_data]}


@pytest.fixture
def api_token() -> str:
    """Fixture providing a test API token."""
    return "test_api_token_12345"


@pytest.fixture
def user_payload():
    """Factory fixture that returns a user payload dict using `UserCreate`.

    Call like `payload = user_payload()` or `user_payload(email="x@x.com")`.
    """
    counter = itertools.count(1)

    def _make(email: str | None = None, password: str = "long-enough-password"):
        i = next(counter)
        return {"email": email or f"user{i}@example.com", "password": password}

    return _make


@pytest.fixture
def client_with_db(db_session):
    """TestClient that uses the transactional `db_session` via dependency override."""
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def sample_competition():
    """Provides a consistent competition object for testing."""
    return CompetitionSchema(id=2021, name="Premier League", code="PL")


@pytest.fixture
def sample_team():
    """Provides a consistent team object for testing."""
    return TeamSchema(id=64, name="Liverpool FC", short_name="Liverpool", tla="LIV")


@pytest.fixture
def sample_match() -> MatchSchema:
    """Provides a reusable MatchSchema for tests."""
    home = TeamSchema(id=1, name="Home FC", short_name="Home", tla="HME")
    away = TeamSchema(id=2, name="Away FC", short_name="Away", tla="AWY")
    comp = CompetitionSchema(id=2001, name="Premier League", code="PL")
    utc = datetime(2024, 1, 15, 15, 30, 0)
    score = ScoreSchema(
        winner="HOME_TEAM",
        duration="REGULAR",
        fullTime=ScoreValues(home=2, away=1),
        halfTime=ScoreValues(home=1, away=0),
    )

    return MatchSchema(
        match_id=123456,
        status="FINISHED",
        utc_date=utc,
        home_team=home,
        away_team=away,
        competition=comp,
        score=score,
    )


# One engine for the whole test session. By default a SQLite file; with TEST_DATABASE_URL, a
# local Postgres, in this branch's own database `test_<branch>` (see postgres_test_db.py).
_test_database_url = os.environ.get("TEST_DATABASE_URL")
if _test_database_url is not None:
    if not _test_database_url:
        raise RuntimeError(
            "TEST_DATABASE_URL is set but empty: give a postgresql:// URL, or unset it to use SQLite."
        )
    # Sessions in UTC, like production (Supabase), whatever the local server's own time zone.
    test_engine = create_engine(
        prepare_postgres_test_database(_test_database_url, Path(__file__).parent),
        connect_args={"options": "-c timezone=UTC"},
    )
else:
    test_engine = create_engine(
        "sqlite:///./test_db.sqlite", connect_args={"check_same_thread": False}
    )

    # SAVEPOINTs on SQLite (db_session uses them): the pysqlite driver delays BEGIN on its own,
    # so a RELEASE SAVEPOINT would commit for real and rows would leak between tests. SQLAlchemy's
    # documented fix: turn off the driver's transaction handling and emit BEGIN ourselves.
    @event.listens_for(test_engine, "connect")
    def _sqlite_no_driver_transactions(dbapi_connection, connection_record):
        dbapi_connection.isolation_level = None

    @event.listens_for(test_engine, "begin")
    def _sqlite_emit_begin(conn):
        conn.exec_driver_sql("BEGIN")


def pytest_report_header(config):
    """First lines of the output say which database the run uses (never the URL)."""
    if test_engine.dialect.name == "sqlite":
        return "test database: SQLite (test_db.sqlite)"
    return f"test database: Postgres, database {test_engine.url.database}"


def pytest_collection_modifyitems(config, items):
    """Skip `postgres_only` tests on SQLite."""
    if test_engine.dialect.name == "postgresql":
        return
    skip = pytest.mark.skip(reason="needs Postgres: set TEST_DATABASE_URL")
    for item in items:
        if "postgres_only" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Create all tables once for the entire test run."""
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    # Optional: Clean up after all tests are done
    # if os.path.exists("./test_db.sqlite"): os.remove("./test_db.sqlite")


@pytest.fixture(scope="function")
def db_session():
    """Each test gets its own transaction on the test_engine, rolled back at the end.

    SQLAlchemy's recipe for test suites ("Joining a Session into an External Transaction"):
    with `create_savepoint`, the session's own commit()/rollback() (and the code under test's,
    e.g. perform_sync()) only end a SAVEPOINT inside the test's transaction. Without it, a
    rollback() would end the outer transaction, and later writes would be committed for real.
    """
    connection = test_engine.connect()
    transaction = connection.begin()

    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def persisted_match(db_session) -> Match:
    """Create and persist a Team, Competition and Match for tests."""
    home = Team(external_id=1, name="Home FC", short_name="Home", tla="HME")
    away = Team(external_id=2, name="Away FC", short_name="Away", tla="AWY")
    comp = Competition(external_id=2001, name="Premier League", code="PL")

    db_session.add_all([home, away, comp])
    db_session.commit()

    match = Match(
        external_id=12345,
        status="FINISHED",
        utc_date=datetime(2024, 1, 15, 15, 30, 0),
        home_team_id=home.id,
        away_team_id=away.id,
        competition_id=comp.id,
        score={"winner": "HOME_TEAM", "duration": "REGULAR", "fullTime": {"home": 2, "away": 1}},
    )

    db_session.add(match)
    db_session.commit()
    db_session.refresh(match)
    return match


# A user id no test creates, for tokens whose user doesn't exist.
NONEXISTENT_USER_ID = 999_999_999


@pytest.fixture(scope="session")
def session_test_user():
    """Create a single test user once per test session and return auth headers.

    This inserts a user row into the session-scoped test database created by
    `setup_test_database` so function-scoped transactional tests can see it.
    """
    from app.models import User

    email = "session_test_user@example.com"
    password = "testpassword"

    # Open a direct connection to the test engine and insert the user if missing
    conn = test_engine.connect()
    session = Session(bind=conn)
    try:
        existing = session.scalar(select(User).where(User.email == email))
        if not existing:
            user = User(
                email=email,
                hashed_password=hash_password(password),
                is_active=True,
                is_verified=True,
            )
            session.add(user)
            session.commit()
        else:
            user = existing
        user_id = user.id
    finally:
        session.close()
        conn.close()

    token = create_access_token(user_id=user_id)
    return {
        "id": user_id,
        "email": email,
        "password": password,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.fixture
def auth_headers(db_session):
    """Helper to generate Bearer token headers for the user with this email.

    Tokens carry the user's id, so the user is looked up; an email with no user
    gets a token for an id that doesn't exist (the route then answers 401)."""
    from app.models import User

    def _make(email: str):
        user = db_session.scalar(select(User).where(User.email == email))
        token = create_access_token(user_id=user.id if user else NONEXISTENT_USER_ID)
        return {"Authorization": f"Bearer {token}"}

    return _make


@pytest.fixture
def override_settings():
    """Serve routes that take `Depends(get_settings)` a `Settings` built from the
    given fields, e.g. `override_settings(env="production")`. Reads no `.env`."""

    def _override(**fields):
        settings = Settings(**fields)
        app.dependency_overrides[get_settings] = lambda: settings
        return settings

    yield _override
    app.dependency_overrides.pop(get_settings, None)
