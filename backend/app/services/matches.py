"""The match list query, shared by `GET /matches` and `app.scripts.explain_matches`."""

from datetime import datetime
from typing import cast

from sqlalchemy import Select, and_, func, or_, select

from app.models import Competition, Match, Team, UserMatch


def matches_page_query(
    user_id: int,
    hide_done: bool,
    limit: int,
    cursor: tuple[datetime, int] | None = None,
    *,
    ascending: bool = False,
    competition_id: int | None = None,
    competition_ids: list[int] | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Select[tuple[Match, bool | None]]:
    """One page of matches, each with the user's `is_done` (None when the user has no row).

    Ordered by `(utc_date, external_id)`, newest first, or oldest first with `ascending` (#54),
    so matches that kick off at the same time keep one order. `cursor` is the
    `(utc_date, external_id)` of the last match of the previous page (a naive UTC datetime, as
    stored): only matches strictly after it in that order come back, so older ones newest
    first and newer ones oldest first. Keyset paging, not an offset, so ticking a match done
    between pages with `hide_done` shifts nothing (#48).

    `competition_ids` are competitions' `external_id`s (football-data.org's ids, as the API
    sends them): only their matches come back; unknown ids are ignored.

    `search` (#74) keeps the matches whose home or away team has it in its `name`,
    `short_name` or `tla`, ignoring case; `%` and `_` in it are matched literally. The caller
    trims it; None or "" means no search. A subquery of team ids rather than a join, so the
    match rows and the index plan stay as they are.

    `date_from` and `date_to` (#80, naive UTC) keep the matches with
    `date_from <= utc_date < date_to`, either one alone too: a plain range on ix_matches_utc_date.

    Outer join, so matches the user never touched are kept. One row per match,
    because `user_matches` has at most one row per (user, match). Run it with
    `db.execute(...)`: each row is `(Match, is_done)`.
    """
    stmt = _filtered(
        select(Match, UserMatch.is_done),
        user_id,
        hide_done,
        competition_id=competition_id,
        competition_ids=competition_ids,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )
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


def matches_count_query(
    user_id: int,
    hide_done: bool,
    *,
    competition_id: int | None = None,
    competition_ids: list[int] | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Select[tuple[int]]:
    """How many matches `matches_page_query` would return over all its pages, with the same
    filters (#80): `GET /matches/count`. Run it with `db.scalar(...)`."""
    return _filtered(
        select(func.count(Match.id)),
        user_id,
        hide_done,
        competition_id=competition_id,
        competition_ids=competition_ids,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )


def _filtered[T: tuple](
    stmt: Select[T],
    user_id: int,
    hide_done: bool,
    *,
    competition_id: int | None,
    competition_ids: list[int] | None,
    search: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> Select[T]:
    """`stmt` from `matches` outer-joined to the user's `user_matches` rows, with the list's
    filters, shared by the page and the count so the two always agree."""
    stmt = stmt.select_from(Match).outerjoin(
        UserMatch,
        (Match.id == UserMatch.match_id) & (UserMatch.user_id == user_id),
    )
    if hide_done:
        # Same SQL as before 2.0 style (`= false OR IS NULL`), so the query plan is unchanged.
        stmt = stmt.where(or_(UserMatch.is_done == False, UserMatch.is_done.is_(None)))  # noqa: E712
    selected_competitions = [*(competition_ids or [])]
    if competition_id is not None:
        selected_competitions.append(competition_id)
    if selected_competitions:
        if len(selected_competitions) == 1:
            competition_row = select(Competition.id).where(
                Competition.external_id == selected_competitions[0]
            )
            stmt = stmt.where(Match.competition_id == competition_row.scalar_subquery())
        else:
            competition_row = select(Competition.id).where(
                Competition.external_id.in_(selected_competitions)
            )
            stmt = stmt.where(Match.competition_id.in_(competition_row))
    if search:
        team_ids = select(Team.id).where(
            or_(
                Team.name.icontains(search, autoescape=True),
                Team.short_name.icontains(search, autoescape=True),
                Team.tla.icontains(search, autoescape=True),
            )
        )
        stmt = stmt.where(or_(Match.home_team_id.in_(team_ids), Match.away_team_id.in_(team_ids)))
    if date_from is not None:
        stmt = stmt.where(Match.utc_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Match.utc_date < date_to)
    return stmt
