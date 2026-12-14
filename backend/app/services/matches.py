"""The match list query, shared by `GET /matches` and `app.scripts.explain_matches`."""

from datetime import datetime
from typing import cast

from sqlalchemy import Select, and_, or_, select

from app.models import Match, UserMatch


def matches_page_query(
    user_id: int,
    hide_done: bool,
    limit: int,
    before: tuple[datetime, int] | None = None,
) -> Select[tuple[Match, bool | None]]:
    """Matches newest first, each with the user's `is_done` (None when the user has no row).

    Ordered by `(utc_date, external_id)` descending, so matches that kick off at the same
    time keep one order. `before` is the `(utc_date, external_id)` of the last match of the
    previous page (a naive UTC datetime, as stored): only matches strictly older come back.
    Keyset paging, not an offset, so ticking a match done between pages with `hide_done`
    shifts nothing (#48).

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
    if before is not None:
        before_date, before_id = before
        # `utc_date <= d` first, as a plain range the planner reads from ix_matches_utc_date;
        # the OR then drops, among matches at the cursor's time, the cursor itself and those
        # with a higher external_id (they came before it in the list).
        stmt = stmt.where(
            Match.utc_date <= before_date,
            or_(
                Match.utc_date < before_date,
                and_(Match.utc_date == before_date, Match.external_id < before_id),
            ),
        )
    page = stmt.order_by(Match.utc_date.desc(), Match.external_id.desc()).limit(limit)
    # SQLAlchemy types the column as `bool` (it's NOT NULL in user_matches); the outer join
    # makes it None for matches without a row, which the declared return type says.
    return cast(Select[tuple[Match, bool | None]], page)
