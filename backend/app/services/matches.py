"""The match list query, shared by `GET /matches` and `app.scripts.explain_matches`."""

from datetime import datetime
from typing import cast

from sqlalchemy import Select, and_, or_, select

from app.models import Competition, Match, Team, UserMatch


def matches_page_query(
    user_id: int,
    hide_done: bool,
    limit: int,
    cursor: tuple[datetime, int] | None = None,
    *,
    ascending: bool = False,
    competition_id: int | None = None,
    search: str | None = None,
) -> Select[tuple[Match, bool | None]]:
    """One page of matches, each with the user's `is_done` (None when the user has no row).

    Ordered by `(utc_date, external_id)`, newest first, or oldest first with `ascending` (#54),
    so matches that kick off at the same time keep one order. `cursor` is the
    `(utc_date, external_id)` of the last match of the previous page (a naive UTC datetime, as
    stored): only matches strictly after it in that order come back, so older ones newest
    first and newer ones oldest first. Keyset paging, not an offset, so ticking a match done
    between pages with `hide_done` shifts nothing (#48).

    `competition_id` is a competition's `external_id` (football-data.org's id, as the API
    sends it): only its matches come back; an unknown one gives no matches.

    `search` (#74) keeps the matches whose home or away team has it in its `name`,
    `short_name` or `tla`, ignoring case; `%` and `_` in it are matched literally. The caller
    trims it; None or "" means no search. A subquery of team ids rather than a join, so the
    match rows and the index plan stay as they are.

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
    if competition_id is not None:
        stmt = stmt.where(
            Match.competition_id
            == select(Competition.id)
            .where(Competition.external_id == competition_id)
            .scalar_subquery()
        )
    if search:
        team_ids = select(Team.id).where(
            or_(
                Team.name.icontains(search, autoescape=True),
                Team.short_name.icontains(search, autoescape=True),
                Team.tla.icontains(search, autoescape=True),
            )
        )
        stmt = stmt.where(or_(Match.home_team_id.in_(team_ids), Match.away_team_id.in_(team_ids)))
    if cursor is not None:
        cursor_date, cursor_id = cursor
        # The date comparison first, as a plain range the planner reads from ix_matches_utc_date;
        # the OR then drops, among matches at the cursor's time, the cursor itself and those
        # that came before it in the list.
        if ascending:
            stmt = stmt.where(
                Match.utc_date >= cursor_date,
                or_(
                    Match.utc_date > cursor_date,
                    and_(Match.utc_date == cursor_date, Match.external_id > cursor_id),
                ),
            )
        else:
            stmt = stmt.where(
                Match.utc_date <= cursor_date,
                or_(
                    Match.utc_date < cursor_date,
                    and_(Match.utc_date == cursor_date, Match.external_id < cursor_id),
                ),
            )
    if ascending:
        order = (Match.utc_date.asc(), Match.external_id.asc())
    else:
        order = (Match.utc_date.desc(), Match.external_id.desc())
    page = stmt.order_by(*order).limit(limit)
    # SQLAlchemy types the column as `bool` (it's NOT NULL in user_matches); the outer join
    # makes it None for matches without a row, which the declared return type says.
    return cast(Select[tuple[Match, bool | None]], page)
