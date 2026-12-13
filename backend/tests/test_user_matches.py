"""One `user_matches` row per (user, match): the unique constraint and the upserting toggle (#10)."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import User, UserMatch
from app.services.user_matches import set_match_done


def rows_for(db_session, match_id: int) -> list[UserMatch]:
    db_session.expire_all()
    return list(db_session.scalars(select(UserMatch).where(UserMatch.match_id == match_id)))


def make_user(db_session, email: str) -> User:
    user = User(email=email, hashed_password="not-a-real-hash")
    db_session.add(user)
    db_session.commit()
    return user


def test_toggling_twice_leaves_one_row(
    client_with_db, db_session, persisted_match, session_test_user
):
    url = f"/matches/{persisted_match.external_id}/status"
    headers = session_test_user["headers"]

    for is_done in (True, True, False, True):
        assert (
            client_with_db.post(url, params={"is_done": is_done}, headers=headers).status_code
            == 200
        )

    rows = rows_for(db_session, persisted_match.id)
    assert len(rows) == 1
    assert rows[0].is_done is True


def test_set_match_done_creates_then_updates_one_row(db_session, persisted_match):
    user = make_user(db_session, "upsert@example.com")

    set_match_done(db_session, user_id=user.id, match_id=persisted_match.id, is_done=True)
    set_match_done(db_session, user_id=user.id, match_id=persisted_match.id, is_done=False)

    rows = rows_for(db_session, persisted_match.id)
    assert [(r.user_id, r.is_done) for r in rows] == [(user.id, False)]


def test_set_match_done_leaves_other_users_rows_alone(db_session, persisted_match):
    alice = make_user(db_session, "alice@example.com")
    bob = make_user(db_session, "bob@example.com")

    set_match_done(db_session, user_id=alice.id, match_id=persisted_match.id, is_done=True)
    set_match_done(db_session, user_id=bob.id, match_id=persisted_match.id, is_done=False)
    set_match_done(db_session, user_id=bob.id, match_id=persisted_match.id, is_done=True)
    set_match_done(db_session, user_id=bob.id, match_id=persisted_match.id, is_done=False)

    by_user = {r.user_id: r.is_done for r in rows_for(db_session, persisted_match.id)}
    assert by_user == {alice.id: True, bob.id: False}


def test_duplicate_user_match_row_is_refused(db_session, persisted_match):
    """The database itself refuses a second row for the same (user, match), whoever inserts it."""
    user = make_user(db_session, "duplicate@example.com")
    db_session.add(UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=True))
    db_session.commit()

    savepoint = db_session.begin_nested()
    db_session.add(UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=False))
    with pytest.raises(IntegrityError):
        db_session.flush()
    savepoint.rollback()

    assert len(rows_for(db_session, persisted_match.id)) == 1


@pytest.mark.postgres_only
def test_duplicate_user_match_row_is_refused_by_postgres_constraint(db_session, persisted_match):
    """On Postgres, the error names the constraint the migration adds."""
    user = make_user(db_session, "duplicate-pg@example.com")
    db_session.add(UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=True))
    db_session.commit()

    savepoint = db_session.begin_nested()
    db_session.add(UserMatch(user_id=user.id, match_id=persisted_match.id, is_done=True))
    with pytest.raises(IntegrityError, match="uq_user_matches_user_id_match_id"):
        db_session.flush()
    savepoint.rollback()


def test_set_match_done_refuses_other_databases():
    db = MagicMock()
    db.get_bind.return_value.dialect.name = "mysql"

    with pytest.raises(RuntimeError, match="not mysql"):
        set_match_done(db, user_id=1, match_id=1, is_done=True)
    db.execute.assert_not_called()
