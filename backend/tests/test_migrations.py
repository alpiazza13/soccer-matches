"""Alembic migrations run for real, in a separate process, on a throwaway database.

SQLite always (a file in tmp_path); Postgres too when the run uses one
(TEST_DATABASE_URL), in its own database `test_migrations_<hash of the test
database's name>` on the same local server, created fresh and dropped after
each test. Never `backend/.env`.
"""

import hashlib

import pytest
from sqlalchemy import create_engine, inspect, text

from tests.conftest import test_engine
from tests.isolated_process import ALEMBIC, REPO_ROOT, run_isolated

BASELINE = "c1fd413d454f"
UNIQUE_USER_MATCH = "aa4f28ec7f28"
LOGIN_ATTEMPTS = "b7e3c9d2a4f1"
ID_SEQUENCES = "48b3ee4b29cf"
USERS_CREATED_AT = "e4a7c2b9f031"
USER_ICONS = "d73c2bf2ee28"
HEAD = USER_ICONS


def alembic(db_url: str, *args: str) -> str:
    """Run an Alembic command; return its stdout (its log lines go to stderr)."""
    result = run_isolated([str(ALEMBIC), *args], {"DATABASE_URL": db_url}, REPO_ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def postgres_migrations_database() -> str:
    """This run's own migrations database name: a hash of its test database's full name,
    so worktrees whose long branch names share a prefix never share (or drop) one."""
    digest = hashlib.sha256(test_engine.url.database.encode()).hexdigest()[:16]
    return f"test_migrations_{digest}"


def recreate_database(name: str, drop_only: bool = False) -> None:
    """`WITH (FORCE)` (Postgres 13+) closes connections a failed test left open,
    so the drop can't fail on top of the real error."""
    with test_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        if not drop_only:
            conn.execute(text(f'CREATE DATABASE "{name}"'))


@pytest.fixture(params=["sqlite", "postgresql"])
def migrations_db_url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path / 'migrations.db'}"
        return
    if test_engine.dialect.name != "postgresql":
        pytest.skip("needs Postgres: set TEST_DATABASE_URL")
    name = postgres_migrations_database()
    recreate_database(name)
    yield test_engine.url.set(database=name).render_as_string(hide_password=False)
    recreate_database(name, drop_only=True)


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
        conn.execute(
            text(
                "INSERT INTO users (id, email, hashed_password, is_active, is_verified, hide_scores) VALUES "
                "(1, 'a@example.com', 'x', true, false, false), (2, 'b@example.com', 'x', true, false, false)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO matches (id, external_id, utc_date) VALUES "
                "(1, 101, '2026-01-01 12:00:00'), (2, 102, '2026-01-02 12:00:00')"
            )
        )
        # User 1 has three rows for match 1 (ids 1, 2, 3); the highest id must survive.
        conn.execute(
            text(
                "INSERT INTO user_matches (id, user_id, match_id, is_done) VALUES "
                "(1, 1, 1, false), (2, 1, 1, false), (3, 1, 1, true), (4, 2, 1, false), (5, 1, 2, true)"
            )
        )
    engine.dispose()

    alembic(migrations_db_url, "upgrade", "head")

    engine = create_engine(migrations_db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, user_id, match_id, is_done FROM user_matches ORDER BY id")
        ).all()
    engine.dispose()
    assert [tuple(r) for r in rows] == [(3, 1, 1, True), (4, 2, 1, False), (5, 1, 2, True)]

    uniques, indexes = schema(migrations_db_url)
    assert "uq_user_matches_user_id_match_id" in uniques
    assert "ix_matches_utc_date" in indexes

    alembic(migrations_db_url, "downgrade", BASELINE)
    uniques, indexes = schema(migrations_db_url)
    assert "uq_user_matches_user_id_match_id" not in uniques
    assert "ix_matches_utc_date" not in indexes

    alembic(migrations_db_url, "upgrade", UNIQUE_USER_MATCH)
    assert alembic(migrations_db_url, "current").strip() == UNIQUE_USER_MATCH


