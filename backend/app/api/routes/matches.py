"""Match routes: the paginated list and the per-user completion toggle."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models import Match as MatchModel
from app.schemas import ErrorDetail, MatchSchema, UserMatchResponse
from app.services.matches import matches_page_query
from app.services.user_matches import set_match_done

logger = logging.getLogger(__name__)

router = APIRouter(tags=["matches"])


@router.get("/matches", response_model=list[MatchSchema])
def read_matches(
    db: DbSession,
    current_user: CurrentUser,
    hide_done: bool = False,
    limit: int = Query(20, ge=1, le=100),
    before_utc_date: datetime | None = Query(
        None,
        description="With before_match_id: the utc_date of the last match of the previous page.",
    ),
    before_match_id: int | None = Query(
        None,
        description="With before_utc_date: the external_id of the last match of the previous page.",
    ),
):
    """Return matches, newest first, with the current user's `is_done` state.

    For the next page, send the `utc_date` and `external_id` of the last match of the previous
    one as `before_utc_date` and `before_match_id`: only older matches come back (#48).
    """
    if (before_utc_date is None) != (before_match_id is None):
        raise HTTPException(
            status_code=422,
            detail="Invalid cursor: send before_utc_date and before_match_id together",
        )
    before = None
    if before_utc_date is not None and before_match_id is not None:
        if before_utc_date.tzinfo is not None:
            # The column holds naive UTC; an aware value would be compared in the session's zone.
            before_utc_date = before_utc_date.astimezone(UTC).replace(tzinfo=None)
        before = (before_utc_date, before_match_id)
    try:
        stmt = matches_page_query(current_user.id, hide_done, limit, before)

        results = []
        for match_obj, is_done_flag in db.execute(stmt).all():
            schema_data = MatchSchema.model_validate(match_obj)
            schema_data.is_done = bool(is_done_flag)
            results.append(schema_data)

        return results
    except Exception as e:
        logger.exception("Reading matches from the database failed")
        raise HTTPException(status_code=500, detail="Internal server error") from e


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
