"""
The guard and database naming used when TEST_DATABASE_URL points the suite at Postgres
(`tests/postgres_test_db.py`). Only the last test needs Postgres.
"""

from pathlib import Path

import pytest
from sqlalchemy import text

from tests.conftest import test_engine
from tests.postgres_test_db import (
    MAX_NAME_LENGTH,
    check_local_url,
    prepare_postgres_test_database,
    test_database_name,
)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "postgres"])
def test_local_hosts_are_accepted(host):
    url = check_local_url(f"postgresql://postgres:postgres@{host}:5433/postgres")
    assert url.host == host


@pytest.mark.parametrize(
    "url",
    [
        # A hosted database, like production on Supabase.
        "postgresql://postgres.abc:secret@aws-0-us-east-1.pooler.supabase.com:6543/postgres",
        "postgresql+psycopg2://user:secret@db.example.com/postgres",
        "postgresql://user:secret@10.0.0.5/postgres",
        # No host at all (a Unix socket) is not one of the allowed hosts either.
        "postgresql:///postgres",
    ],
)
def test_non_local_hosts_are_refused_without_printing_the_url(url):
    with pytest.raises(RuntimeError, match="local Postgres") as exc:
        check_local_url(url)
    assert "secret" not in str(exc.value)
    assert "supabase" not in str(exc.value)


@pytest.mark.parametrize(
    "url", ["sqlite://", "sqlite:///./test_db.sqlite", "mysql://root@localhost/test"]
)
def test_other_databases_are_refused(url):
    with pytest.raises(RuntimeError, match="postgresql://"):
        check_local_url(url)


def test_unparseable_url_is_refused():
    with pytest.raises(RuntimeError, match="not a valid database URL"):
        check_local_url("not a url")


@pytest.mark.parametrize(
    "branch, folder, expected",
    [
        ("main", "soccer-matches", "test_main"),
        ("chore-postgres-tests", "chore-postgres-tests", "test_chore_postgres_tests"),
        ("Feature-Foo/bar.baz", "x", "test_feature_foo_bar_baz"),
        # Detached HEAD (CI checks out pull requests this way): the worktree's folder name.
        ("", "chore-postgres-tests", "test_chore_postgres_tests"),
        ("", "", "test_local"),
    ],
)
def test_database_name_from_branch_or_folder(branch, folder, expected):
    assert test_database_name(branch, folder) == expected


def test_database_name_is_cut_to_postgres_limit():
    name = test_database_name("feature-" + "x" * 100, "")
    assert len(name) == MAX_NAME_LENGTH
    assert name.startswith("test_feature_xxx")
    assert name == test_database_name("feature-" + "x" * 100, "")  # stable between runs


def test_long_names_that_start_alike_get_different_databases():
    a = test_database_name("feature-" + "x" * 100 + "-a", "")
    b = test_database_name("feature-" + "x" * 100 + "-b", "")
    assert a != b
    assert len(a) == len(b) == MAX_NAME_LENGTH


@pytest.mark.parametrize(
    "url",
    [
        # Host "localhost", but libpq would connect elsewhere.
        "postgresql://u:secret@localhost/postgres?host=db.example.com",
        "postgresql://u:secret@localhost/postgres?hostaddr=10.0.0.5",
        "postgresql://u:secret@localhost/postgres?service=prod",
    ],
)
def test_query_string_that_can_change_the_host_is_refused(url):
    with pytest.raises(RuntimeError, match="query string") as exc:
        check_local_url(url)
    assert "secret" not in str(exc.value)
    assert "example" not in str(exc.value)


@pytest.mark.parametrize("var", ["PGHOSTADDR", "PGSERVICE"])
def test_libpq_variables_that_can_change_the_host_are_refused(monkeypatch, var):
    monkeypatch.setenv(var, "10.0.0.5")
    with pytest.raises(RuntimeError, match=var):
        check_local_url("postgresql://postgres:postgres@localhost:5433/postgres")


@pytest.mark.postgres_only
def test_prepare_uses_existing_database_and_never_the_given_one():
    """The session already created this branch's database; preparing again reuses it."""
    server_url = test_engine.url.set(database="postgres").render_as_string(hide_password=False)

    url = prepare_postgres_test_database(server_url, Path(__file__).parent)

    assert url.database == test_engine.url.database
    assert url.database.startswith("test_")
    with test_engine.connect() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar() == url.database
