"""Model column defaults: timestamps are taken when each row is written, not at import."""

from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import insert, select

from app.models import Match, User, UserMatch

T1 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
T3 = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)


def naive(dt: datetime) -> datetime:
    """The columns are `DateTime` without a time zone, so SQLite hands back naive UTC values."""
    return dt.replace(tzinfo=None)


def at(clock, when: datetime) -> None:
    """Set what `datetime.now()` returns inside `app.models`."""
    clock.now.return_value = when


def make_user(db_session, email: str = "timestamps@example.com") -> User:
    user = User(email=email, hashed_password="not-a-real-hash")
    db_session.add(user)
    db_session.commit()
    return user


def test_match_created_at_is_taken_per_insert(db_session):
    with patch("app.models.datetime") as clock:
        at(clock, T1)
        first = Match(external_id=90001, utc_date=naive(T1))
        db_session.add(first)
        db_session.commit()

        at(clock, T2)
        second = Match(external_id=90002, utc_date=naive(T2))
        db_session.add(second)
        db_session.commit()

    assert naive(first.created_at) == naive(T1)
    assert naive(second.created_at) == naive(T2)


def test_match_created_at_is_set_by_core_insert(db_session):
    """The sync inserts matches with a Core `insert()`, not the ORM; the default must apply there too."""
    with patch("app.models.datetime") as clock:
        at(clock, T2)
        db_session.execute(insert(Match).values(external_id=90003, utc_date=naive(T1)))

    created_at = db_session.execute(
        select(Match.created_at).where(Match.external_id == 90003)
    ).scalar_one()
    assert naive(created_at) == naive(T2)


def test_user_match_last_updated_moves_on_every_change(db_session, persisted_match):
    user = make_user(db_session)

    with patch("app.models.datetime") as clock:
        at(clock, T1)
        user_match = UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=False)
        db_session.add(user_match)
        db_session.commit()
        assert naive(user_match.last_updated) == naive(T1)

        at(clock, T2)
        user_match.is_done = True
        db_session.commit()
        assert naive(user_match.last_updated) == naive(T2)

        at(clock, T3)
        user_match.is_done = False
        db_session.commit()
        assert naive(user_match.last_updated) == naive(T3)


def test_user_match_last_updated_unchanged_when_nothing_changes(db_session, persisted_match):
    """Setting the same value issues no UPDATE, so `last_updated` means "status last changed"."""
    user = make_user(db_session)

    with patch("app.models.datetime") as clock:
        at(clock, T1)
        user_match = UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=True)
        db_session.add(user_match)
        db_session.commit()

        at(clock, T2)
        # Load the row first, as the toggle route does; assigning to an expired
        # attribute would count as a change and issue an UPDATE.
        loaded = db_session.scalars(select(UserMatch).where(UserMatch.id == user_match.id)).one()
        loaded.is_done = True
        db_session.commit()

    assert naive(loaded.last_updated) == naive(T1)


def test_toggle_route_sets_last_updated_only_when_status_changes(
    client_with_db, db_session, persisted_match, session_test_user
):
    """Through `POST /matches/{id}/status`: a repeated status keeps the time, a change moves it."""
    url = f"/matches/{persisted_match.external_id}/status"
    headers = session_test_user["headers"]

    def last_updated() -> datetime:
        db_session.expire_all()
        row = db_session.scalars(
            select(UserMatch).where(UserMatch.match_id == persisted_match.id)
        ).one()
        return naive(row.last_updated)

    with patch("app.models.datetime") as clock:
        at(clock, T1)
        assert (
            client_with_db.post(url, params={"is_done": True}, headers=headers).status_code == 200
        )
        assert last_updated() == naive(T1)

        at(clock, T2)
        assert (
            client_with_db.post(url, params={"is_done": True}, headers=headers).status_code == 200
        )
        assert last_updated() == naive(T1)

        at(clock, T3)
        assert (
            client_with_db.post(url, params={"is_done": False}, headers=headers).status_code == 200
        )
        assert last_updated() == naive(T3)