def login_attempts_schema(db_url: str) -> tuple[bool, set]:
    """(whether login_attempts exists, its index names)."""
    engine = create_engine(db_url)
    try:
        insp = inspect(engine)
        if not insp.has_table("login_attempts"):
            return False, set()
        return True, {i["name"] for i in insp.get_indexes("login_attempts")}
    finally:
        engine.dispose()


def test_login_attempts_migration_upgrades_and_downgrades(migrations_db_url):
    alembic(migrations_db_url, "upgrade", UNIQUE_USER_MATCH)
    assert login_attempts_schema(migrations_db_url) == (False, set())

    alembic(migrations_db_url, "upgrade", LOGIN_ATTEMPTS)
    assert login_attempts_schema(migrations_db_url) == (
        True,
        {"ix_login_attempts_email_attempted_at", "ix_login_attempts_attempted_at"},
    )

    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO login_attempts (email, ip, attempted_at) VALUES "
                "('a@example.com', '203.0.113.7', '2026-12-11 10:00:00+00:00'), "
                "('a@example.com', NULL, '2026-12-11 10:01:00+00:00')"
            )
        )
    engine.dispose()

    alembic(migrations_db_url, "downgrade", UNIQUE_USER_MATCH)
    assert login_attempts_schema(migrations_db_url) == (False, set())

    alembic(migrations_db_url, "upgrade", "head")
    assert alembic(migrations_db_url, "current").strip() == f"{HEAD} (head)"


def insert_without_id(db_url: str) -> tuple[int, int]:
    """Insert a team and a competition the way the sync does since #31 (no id);
    return their ids."""
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            team_id = conn.execute(
                text("INSERT INTO teams (external_id, name) VALUES (999, 'New') RETURNING id")
            ).scalar_one()
            competition_id = conn.execute(
                text(
                    "INSERT INTO competitions (external_id, name, code) "
                    "VALUES (998, 'New Cup', 'NEW') RETURNING id"
                )
            ).scalar_one()
        return team_id, competition_id
    finally:
        engine.dispose()


def test_id_sequences_migration_moves_past_ids_the_old_sync_inserted(migrations_db_url):
    alembic(migrations_db_url, "upgrade", LOGIN_ATTEMPTS)
    # What the sync stored before #31: the football-data id as the primary key.
    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO teams (id, external_id, name) VALUES "
                "(1, 1, '1. FC Köln'), (5, 5, 'FC Bayern München'), (57, 57, 'Arsenal FC')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO competitions (id, external_id, name, code) VALUES "
                "(2002, 2002, 'Bundesliga', 'BL1'), (2021, 2021, 'Premier League', 'PL')"
            )
        )
    engine.dispose()

    alembic(migrations_db_url, "upgrade", ID_SEQUENCES)
    assert insert_without_id(migrations_db_url) == (58, 2022)

    # Downgrade changes nothing, and upgrading again is safe.
    alembic(migrations_db_url, "downgrade", LOGIN_ATTEMPTS)
    alembic(migrations_db_url, "upgrade", "head")
    assert alembic(migrations_db_url, "current").strip() == f"{HEAD} (head)"


def test_id_sequences_migration_on_empty_tables_starts_at_1(migrations_db_url):
    alembic(migrations_db_url, "upgrade", "head")
    assert insert_without_id(migrations_db_url) == (1, 1)


def test_id_sequences_migration_fails_without_a_sequence(migrations_db_url):
    """setval(NULL, ...) does nothing without an error, so a table without an id
    sequence must stop the migration instead of letting it pass as applied."""
    if not migrations_db_url.startswith("postgresql"):
        pytest.skip("SQLite has no sequences: the migration does nothing there")
    alembic(migrations_db_url, "upgrade", LOGIN_ATTEMPTS)
    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE teams ALTER COLUMN id DROP DEFAULT"))
        conn.execute(text("DROP SEQUENCE teams_id_seq"))
    engine.dispose()

    result = run_isolated(
        [str(ALEMBIC), "upgrade", ID_SEQUENCES], {"DATABASE_URL": migrations_db_url}, REPO_ROOT
    )
    assert result.returncode != 0
    assert "no id sequence on teams" in result.stderr
    assert alembic(migrations_db_url, "current").strip() == LOGIN_ATTEMPTS


