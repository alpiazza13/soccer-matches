from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

DATABASE_URL = get_settings().database_url

# Set but empty (e.g. a missing GitHub Actions secret): fail clearly rather than
# with SQLAlchemy's "Could not parse URL", and never fall back to the SQLite default.
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is set but empty: give it a database URL.")

engine_args: dict[str, Any] = {}
driver: str | None
try:
    driver = make_url(DATABASE_URL).get_backend_name()
except Exception:
    driver = None

if driver == "sqlite":
    engine_args["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_args)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Base class of every model in `app.models` (SQLAlchemy 2.0 typed declarations)."""


def get_db():
    """Dependency that provides a SQLAlchemy session and closes it after use."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
