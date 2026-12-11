"""Match routes: the paginated list and the per-user completion toggle."""
from typing import List, cast

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CurrentUser, DbSession
from app.models import Match as MatchModel, UserMatch as UserMatchModel
from app.schemas import MatchSchema, UserMatchResponse

router = APIRouter(tags=["matches"])


@router.get("/matches", response_model=List[MatchSchema])
def read_matches(
    db: DbSession,
    current_user: CurrentUser,
    hide_done: bool = False,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Return matches, newest first, with the current user's `is_done` state."""
    try:
        user_id = cast(int, current_user.id)
        query = db.query(MatchModel, UserMatchModel.is_done)

        query = query.outerjoin(
            UserMatchModel,
            (MatchModel.id == UserMatchModel.match_id) & (UserMatchModel.user_id == user_id),
        )

        if hide_done:
            query = query.filter(
                (UserMatchModel.is_done == False) | (UserMatchModel.is_done == None)
            )

        query = query.order_by(MatchModel.utc_date.desc()).offset(offset).limit(limit)

        results = []
        for match_obj, is_done_flag in query.all():
            schema_data = MatchSchema.model_validate(match_obj)
            schema_data.is_done = bool(is_done_flag)
            results.append(schema_data)

        return results
    except Exception as e:
        print(f"Error reading matches from DB: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/matches/{match_id}/status", response_model=UserMatchResponse)
def toggle_match_done(match_id: int, is_done: bool, db: DbSession, current_user: CurrentUser):
    """Mark a match as done for the current user. `match_id` is the external_id."""
    match = db.query(MatchModel).filter(MatchModel.external_id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")

    user_match = db.query(UserMatchModel).filter(
        UserMatchModel.user_id == current_user.id,
        UserMatchModel.match_id == match.id,
    ).first()

    if user_match:
        user_match.is_done = is_done
    else:
        user_match = UserMatchModel(user_id=current_user.id, match_id=match.id, is_done=is_done)
        db.add(user_match)

    db.commit()
    return UserMatchResponse(user_id=cast(int, current_user.id), match_id=match_id, is_done=is_done)
