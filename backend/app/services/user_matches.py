"""Per-user match state (`user_matches`)."""

from collections.abc import Callable

from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.models import UserMatch, utc_now

# Both dialects' Insert have on_conflict_do_update() and .excluded; the generic one has neither.
_INSERTS: dict[str, Callable[..., postgresql.Insert | sqlite.Insert]] = {
    "postgresql": postgresql.insert,
    "sqlite": sqlite.insert,
}


def set_match_done(db: Session, user_id: int, match_id: int, is_done: bool) -> None:
    """Create or update the user's row for a match in one statement, then commit.

    `match_id` is the database id (`matches.id`), not the external one. The
    statement is `INSERT ... ON CONFLICT (user_id, match_id) DO UPDATE`, so two
    requests at once can't both insert a row: the unique constraint
    `uq_user_matches_user_id_match_id` makes the second one update instead.

    The update only happens when `is_done` actually changes, so re-sending the
    same status leaves `last_updated` alone: it means "status last changed".
    """
    dialect = db.get_bind().dialect.name
    insert = _INSERTS.get(dialect)
    if insert is None:
        raise RuntimeError(f"set_match_done supports Postgres and SQLite, not {dialect}")

    stmt = insert(UserMatch).values(user_id=user_id, match_id=match_id, is_done=is_done)
    stmt = stmt.on_conflict_do_update(
        index_elements=[UserMatch.user_id, UserMatch.match_id],
        set_={"is_done": stmt.excluded.is_done, "last_updated": utc_now()},
        where=UserMatch.is_done != stmt.excluded.is_done,
    )
    db.execute(stmt)
    db.commit()
