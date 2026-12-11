"""Alembic migrations run for real, in a separate process, on a throwaway database.

SQLite always (a file in tmp_path); Postgres too when the run uses one
(TEST_DATABASE_URL), in its own database `<test database>_migrations` on the
same local server, dropped and created again for each run. Never `backend/.env`.
"""
import pytest
from sqlalchemy import create_engine, inspect, text

from tests.conftest import test_engine
from tests.isolated_process import ALEMBIC, REPO_ROOT, run_isolated

BASELINE = "c1fd413d454f"
UNIQUE_USER_MATCH = "aa4f28ec7f28"


def alembic(db_url: str, *args: str) -> str:
    """Run an Alembic command; return its stdout (its log lines go to stderr)."""
    result = run_isolated([str(ALEMBIC), *args], {"DATABASE_URL": db_url}, REPO_ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def postgres_migrations_url() -> str:
    """A fresh database next to this run's test database, on the same local server."""
    name = f"{test_engine.url.database[:50]}_migrations"
    with test_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    return test_engine.url.set(database=name).render_as_string(hide_password=False)


@pytest.fixture(params=["sqlite", "postgresql"])
def migrations_db_url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path / 'migrations.db'}"
        return
    if test_engine.dialect.name != "postgresql":
        pytest.skip("needs Postgres: set TEST_DATABASE_URL")
    yield postgres_migrations_url()


def schema(db_url: str) -> tuple[set, set]:
    """(unique constraint names on user_matches, index names on matches)."""
    engine = create_engine(db_url)
    try:
        insp = inspect(engine)
        uniques = {c["name"] for c in insp.get_unique_constraints("user_matches")}
        indexes = {i["name"] for i in insp.get_indexes("matches")}
        return uniques, indexes
    finally:
        engine.dispose()


def test_unique_user_match_migration_dedupes_upgrades_and_downgrades(migrations_db_url):
    alembic(migrations_db_url, "upgrade", BASELINE)

    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, email, hashed_password, is_active, is_verified, hide_scores) VALUES "
            "(1, 'a@example.com', 'x', true, false, false), (2, 'b@example.com', 'x', true, false, false)"
        ))
        conn.execute(text(
            "INSERT INTO matches (id, external_id, utc_date) VALUES "
            "(1, 101, '2026-01-01 12:00:00'), (2, 102, '2026-01-02 12:00:00')"
        ))
        # User 1 has three rows for match 1 (ids 1, 2, 3); the highest id must survive.
        conn.execute(text(
            "INSERT INTO user_matches (id, user_id, match_id, is_done) VALUES "
            "(1, 1, 1, false), (2, 1, 1, false), (3, 1, 1, true), (4, 2, 1, false), (5, 1, 2, true)"
        ))
    engine.dispose()

    alembic(migrations_db_url, "upgrade", "head")

    engine = create_engine(migrations_db_url)
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, user_id, match_id, is_done FROM user_matches ORDER BY id"
        )).all()
    engine.dispose()
    assert [tuple(r) for r in rows] == [(3, 1, 1, True), (4, 2, 1, False), (5, 1, 2, True)]

    uniques, indexes = schema(migrations_db_url)
    assert "uq_user_matches_user_id_match_id" in uniques
    assert "ix_matches_utc_date" in indexes

    alembic(migrations_db_url, "downgrade", BASELINE)
    uniques, indexes = schema(migrations_db_url)
    assert "uq_user_matches_user_id_match_id" not in uniques
    assert "ix_matches_utc_date" not in indexes

    alembic(migrations_db_url, "upgrade", "head")
    assert alembic(migrations_db_url, "current").strip() == f"{UNIQUE_USER_MATCH} (head)"


def test_models_match_migrations_at_head(migrations_db_url):
    """`alembic check`: the migrations build exactly the schema models.py describes,
    so a model change without a migration (or the reverse) fails here."""
    alembic(migrations_db_url, "upgrade", "head")
    assert "No new upgrade operations detected." in alembic(migrations_db_url, "check")
