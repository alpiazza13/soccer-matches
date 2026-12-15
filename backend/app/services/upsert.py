"""`INSERT ... ON CONFLICT` for the session's database: Postgres in production, SQLite in tests."""

from collections.abc import Callable

from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

# Both dialects' Insert have on_conflict_do_update() and .excluded; the generic one has neither.
_INSERTS: dict[str, Callable[..., postgresql.Insert | sqlite.Insert]] = {
    "postgresql": postgresql.insert,
    "sqlite": sqlite.insert,
}


def dialect_insert(db: Session) -> Callable[..., postgresql.Insert | sqlite.Insert]:
    """The `insert()` of the session's dialect, which supports `on_conflict_do_update()`."""
    dialect = db.get_bind().dialect.name
    insert = _INSERTS.get(dialect)
    if insert is None:
        raise RuntimeError(f"upserts support Postgres and SQLite, not {dialect}")
    return insert
