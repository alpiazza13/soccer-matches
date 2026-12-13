"""`matches_page_query`, the `select()` behind `GET /matches`, run directly."""

from datetime import datetime

from sqlalchemy import Select

from app.models import Match, User, UserMatch
from app.services.matches import matches_page_query


def make_user(db_session, email: str) -> User:
    user = User(email=email, hashed_password="not-a-real-hash")
    db_session.add(user)
    db_session.flush()
    return user


def page(db_session, user_id: int, hide_done: bool) -> list[tuple[int | None, bool | None]]:
    stmt = matches_page_query(user_id, hide_done, limit=100, offset=0)
    assert isinstance(stmt, Select)
    return [(match.external_id, is_done) for match, is_done in db_session.execute(stmt).all()]


def test_page_shows_only_this_users_state_and_hides_only_their_done_matches(db_session):
    alice = make_user(db_session, "alice-page@example.com")
    bob = make_user(db_session, "bob-page@example.com")
    done, undone, untouched = (
        Match(external_id=920001, utc_date=datetime(2026, 3, 3)),
        Match(external_id=920002, utc_date=datetime(2026, 3, 2)),
        Match(external_id=920003, utc_date=datetime(2026, 3, 1)),
    )
    db_session.add_all([done, undone, untouched])
    db_session.flush()
    db_session.add_all(
        [
            UserMatch(user_id=alice.id, match_id=done.id, is_done=True),
            UserMatch(user_id=alice.id, match_id=undone.id, is_done=False),
            UserMatch(user_id=bob.id, match_id=undone.id, is_done=True),
        ]
    )
    db_session.flush()

    # Newest first; None where the user has no row. Bob's tick doesn't show in Alice's list.
    assert page(db_session, alice.id, hide_done=False) == [
        (920001, True),
        (920002, False),
        (920003, None),
    ]
    assert page(db_session, bob.id, hide_done=False) == [
        (920001, None),
        (920002, True),
        (920003, None),
    ]

    # hide_done drops only the user's own done matches: Alice's `False` row and no row both stay.
    assert page(db_session, alice.id, hide_done=True) == [(920002, False), (920003, None)]
    assert page(db_session, bob.id, hide_done=True) == [(920001, None), (920003, None)]
