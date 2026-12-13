import os
import sys
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import DEFAULT_SYNC_START_DATE, LOOKBACK_DAYS, get_settings

# Add backend to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import SessionLocal
from app.models import Competition, Match, Team
from app.schemas import CompetitionSchema, MatchSchema, TeamSchema
from app.services.football_api import FootballAPIClient


def get_sync_start_date(db: Session) -> str:
    """Logic for determining the start date."""
    last_match = db.scalars(select(Match).order_by(Match.utc_date.desc()).limit(1)).first()
    if last_match:
        return (last_match.utc_date - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    return DEFAULT_SYNC_START_DATE


def upsert_competition(db: Session, competition: CompetitionSchema):
    """Handles Competition table logic."""
    stmt = (
        insert(Competition)
        .values(
            id=competition.id,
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
            id=team.id,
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


def upsert_match(db: Session, m: MatchSchema):
    """Handles Match table logic."""
    # Convert the score object to a dict to ensure JSON serialization
    score_dict = m.score.model_dump()
    stmt = (
        insert(Match)
        .values(
            external_id=m.match_id,
            utc_date=m.utc_date,
            status=m.status,
            home_team_id=m.home_team.id,
            away_team_id=m.away_team.id,
            competition_id=m.competition.id,
            score=score_dict,
        )
        .on_conflict_do_update(
            index_elements=[Match.external_id.name],
            set_={
                Match.competition_id.name: m.competition.id,
                Match.status.name: m.status,
                Match.utc_date.name: m.utc_date,
                Match.home_team_id.name: m.home_team.id,
                Match.away_team_id.name: m.away_team.id,
                Match.score.name: score_dict,
            },
        )
    )
    db.execute(stmt)


SKIPPED_SUMMARY_MAX_CHARS = 2000


def skipped_summary(skipped: list[tuple[int, Exception]], total: int) -> str:
    """One line for logs and sync_metadata.last_error: every skipped match id, then the first
    line of the first error (the full errors, with SQL and parameters, are printed per match)."""
    ids = [match_id for match_id, _ in skipped]
    first_id, first_error = skipped[0]
    first_line = (str(first_error).splitlines() or [type(first_error).__name__])[0]
    summary = (
        f"Skipped {len(ids)} of {total} matches: {ids}. First error ({first_id}): {first_line}"
    )
    if len(summary) > SKIPPED_SUMMARY_MAX_CHARS:
        summary = summary[: SKIPPED_SUMMARY_MAX_CHARS - 1] + "…"
    return summary


def perform_sync(db: Session, source: str = "scheduled"):
    """Core logic to be called by both scheduled trigger and API"""
    from app.services.sync_service import get_sync_freshness, update_sync_metadata

    # Check freshness (Prevents redundant API calls)
    if get_sync_freshness(db, "matches_sync"):
        print("Data is already fresh. Aborting. Triggered by: ", source)
        return

    try:
        print(f"Starting perform sync... Triggered by: {source}")
        # Lock the database
        update_sync_metadata(db, "matches_sync", status="IN_PROGRESS")

        client = FootballAPIClient()
        start_date = get_sync_start_date(db)
        print("Got start date = ", start_date)
        processed_matches, _ = client.fetch_all_matches(date_from=start_date)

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
                print(f"Sync Error for match {m.match_id}: {e}")
                skipped.append((m.match_id, e))

        db.commit()
        # Release lock: PARTIAL if any match was skipped, so it can't pass for a clean sync.
        if skipped:
            summary = skipped_summary(skipped, len(processed_matches))
            print(summary)
            update_sync_metadata(db, "matches_sync", status="PARTIAL", error=summary)
        else:
            update_sync_metadata(db, "matches_sync", status="SUCCESS")

    except Exception as e:
        db.rollback()
        # Release lock with failure
        update_sync_metadata(db, "matches_sync", status="FAILED", error=str(e))
        print(f"Sync failed: {e}")


def sync_data(event=None, context=None):
    """Wrapper for the CLI script"""

    # Default to local script if event is totally missing
    trigger_source = "local_script"
    if event is not None:
        if event.get("source") == "aws.events":
            trigger_source = "scheduled"
        else:
            trigger_source = event.get("source", "manual")
    print(f"Starting sync DB... Triggered by: {trigger_source}")

    db = SessionLocal()
    try:
        perform_sync(db, source=trigger_source)
    except Exception as e:
        print(f"Script sync failed: {e}")
        db.rollback()
    finally:
        db.close()
    print(f"Finished syncing db from {trigger_source}.")


if __name__ == "__main__":
    if "sqlite" in get_settings().database_url:
        print("Refusing to run sync_data in test environment")
        raise SystemExit(1)
    sync_data()
