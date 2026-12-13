"""The match list query, shared by `GET /matches` and `app.scripts.explain_matches`."""

from typing import cast

from sqlalchemy import Select, or_, select

from app.models import Match, UserMatch


def matches_page_query(
    user_id: int, hide_done: bool, limit: int, offset: int
) -> Select[tuple[Match, bool | None]]:
    """Matches newest first, each with the user's `is_done` (None when the user has no row).

    Outer join, so matches the user never touched are kept. One row per match,
    because `user_matches` has at most one row per (user, match). Run it with
    `db.execute(...)`: each row is `(Match, is_done)`.
    """
    stmt = select(Match, UserMatch.is_done).outerjoin(
        UserMatch,
        (Match.id == UserMatch.match_id) & (UserMatch.user_id == user_id),
    )
    if hide_done:
        # Same SQL as before 2.0 style (`= false OR IS NULL`), so the query plan is unchanged.
        stmt = stmt.where(or_(UserMatch.is_done == False, UserMatch.is_done.is_(None)))  # noqa: E712
    page = stmt.order_by(Match.utc_date.desc()).offset(offset).limit(limit)
    # SQLAlchemy types the column as `bool` (it's NOT NULL in user_matches); the outer join
    # makes it None for matches without a row, which the declared return type says.
    return cast(Select[tuple[Match, bool | None]], page)