def users_columns(db_url: str) -> set[str]:
    engine = create_engine(db_url)
    try:
        return {c["name"] for c in inspect(engine).get_columns("users")}
    finally:
        engine.dispose()


def test_users_created_at_migration_keeps_existing_users_null(migrations_db_url):
    """#73: existing accounts get a NULL `created_at` (their sign-up time is unknown),
    and the downgrade drops the column but keeps the users."""
    alembic(migrations_db_url, "upgrade", ID_SEQUENCES)
    assert "created_at" not in users_columns(migrations_db_url)

    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (email, hashed_password, is_active, is_verified, hide_scores) "
                "VALUES ('old@example.com', 'x', true, false, false)"
            )
        )

    alembic(migrations_db_url, "upgrade", USERS_CREATED_AT)
    assert "created_at" in users_columns(migrations_db_url)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT email, created_at FROM users")).all() == [
            ("old@example.com", None)
        ]
        conn.execute(
            text(
                "INSERT INTO users (email, hashed_password, is_active, is_verified, hide_scores, "
                "created_at) VALUES ('new@example.com', 'x', true, false, false, "
                "'2026-12-14 09:30:00+00:00')"
            )
        )
    engine.dispose()

    alembic(migrations_db_url, "downgrade", ID_SEQUENCES)
    assert "created_at" not in users_columns(migrations_db_url)
    engine = create_engine(migrations_db_url)
    with engine.connect() as conn:
        emails = conn.execute(text("SELECT email FROM users ORDER BY email")).scalars().all()
    engine.dispose()
    assert emails == ["new@example.com", "old@example.com"]

    alembic(migrations_db_url, "upgrade", "head")
    assert alembic(migrations_db_url, "current").strip() == f"{HEAD} (head)"


def test_user_icons_migration_creates_and_drops_the_table(migrations_db_url):
    """The table holds one icon per user and goes with the user in the database itself
    (`ON DELETE CASCADE`, checked on Postgres; SQLite doesn't enforce foreign keys by
    default). The downgrade drops it and keeps the users."""
    alembic(migrations_db_url, "upgrade", USERS_CREATED_AT)
    engine = create_engine(migrations_db_url)
    assert "user_icons" not in inspect(engine).get_table_names()
    engine.dispose()

    alembic(migrations_db_url, "upgrade", USER_ICONS)
    engine = create_engine(migrations_db_url)
    with engine.begin() as conn:
        user_id = conn.execute(
            text(
                "INSERT INTO users (email, hashed_password, is_active, is_verified, hide_scores) "
                "VALUES ('icon@example.com', 'x', true, false, false) RETURNING id"
            )
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO user_icons (user_id, png, updated_at) "
                "VALUES (:id, :png, '2026-12-15 09:00:00+00:00')"
            ),
            {"id": user_id, "png": b"\x89PNG"},
        )
        assert bytes(conn.execute(text("SELECT png FROM user_icons")).scalar_one()) == b"\x89PNG"
        if engine.dialect.name == "postgresql":
            conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
            assert conn.execute(text("SELECT count(*) FROM user_icons")).scalar_one() == 0
    engine.dispose()

    alembic(migrations_db_url, "downgrade", USERS_CREATED_AT)
    engine = create_engine(migrations_db_url)
    assert "user_icons" not in inspect(engine).get_table_names()
    engine.dispose()

    alembic(migrations_db_url, "upgrade", "head")
    assert alembic(migrations_db_url, "current").strip() == f"{HEAD} (head)"


def test_models_match_migrations_at_head(migrations_db_url):
    """`alembic check`: the migrations build exactly the schema models.py describes,
    so a model change without a migration (or the reverse) fails here."""
    alembic(migrations_db_url, "upgrade", "head")
    assert "No new upgrade operations detected." in alembic(migrations_db_url, "check")
