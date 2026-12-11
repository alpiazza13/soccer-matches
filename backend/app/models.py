from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, JSON, Boolean, Text, UniqueConstraint, Index
from sqlalchemy.orm import relationship, mapped_column, Mapped
from datetime import datetime, timezone
from app.database import Base


def utc_now() -> datetime:
    """Current UTC time. Column defaults pass this function itself, so it runs on every write."""
    return datetime.now(timezone.utc)


class Team(Base):
    __tablename__ = "teams"

    id = Column(Integer, primary_key=True, index=True)
    external_id = Column(Integer, unique=True, index=True) # ID from the Football API
    name = Column(String, nullable=False)
    short_name = Column(String)
    tla = Column(String(3)) # The 3-letter code (e.g., ARS)

    # Relationship: A team can play in many matches as home or away
    matches_as_home = relationship("Match", foreign_keys="[Match.home_team_id]", back_populates="home_team")
    matches_as_away = relationship("Match", foreign_keys="[Match.away_team_id]", back_populates="away_team")

class Match(Base):
    __tablename__ = "matches"

    id = Column(Integer, primary_key=True, index=True)
    external_id = Column(Integer, unique=True, index=True)
    utc_date = Column(DateTime, nullable=False, index=True)  # ix_matches_utc_date: GET /matches sorts by it
    status = Column(String) # e.g., FINISHED, TIMED, SCHEDULED
    
    # Foreign Keys
    home_team_id = Column(Integer, ForeignKey("teams.id"))
    away_team_id = Column(Integer, ForeignKey("teams.id"))
    competition_id = Column(Integer, ForeignKey("competitions.id"))
    user_matches = relationship("UserMatch", back_populates="match")
    
    # Scores stored as JSON for flexibility
    score = Column(JSON) # e.g., {"fullTime": {"home": 2, "away": 1}}
    
    competition = relationship("Competition", back_populates="matches")
    home_team = relationship("Team", foreign_keys=[home_team_id], back_populates="matches_as_home")
    away_team = relationship("Team", foreign_keys=[away_team_id], back_populates="matches_as_away")

    created_at = Column(DateTime, default=utc_now)

class Competition(Base):
    __tablename__ = "competitions"
    id = Column(Integer, primary_key=True)
    external_id = Column(Integer, unique=True)
    name = Column(String)
    code = Column(String)

    matches = relationship("Match", back_populates="competition")

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False) # For email verification
    hide_scores: Mapped[bool] = mapped_column(Boolean, default=False)

    user_matches = relationship("UserMatch", back_populates="user", cascade="all, delete-orphan")

class UserMatch(Base):
    """
    The 'Join' table that tracks if a specific user has finished a specific match.
    At most one row per (user, match): the toggle route upserts on that constraint.
    """
    __tablename__ = "user_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "match_id", name="uq_user_matches_user_id_match_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    match_id = Column(Integer, ForeignKey("matches.id"), nullable=False)
    
    is_done: Mapped[bool] = mapped_column(default=False)
    notes = Column(String, nullable=True) # Optional: for future 'take notes' feature
    last_updated = Column(DateTime, default=utc_now, onupdate=utc_now)

    user = relationship("User", back_populates="user_matches")
    match = relationship("Match", back_populates="user_matches")

class SyncMetadata(Base):
    __tablename__ = "sync_metadata"

    id: Mapped[int] = mapped_column(primary_key=True)
    sync_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    last_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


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
    email: Mapped[str] = mapped_column(String, nullable=False)  # the username exactly as typed
    ip: Mapped[str | None] = mapped_column(String, nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
