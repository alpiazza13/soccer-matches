"""app.scripts.seed_dev: its local-only guard, the made-up data, re-runs, and the app listing it."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.config import Settings
from app.models import Competition, Match, Team
from app.scripts import seed_dev
from app.scripts.seed_dev import FIRST_MATCH_ID, check_seed_url, main, seed
from tests.conftest import MockDatetimeProvider

NOW = datetime(2026, 3, 10, 9, 30, tzinfo=UTC)


@pytest.fixture
def clock() -> MockDatetimeProvider:
    return MockDatetimeProvider(NOW)


def counts(db) -> tuple[int, int, int]:
    return tuple(
        db.scalar(select(func.count()).select_from(model)) for model in (Competition, Team, Match)
    )


@pytest.mark.parametrize(
    "url, message",
    [
        ("not a url", "not a valid database URL"),
        ("sqlite:///soccer_tracker.db", "postgresql://"),
        ("postgresql://u:secret-pw@db.example.supabase.co:5432/postgres", "local Postgres"),
        ("postgresql://u:secret-pw@postgres:5432/matches", "local Postgres"),
        ("postgresql://u:secret-pw@db:5432/matches?host=db.example.com", "query string"),
    ],
)
def test_check_seed_url_refuses(url, message):
    with pytest.raises(RuntimeError, match=message) as excinfo:
        check_seed_url(url)
    assert "secret-pw" not in str(excinfo.value)


@pytest.mark.parametrize("var", ["PGHOSTADDR", "PGSERVICE"])
def test_check_seed_url_refuses_host_override_variables(monkeypatch, var):
    monkeypatch.setenv(var, "203.0.113.1")
    with pytest.raises(RuntimeError, match=var):
        check_seed_url("postgresql://u:pw@db:5432/matches")


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "db"])
def test_check_seed_url_accepts_local_hosts(host):
    assert check_seed_url(f"postgresql://u:pw@{host}:5432/matches").host == host


def test_main_refuses_before_connecting(monkeypatch):
    """The guard runs on the configured URL first, e.g. a `backend/.env` that points elsewhere."""
    monkeypatch.setattr(
        seed_dev,
        "get_settings",
        lambda: Settings(database_url="postgresql://u:pw@db.example.supabase.co:5432/postgres"),
    )
    monkeypatch.setattr(
        seed_dev, "create_engine", lambda *a, **k: pytest.fail("connected before checking")
    )
    with pytest.raises(RuntimeError, match="local Postgres"):
        main()


def test_seed_inserts_made_up_data(db_session, clock):
    assert seed(db_session, clock) == {"competitions": 2, "teams": 12, "matches": 30}
    db_session.flush()

    assert counts(db_session) == (2, 12, 30)
    matches = db_session.scalars(select(Match).order_by(Match.external_id)).all()
    finished = [m for m in matches if m.status == "FINISHED"]
    scheduled = [m for m in matches if m.status == "SCHEDULED"]
    assert (len(finished), len(scheduled)) == (26, 4)
    today = datetime(2026, 3, 10)
    # Finished: on the 26 days before today; scheduled: the 4 days after. Kick-offs on the hour.
    assert {(today.date() - m.utc_date.date()).days for m in finished} == set(range(1, 27))
    assert {(m.utc_date.date() - today.date()).days for m in scheduled} == {1, 2, 3, 4}
    assert all(m.utc_date.minute == 0 for m in matches)
    assert all(m.home_team_id != m.away_team_id for m in matches)
    assert all(m.score["fullTime"]["home"] is not None for m in finished)
    assert all(m.score["fullTime"]["home"] is None for m in scheduled)
    # External ids far from football-data.org's; the matches point at the seeded teams (#31).
    assert matches[0].external_id == FIRST_MATCH_ID
    assert all(t.external_id >= 990101 for t in db_session.scalars(select(Team)))
    assert all(m.home_team.external_id >= 990101 for m in matches)


def test_seed_twice_updates_instead_of_adding(db_session, clock):
    seed(db_session, clock)
    db_session.flush()
    before = db_session.execute(
        select(Match.external_id, Match.utc_date, Match.score).order_by(Match.external_id)
    ).all()

    clock.set_datetime(NOW.replace(hour=23))  # later the same day: nothing changes
    seed(db_session, clock)
    db_session.flush()
    db_session.expire_all()

    assert counts(db_session) == (2, 12, 30)
    assert (
        db_session.execute(
            select(Match.external_id, Match.utc_date, Match.score).order_by(Match.external_id)
        ).all()
        == before
    )


def test_seed_next_day_moves_the_dates(db_session, clock):
    seed(db_session, clock)
    db_session.flush()
    first = db_session.scalar(select(Match.utc_date).where(Match.external_id == FIRST_MATCH_ID))

    clock.set_datetime(datetime(2026, 3, 11, 8, tzinfo=UTC))
    seed(db_session, clock)
    db_session.flush()
    db_session.expire_all()

    assert counts(db_session) == (2, 12, 30)
    moved = db_session.scalar(select(Match.utc_date).where(Match.external_id == FIRST_MATCH_ID))
    assert (moved - first).days == 1


def test_app_lists_seeded_matches(client_with_db, db_session, session_test_user, clock):
    """`GET /matches` serves every seeded match (each passes `MatchSchema`), newest first."""
    seed(db_session, clock)
    db_session.flush()

    body = client_with_db.get("/matches?limit=100", headers=session_test_user["headers"]).json()

    assert len(body) == 30
    dates = [m["utc_date"] for m in body]
    assert dates == sorted(dates, reverse=True)
    assert body[0]["status"] == "SCHEDULED" and body[-1]["status"] == "FINISHED"
    assert {m["competition"]["name"] for m in body} == {"Demo League", "Demo Cup"}
