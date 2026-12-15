"""The SQLAlchemy models, in 2.0 typed style: every column is `Mapped[T] = mapped_column(...)`.

Nullability comes from the annotation (`Mapped[str]` is NOT NULL, `Mapped[str | None]`
is nullable) and must match the migrations: `alembic check` in tests/test_migrations.py
fails on any difference.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    """Current UTC time. Column defaults pass this function itself, so it runs on every write."""
    return datetime.now(UTC)


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    external_id: Mapped[int | None] = mapped_column(
        unique=True, index=True
    )  # ID from the Football API
    name: Mapped[str] = mapped_column(String)
    short_name: Mapped[str | None] = mapped_column(String)
    tla: Mapped[str | None] = mapped_column(String(3))  # The 3-letter code (e.g., ARS)

    # Relationship: A team can play in many matches as home or away
    matches_as_home: Mapped[list["Match"]] = relationship(
        foreign_keys="[Match.home_team_id]", back_populates="home_team"
    )
    matches_as_away: Mapped[list["Match"]] = relationship(
        foreign_keys="[Match.away_team_id]", back_populates="away_team"
    )


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    external_id: Mapped[int | None] = mapped_column(unique=True, index=True)
    # Without a time zone: holds UTC wall-clock time. ix_matches_utc_date: GET /matches sorts by it.
    utc_date: Mapped[datetime] = mapped_column(DateTime, index=True)
    status: Mapped[str | None] = mapped_column(String)  # e.g., FINISHED, TIMED, SCHEDULED

    # Foreign Keys
    home_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    away_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    competition_id: Mapped[int | None] = mapped_column(ForeignKey("competitions.id"))
    user_matches: Mapped[list["UserMatch"]] = relationship(back_populates="match")

    # Scores stored as JSON for flexibility
    score: Mapped[dict[str, Any] | None] = mapped_column(
        JSON
    )  # e.g., {"fullTime": {"home": 2, "away": 1}}

    competition: Mapped["Competition | None"] = relationship(back_populates="matches")
    home_team: Mapped["Team | None"] = relationship(
        foreign_keys=[home_team_id], back_populates="matches_as_home"
    )
    away_team: Mapped["Team | None"] = relationship(
        foreign_keys=[away_team_id], back_populates="matches_as_away"
    )

    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now)


class Competition(Base):
    __tablename__ = "competitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[int | None] = mapped_column(unique=True)
    name: Mapped[str | None] = mapped_column(String)
    code: Mapped[str | None] = mapped_column(String)

    matches: Mapped[list["Match"]] = relationship(back_populates="competition")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)  # For email verification
    hide_scores: Mapped[bool] = mapped_column(Boolean, default=False)
    # When the account was created (POST /users sets it from its clock), in UTC. NULL for
    # accounts created before #73: their sign-up time was never recorded.
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utc_now)

    user_matches: Mapped[list["UserMatch"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    # The user's own icon, if they uploaded one. Loading it reads only `updated_at`:
    # the image itself is deferred, so a profile request doesn't fetch it.
    icon: Mapped["UserIcon | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def has_custom_icon(self) -> bool:
        """Whether the user has uploaded an icon (`UserResponse.has_custom_icon`)."""
        return self.icon is not None


class UserIcon(Base):
    """The icon a user uploaded, shown only to them: in the page header and the tab.

    One row per user (the user id is the primary key), so a new upload replaces the
    old image in place. The browser crops and resizes it before upload: `png` is a
    small square PNG (at most `MAX_ICON_BYTES` in app/services/user_icons.py).
    Deleted with the user (ORM cascade, and `ON DELETE CASCADE` in the database).
    """

    __tablename__ = "user_icons"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    png: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="icon")


class UserMatch(Base):
    """
    The 'Join' table that tracks if a specific user has finished a specific match.
    At most one row per (user, match): the toggle route upserts on that constraint.
    """

    __tablename__ = "user_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "match_id", name="uq_user_matches_user_id_match_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))

    is_done: Mapped[bool] = mapped_column(default=False)
    notes: Mapped[str | None] = mapped_column(String)  # Optional: for future 'take notes' feature
    last_updated: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now
    )

    user: Mapped["User"] = relationship(back_populates="user_matches")
    match: Mapped["Match"] = relationship(back_populates="user_matches")


class SyncMetadata(Base):
    __tablename__ = "sync_metadata"

    id: Mapped[int] = mapped_column(primary_key=True)
    sync_key: Mapped[str] = mapped_column(String, unique=True)
    last_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str | None] = mapped_column(String)
    last_error: Mapped[str | None] = mapped_column(Text)


class LoginAttempt(Base):
    """One sign-in attempt on POST /token, counted for brute-force protection (ADR-0008).

    A row is written before the password is checked and deleted again when the
    attempt succeeds or is refused with 429, so the rows that stay are failures.
    All of an email's rows go on a successful sign-in; rows older than a day are
    deleted whenever a new failure is recorded. Not linked to `users`: unknown
    emails are counted too.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_email_attempted_at", "email", "attempted_at"),
        # For the clean-up delete of rows older than a day, which filters on time alone.
        Index("ix_login_attempts_attempted_at", "attempted_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String)  # the username exactly as typed
    ip: Mapped[str | None] = mapped_column(String)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
