"""app.scripts.explain_matches: its local-only guard, the query it explains, and (Postgres) a small run."""

import hashlib
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base
from app.schemas import MatchSchema
from app.scripts import explain_matches
from app.scripts.explain_matches import check_explain_url, explain, main, page_query_sql, seed
from app.services.matches import matches_page_query
from tests.conftest import test_engine


@pytest.mark.parametrize(
    "url, message",
    [
        ("not a url", "not a valid database URL"),
        ("sqlite:///explain_x.db", "postgresql://"),
        ("postgresql://u:secret-pw@db.example.supabase.co:5432/explain_x", "local Postgres"),
        ("postgresql://u:secret-pw@localhost:5433/explain_x?host=db.example.com", "query string"),
        ("postgresql://u:secret-pw@localhost:5433/postgres", "named explain_*"),
        ("postgresql://u:secret-pw@localhost:5433/test_main", "named explain_*"),
    ],
)
def test_check_explain_url_refuses(url, message):
    with pytest.raises(RuntimeError, match=message) as excinfo:
        check_explain_url(url)
    assert "secret-pw" not in str(excinfo.value)


@pytest.mark.parametrize("var", ["PGHOSTADDR", "PGSERVICE"])
def test_check_explain_url_refuses_host_override_variables(monkeypatch, var):
    """libpq would connect to PGHOSTADDR / the PGSERVICE entry instead of `localhost`."""
    monkeypatch.setenv(var, "203.0.113.1")
    with pytest.raises(RuntimeError, match=var):
        check_explain_url("postgresql://u:pw@localhost:5433/explain_scratch")


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_check_explain_url_accepts_local_explain_database(host):
    assert (
        check_explain_url(f"postgresql://u:pw@{host}:5433/explain_scratch").database
        == "explain_scratch"
    )


def test_main_refuses_before_connecting(monkeypatch):
    """The guard runs on the configured URL first, e.g. a `backend/.env` that points elsewhere."""
    monkeypatch.setattr(explain_matches, "get_settings", lambda: Settings(database_url="sqlite://"))
    with pytest.raises(RuntimeError, match="postgresql://"):
        main(["explain"])


@pytest.mark.parametrize("hide_done", [False, True])
def test_page_query_sql_is_the_route_query(hide_done):
    """It compiles `matches_page_query`, the function `GET /matches` runs."""
    sql = page_query_sql(user_id=7, hide_done=hide_done)
    assert (
        "LEFT OUTER JOIN user_matches ON matches.id = user_matches.match_id AND user_matches.user_id = 7"
        in sql
    )
    assert "ORDER BY matches.utc_date DESC, matches.external_id DESC" in sql
    assert "LIMIT 20" in sql
    assert ("user_matches.is_done IS NULL" in sql) is hide_done
    assert "matches.utc_date <=" not in sql


def test_page_query_sql_with_a_cursor_is_the_load_more_query():
    sql = page_query_sql(user_id=7, hide_done=True, cursor=(datetime(2020, 5, 1, 15, 0), 4242))
    assert "matches.utc_date <= '2020-05-01 15:00:00'" in sql
    assert "matches.external_id < 4242" in sql


def test_page_query_sql_oldest_first_and_by_competition():
    sql = page_query_sql(
        user_id=7,
        hide_done=False,
        cursor=(datetime(2020, 5, 1, 15, 0), 4242),
        ascending=True,
        competition_id=2001,
    )
    assert "ORDER BY matches.utc_date ASC, matches.external_id ASC" in sql
    assert "matches.utc_date >= '2020-05-01 15:00:00'" in sql
    assert "matches.external_id > 4242" in sql
    assert "competitions.external_id = 2001" in sql


@pytest.mark.postgres_only
def test_seed_and_explain_on_postgres():
    """A small seed and explain on this run's own `explain_<hash>` database on the local test server."""
    name = "explain_" + hashlib.sha256(test_engine.url.database.encode()).hexdigest()[:16]
    with test_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as admin:
        admin.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.execute(text(f'CREATE DATABASE "{name}"'))
        engine = create_engine(
            check_explain_url(
                test_engine.url.set(database=name).render_as_string(hide_password=False)
            )
        )
        try:
            Base.metadata.create_all(engine)

            assert seed(engine, 300, n_users=3) == {"matches": 300, "users": 3, "user_matches": 45}
            report = explain(engine, user_id=1)

            assert report.startswith("-- matches: 300")
            for page in (
                "first page",
                "Load More after the match 151 down",
                "oldest first, first page",
                "oldest first, Load More after the middle match",
                "competition 2001, first page",
            ):
                for hide_done in ("false", "true"):
                    assert f"-- {page}, hide_done={hide_done}, user 1" in report
            assert report.count("Execution Time") == 10
            assert "Index Cond: (utc_date <=" in report
            assert "Index Cond: (utc_date >=" in report

            # The app can list the seeded data: every row serializes like GET /matches does it.
            with Session(engine) as db:
                rows = db.execute(matches_page_query(user_id=1, hide_done=False, limit=100)).all()
                assert len(rows) == 100
                for match, _ in rows:
                    MatchSchema.model_validate(match)
        finally:
            engine.dispose()
            admin.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
