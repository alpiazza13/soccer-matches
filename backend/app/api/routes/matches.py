"""Match routes: the paginated list, the competitions to filter it by, and the per-user
completion toggle."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models import Competition
from app.models import Match as MatchModel
from app.schemas import (
    CompetitionSchema,
    ErrorDetail,
    MatchCountResponse,
    MatchSchema,
    MatchSort,
    UserMatchResponse,
)
from app.services.matches import matches_count_query, matches_page_query
from app.services.user_matches import set_match_done

logger = logging.getLogger(__name__)

router = APIRouter(tags=["matches"])


def _naive_utc(name: str, value: datetime) -> datetime:
    """The column holds naive UTC; an aware value would be compared in the session's zone.

    `422` for an aware value whose UTC time falls outside the years 1 to 9999 (e.g.
    `0001-01-01T00:00:00+05:00`), which `astimezone` can't represent: it would otherwise be a 500.
    """
    if value.tzinfo is None:
        return value
    try:
        return value.astimezone(UTC).replace(tzinfo=None)
    except OverflowError:
        raise HTTPException(status_code=422, detail=f"Invalid {name}: date out of range") from None


def _cursor(
    name: str, utc_date: datetime | None, match_id: int | None
) -> tuple[datetime, int] | None:
    """`(utc_date, external_id)` from a cursor's two halves; `422` for one without the other."""
    if (utc_date is None) != (match_id is None):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid cursor: send {name}_utc_date and {name}_match_id together",
        )
    if utc_date is None or match_id is None:
        return None
    return (_naive_utc(f"{name}_utc_date", utc_date), match_id)


@dataclass(frozen=True)
class MatchFilters:
    """The filters `GET /matches` and `GET /matches/count` share, checked and normalized:
    `search` trimmed (None when empty), dates as naive UTC."""

    hide_done: bool
    competition_ids: list[int] | None
    search: str | None
    date_from: datetime | None
    date_to: datetime | None


def match_filters(
    hide_done: bool = False,
    competition_id: list[int] | None = Query(
        None,
        description="Only these competitions' matches (their external_ids). Repeat the parameter to select more than one.",
    ),
    search: str | None = Query(
        None,
        max_length=50,
        description="Only matches whose home or away team's name, short name or three-letter "
        "code contains this text, ignoring case. Trimmed; empty means no search.",
    ),
    date_from: datetime | None = Query(
        None,
        description="Only matches kicking off at or after this time. Without a time zone it is "
        "UTC; the frontend sends the start of the local day.",
    ),
    date_to: datetime | None = Query(
        None,
        description="Only matches kicking off before this time (not at it). Without a time zone "
        "it is UTC; the frontend sends the start of the day after the local 'To' day.",
    ),
) -> MatchFilters:
    if search is not None and "\x00" in search:
        # Postgres's driver refuses a NUL in a string, which would be a 500; SQLite accepts it.
        raise HTTPException(status_code=422, detail="Invalid search: must not contain NUL")
    start = None if date_from is None else _naive_utc("date_from", date_from)
    end = None if date_to is None else _naive_utc("date_to", date_to)
    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=422,
            detail="Invalid date range: date_from must be before date_to",
        )
    return MatchFilters(
        hide_done=hide_done,
        competition_ids=competition_id,
        search=(search or "").strip() or None,
        date_from=start,
        date_to=end,
    )


Filters = Annotated[MatchFilters, Depends(match_filters)]


@router.get("/matches", response_model=list[MatchSchema])
def read_matches(
    db: DbSession,
    current_user: CurrentUser,
    filters: Filters,
    limit: int = Query(20, ge=1, le=100),
    sort: MatchSort = Query(
        MatchSort.DATE_DESC, description="date_desc: newest first; date_asc: oldest first."
    ),
    before_utc_date: datetime | None = Query(
        None,
        description="date_desc only, with before_match_id: the utc_date of the last match "
        "of the previous page.",
    ),
    before_match_id: int | None = Query(
        None,
        description="date_desc only, with before_utc_date: the external_id of the last match "
        "of the previous page.",
    ),
    after_utc_date: datetime | None = Query(
        None,
        description="date_asc only, with after_match_id: the utc_date of the last match "
        "of the previous page.",
    ),
    after_match_id: int | None = Query(
        None,
        description="date_asc only, with after_utc_date: the external_id of the last match "
        "of the previous page.",
    ),
):
    """Return matches, newest first (or oldest first), with the current user's `is_done` state.

    For the next page, send the `utc_date` and `external_id` of the last match of the previous
    one: as `before_utc_date` and `before_match_id` when newest first (only older matches come
    back, #48), as `after_utc_date` and `after_match_id` when oldest first (only newer ones, #54).
    """
    before = _cursor("before", before_utc_date, before_match_id)
    after = _cursor("after", after_utc_date, after_match_id)
    ascending = sort == MatchSort.DATE_ASC
    if (before is not None and ascending) or (after is not None and not ascending):
        raise HTTPException(
            status_code=422,
            detail="Invalid cursor: use before_* with sort=date_desc, after_* with sort=date_asc",
        )
    try:
        stmt = matches_page_query(
            current_user.id,
            filters.hide_done,
            limit,
            after if ascending else before,
            ascending=ascending,
            competition_ids=filters.competition_ids,
            search=filters.search,
            date_from=filters.date_from,
            date_to=filters.date_to,
        )

        results = []
        for match_obj, is_done_flag in db.execute(stmt).all():
            schema_data = MatchSchema.model_validate(match_obj)
            schema_data.is_done = bool(is_done_flag)
            results.append(schema_data)

        return results
    except Exception as e:
        logger.exception("Reading matches from the database failed")
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/matches/count", response_model=MatchCountResponse)
def count_matches(db: DbSession, current_user: CurrentUser, filters: Filters):
    """How many matches `GET /matches` gives with these filters, over all its pages (#80): the
    list's "Showing 20 of 347 matches"."""
    try:
        stmt = matches_count_query(
            current_user.id,
            filters.hide_done,
            competition_ids=filters.competition_ids,
            search=filters.search,
            date_from=filters.date_from,
            date_to=filters.date_to,
        )
        return MatchCountResponse(count=db.scalar(stmt) or 0)
    except Exception as e:
        # As GET /matches: logged with its traceback, and the error's text kept out of the body.
        logger.exception("Counting matches in the database failed")
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/competitions", response_model=list[CompetitionSchema])
def read_competitions(db: DbSession, current_user: CurrentUser):
    """The stored competitions, by name: the match list's competition filter (#54)."""
    return db.scalars(select(Competition).order_by(Competition.name, Competition.external_id)).all()


@router.post(
    "/matches/{match_id}/status",
    response_model=UserMatchResponse,
    responses={404: {"model": ErrorDetail, "description": "No match with this external_id"}},
)
def toggle_match_done(match_id: int, is_done: bool, db: DbSession, current_user: CurrentUser):
    """Mark a match as done for the current user. `match_id` is the external_id."""
    match = db.scalar(select(MatchModel).where(MatchModel.external_id == match_id))
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    set_match_done(db, user_id=current_user.id, match_id=match.id, is_done=is_done)
    return UserMatchResponse(user_id=current_user.id, match_id=match_id, is_done=is_done)
