"""The match list query, shared by `GET /matches` and `app.scripts.explain_matches`."""
from sqlalchemy.orm import Query, Session

from app.models import Match, UserMatch


def matches_page_query(db: Session, user_id: int, hide_done: bool, limit: int, offset: int) -> Query:
    """Matches newest first, each with the user's `is_done` (None when the user has no row).

    Outer join, so matches the user never touched are kept. One row per match,
    because `user_matches` has at most one row per (user, match).
    """
    query = db.query(Match, UserMatch.is_done).outerjoin(
        UserMatch,
        (Match.id == UserMatch.match_id) & (UserMatch.user_id == user_id),
    )
    if hide_done:
        query = query.filter((UserMatch.is_done == False) | (UserMatch.is_done == None))  # noqa: E711,E712
    return query.order_by(Match.utc_date.desc()).offset(offset).limit(limit)
