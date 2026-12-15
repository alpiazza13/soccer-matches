import logging
import os
import sys
from datetime import timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import DEFAULT_SYNC_START_DATE, LOOKBACK_DAYS, get_settings

# Add backend to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import SessionLocal
from app.logging_config import configure_logging
from app.models import Competition, Match, Team
from app.schemas import CompetitionSchema, MatchSchema, TeamSchema
from app.services.football_api import FootballAPIClient
from app.utils.errors import first_line

logger = logging.getLogger(__name__)


def get_sync_start_date(db: Session) -> str:
    """Logic for determining the start date."""
    last_match = db.scalars(select(Match).order_by(Match.utc_date.desc()).limit(1)).first()
    if last_match:
        return (last_match.utc_date - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    return DEFAULT_SYNC_START_DATE


# Teams and competitions are keyed by `external_id` (the football-data.org id) only, like matches:
# `id` is ours, assigned by the database. Inserting the API id as `id` never advanced Postgres's
# id sequences, so any row created without one collided with a synced row (#31).
def upsert_competition(db: Session, competition: CompetitionSchema):
    """Handles Competition table logic."""
    stmt = (
        insert(Competition)
        .values(
            external_id=competition.id,
            name=competition.name,
            code=competition.code,
        )
        .on_conflict_do_update(
            index_elements=[Competition.external_id.name],
            set_={Competition.name.name: competition.name, Competition.code.name: competition.code},
        )
    )
    db.execute(stmt)


def upsert_team(db: Session, team: TeamSchema):
    """Handles Team table logic."""
    stmt = (
        insert(Team)
        .values(
            external_id=team.id,
            name=team.name,
            short_name=team.short_name,
            tla=team.tla,
        )
        .on_conflict_do_update(
            index_elements=[Team.external_id.name],
            set_={
                Team.name.name: team.name,
                Team.short_name.name: team.short_name,
                Team.tla.name: team.tla,
            },
        )
    )
    db.execute(stmt)


def _team_id(external_id: int):
    """The internal id of the team with this football-data.org id, as a scalar subquery."""
    return select(Team.id).where(Team.external_id == external_id).scalar_subquery()


def _competition_id(external_id: int):
    """The internal id of the competition with this football-data.org id, as a scalar subquery."""
    return select(Competition.id).where(Competition.external_id == external_id).scalar_subquery()


def upsert_match(db: Session, m: MatchSchema):
    """Handles Match table logic. Its teams and competition must be stored already (the sync
    upserts them first): the foreign keys are their internal ids, looked up by `external_id`."""
    # Convert the score object to a dict to ensure JSON serialization
    score_dict = m.score.model_dump()
    stmt = insert(Match).values(
        external_id=m.match_id,
        utc_date=m.utc_date,
        status=m.status,
        home_team_id=_team_id(m.home_team.id),
        away_team_id=_team_id(m.away_team.id),
        competition_id=_competition_id(m.competition.id),
        score=score_dict,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[Match.external_id.name],
        set_={
            Match.competition_id.name: stmt.excluded.competition_id,
            Match.status.name: stmt.excluded.status,
            Match.utc_date.name: stmt.excluded.utc_date,
            Match.home_team_id.name: stmt.excluded.home_team_id,
            Match.away_team_id.name: stmt.excluded.away_team_id,
            Match.score.name: stmt.excluded.score,
        },
    )
    db.execute(stmt)


SKIPPED_SUMMARY_MAX_CHARS = 2000


def _capped(summary: str) -> str:
    """At most SKIPPED_SUMMARY_MAX_CHARS characters, ending in "…" when cut."""
    if len(summary) > SKIPPED_SUMMARY_MAX_CHARS:
        return summary[: SKIPPED_SUMMARY_MAX_CHARS - 1] + "…"
    return summary


def skipped_summary(skipped: list[tuple[int, Exception]], total: int) -> str:
    """One line for logs and sync_metadata.last_error: every skipped match id, then the first
    line of the first error (the full errors, with SQL and parameters, are printed per match)."""
    ids = [match_id for match_id, _ in skipped]
    first_id, first_error = skipped[0]
    return _capped(
        f"Skipped {len(ids)} of {total} matches: {ids}. "
        f"First error ({first_id}): {first_line(first_error)}"
    )


def failed_competitions_summary(failed: list[tuple[str, Exception]]) -> str:
    """One line for logs and sync_metadata.last_error: every competition whose matches couldn't
    be fetched, then the first line of the first error (each is logged with its traceback)."""
    names = [name for name, _ in failed]
    first_name, first_error = failed[0]
    return _capped(
        f"Couldn't fetch competitions: {names}. "
        f"First error ({first_name}): {first_line(first_error)}"
    )


# How perform_sync() ended. FRESH: it didn't run, the last sync was recent. PARTIAL: some
# competitions or matches were skipped. The other three are also stored as sync_metadata.status.
SyncOutcome = Literal["FRESH", "SUCCESS", "PARTIAL", "FAILED"]


def perform_sync(db: Session, source: str = "scheduled") -> SyncOutcome:
    """Core logic to be called by both scheduled trigger and API. Handles its own errors (records
    FAILED and logs them) and returns how it ended, for the manual sync route to report."""
    from app.services.sync_service import get_sync_freshness, update_sync_metadata

    # Check freshness (Prevents redundant API calls)
    if get_sync_freshness(db, "matches_sync"):
        logger.info("Data is already fresh, nothing to sync (triggered by %s)", source)
        return "FRESH"

    try:
        logger.info("Starting sync (triggered by %s)", source)
        # Lock the database
        update_sync_metadata(db, "matches_sync", status="IN_PROGRESS")

        client = FootballAPIClient()
        start_date = get_sync_start_date(db)
        logger.info("Fetching matches from %s", start_date)
        processed_matches, _, failed_competitions = client.fetch_all_matches(date_from=start_date)

        skipped: list[tuple[int, Exception]] = []
        for m in processed_matches:
            # One SAVEPOINT per match: a failure rolls back only this match's four upserts.
            # Without it, on Postgres one failed statement aborts the whole transaction (#7).
            try:
                with db.begin_nested():
                    upsert_competition(db, m.competition)
                    upsert_team(db, m.home_team)
                    upsert_team(db, m.away_team)
                    upsert_match(db, m)
            except Exception as e:
                # One traceback per sync: a systematic failure (e.g. schema drift) would repeat
                # the same one for every match. Later ones get the message only.
                logger.warning("Skipping match %s: %s", m.match_id, e, exc_info=not skipped)
                skipped.append((m.match_id, e))

        db.commit()
        # Release lock: PARTIAL if any competition or match was skipped, so it can't pass for a
        # clean sync. (If every competition failed, fetch_all_matches raised: FAILED below.)
        problems = []
        if failed_competitions:
            problems.append(failed_competitions_summary(failed_competitions))
        if skipped:
            problems.append(skipped_summary(skipped, len(processed_matches)))
        if problems:
            summary = _capped(" ".join(problems))
            # The email alert matches this line's "Skipped" / "Couldn't fetch competitions", and
            # "Sync failed" / "Sync run failed" below: rewording one breaks the alert (#37,
            # docs/hosting/sync_alerts.md; test_sync_db.py's SYNC_ALERT_PATTERN checks them).
            logger.warning(summary)
            update_sync_metadata(db, "matches_sync", status="PARTIAL", error=summary)
            return "PARTIAL"
        update_sync_metadata(db, "matches_sync", status="SUCCESS")
        return "SUCCESS"

    except Exception as e:
        db.rollback()
        # Release lock with failure
        update_sync_metadata(db, "matches_sync", status="FAILED", error=str(e))
        logger.exception("Sync failed")
        return "FAILED"


def sync_data(event=None, context=None):
    """Entry point of the sync Lambda (its handler) and of the CLI below."""
    configure_logging()

    # Default to local script if event is totally missing
    trigger_source = "local_script"
    if event is not None:
        if event.get("source") in ("aws.events", "aws.scheduler"):  # EventBridge rule, Scheduler
            trigger_source = "scheduled"
        else:
            trigger_source = event.get("source", "manual")
    logger.info("Sync run started (triggered by %s)", trigger_source)

    db = SessionLocal()
    try:
        perform_sync(db, source=trigger_source)
    except Exception:
        logger.exception("Sync run failed")
        db.rollback()
    finally:
        db.close()
    logger.info("Sync run finished (triggered by %s)", trigger_source)


if __name__ == "__main__":
    configure_logging()
    if "sqlite" in get_settings().database_url:
        logger.error("Refusing to run sync_data against SQLite (the test database)")
        raise SystemExit(1)
    sync_data()
