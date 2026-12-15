import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from app.config import DEFAULT_SYNC_START_DATE, LOOKBACK_DAYS
from app.models import Competition, Match, SyncMetadata, Team
from app.schemas import CompetitionSchema, MatchSchema, ScoreSchema, ScoreValues, TeamSchema
from app.scripts import sync_db
from app.scripts.sync_db import get_sync_start_date, upsert_competition, upsert_match, upsert_team
from app.services.football_api import AllCompetitionsFailedError


def test_get_sync_start_date_empty_db(db_session):
    result = get_sync_start_date(db_session)
    assert result == DEFAULT_SYNC_START_DATE


def test_get_sync_start_date_with_existing_match(db_session):
    """Counts back from the latest match, not the first one inserted."""
    latest_match_date = datetime(2026, 1, 15)
    db_session.add_all(
        [
            Match(external_id=910001, utc_date=latest_match_date),
            Match(external_id=910002, utc_date=datetime(2025, 6, 1)),
        ]
    )
    db_session.flush()
    result = get_sync_start_date(db_session)

    expected_date = (latest_match_date - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    assert result == expected_date


def test_upsert_competition_success(mock_db, sample_competition):
    upsert_competition(mock_db, sample_competition)
    assert mock_db.execute.call_count == 1

    call_args = mock_db.execute.call_args[0][0]
    inserted_values = call_args.compile().params
    assert "id" not in inserted_values  # the database assigns it (#31)
    assert inserted_values["external_id"] == sample_competition.id
    assert inserted_values["name"] == sample_competition.name
    assert inserted_values["code"] == sample_competition.code


def test_upsert_competition_fail(mock_db, sample_competition):
    mock_db.execute.side_effect = SQLAlchemyError("Database connection lost")
    with pytest.raises(SQLAlchemyError) as excinfo:
        upsert_competition(mock_db, sample_competition)

    assert "Database connection lost" in str(excinfo.value)
    assert mock_db.execute.call_count == 1


def test_upsert_competition_statement_structure(mock_db, sample_competition):
    upsert_competition(mock_db, sample_competition)
    stmt = mock_db.execute.call_args[0][0]
    compiled_stmt = str(stmt.compile(dialect=postgresql.dialect()))

    assert "INSERT INTO competitions" in compiled_stmt
    assert "ON CONFLICT (external_id) DO UPDATE SET" in compiled_stmt
    assert "name =" in compiled_stmt
    assert "code =" in compiled_stmt


def test_upsert_team_success(mock_db, sample_team):
    upsert_team(mock_db, sample_team)
    assert mock_db.execute.call_count == 1

    call_args = mock_db.execute.call_args[0][0]
    inserted_values = call_args.compile().params

    assert "id" not in inserted_values  # the database assigns it (#31)
    assert inserted_values["external_id"] == sample_team.id
    assert inserted_values["name"] == sample_team.name
    assert inserted_values["short_name"] == sample_team.short_name
    assert inserted_values["tla"] == sample_team.tla


def test_upsert_team_fail(mock_db, sample_team):
    mock_db.execute.side_effect = SQLAlchemyError("Connection Timeout")

    with pytest.raises(SQLAlchemyError) as excinfo:
        upsert_team(mock_db, sample_team)

    assert "Connection Timeout" in str(excinfo.value)
    assert mock_db.execute.call_count == 1


def test_upsert_team_statement_structure(mock_db, sample_team):
    upsert_team(mock_db, sample_team)
    stmt = mock_db.execute.call_args[0][0]
    compiled_stmt = str(stmt.compile(dialect=postgresql.dialect()))

    assert "INSERT INTO teams" in compiled_stmt
    assert "ON CONFLICT (external_id) DO UPDATE SET" in compiled_stmt
    assert "short_name =" in compiled_stmt
    assert "tla =" in compiled_stmt


def test_upsert_match_success(mock_db, sample_match):
    m = sample_match
    upsert_match(mock_db, m)
    assert mock_db.execute.call_count == 1

    call_args = mock_db.execute.call_args[0][0]
    inserted_values = call_args.compile().params

    assert inserted_values["external_id"] == m.match_id
    assert inserted_values["status"] == m.status
    # The foreign keys are internal ids, looked up by the API ids (#31).
    params = list(inserted_values.values())
    assert all(i in params for i in (m.home_team.id, m.away_team.id, m.competition.id))
    assert "home_team_id" not in inserted_values
    assert inserted_values["score"] == m.score.model_dump()


def test_upsert_match_fail(mock_db, sample_match):
    m = sample_match
    mock_db.execute.side_effect = SQLAlchemyError("Insert failed")
    with pytest.raises(SQLAlchemyError) as excinfo:
        upsert_match(mock_db, m)

    assert "Insert failed" in str(excinfo.value)
    assert mock_db.execute.call_count == 1


def test_upsert_match_statement_structure(mock_db, sample_match):
    m = sample_match
    upsert_match(mock_db, m)
    stmt = mock_db.execute.call_args[0][0]
    compiled_stmt = str(stmt.compile(dialect=postgresql.dialect()))

    assert "INSERT INTO matches" in compiled_stmt
    assert "(SELECT teams.id" in compiled_stmt
    assert "(SELECT competitions.id" in compiled_stmt
    assert "ON CONFLICT (external_id) DO UPDATE SET" in compiled_stmt
    assert "home_team_id = excluded.home_team_id" in compiled_stmt
    assert "utc_date =" in compiled_stmt
    assert "score =" in compiled_stmt


@pytest.mark.parametrize(
    "event, expected_source",
    [
        (None, "local_script"),
        ({"source": "aws.events"}, "scheduled"),
        ({"source": "aws.scheduler"}, "scheduled"),  # the live hourly schedule
        ({"source": "manual"}, "manual"),
        ({"source": "custom_ui_button"}, "custom_ui_button"),
        ({}, "manual"),
    ],
)
def test_sync_data_event_routing(monkeypatch, event, expected_source):
    mock_db = MagicMock()
    monkeypatch.setattr(sync_db, "SessionLocal", lambda: mock_db)

    mock_perform_sync = MagicMock()
    monkeypatch.setattr(sync_db, "perform_sync", mock_perform_sync)

    # Execute the wrapper
    sync_db.sync_data(event=event, context=None)

    # Verify the correct source was passed down
    mock_perform_sync.assert_called_once_with(mock_db, source=expected_source)

    # Verify the DB connection was closed
    mock_db.close.assert_called_once()


def test_sync_data_handles_exception(monkeypatch):
    mock_db = MagicMock()
    monkeypatch.setattr(sync_db, "SessionLocal", lambda: mock_db)

    # Force perform_sync to crash
    mock_perform_sync = MagicMock(side_effect=Exception("Unexpected crash"))
    monkeypatch.setattr(sync_db, "perform_sync", mock_perform_sync)

    # Execute (should not raise an exception because of the try/except block)
    sync_db.sync_data(event=None)

    # Verify it rolled back and closed gracefully
    mock_db.rollback.assert_called_once()
    mock_db.close.assert_called_once()


def test_perform_sync_logic(monkeypatch, mock_db, sample_match):
    # Mock the API client and date logic
    client = MagicMock()
    client.fetch_all_matches.return_value = ([sample_match], [], [])
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)
    monkeypatch.setattr(sync_db, "get_sync_start_date", lambda db: "2026-01-01")

    # Mock sync service functions
    from app.services import sync_service

    monkeypatch.setattr(sync_service, "get_sync_freshness", lambda db, key: False)
    monkeypatch.setattr(sync_service, "update_sync_metadata", MagicMock())

    # Mock upsert functions
    upsert_comp = MagicMock()
    upsert_team = MagicMock()
    upsert_match = MagicMock()
    monkeypatch.setattr(sync_db, "upsert_competition", upsert_comp)
    monkeypatch.setattr(sync_db, "upsert_team", upsert_team)
    monkeypatch.setattr(sync_db, "upsert_match", upsert_match)

    # Execute the core logic
    sync_db.perform_sync(mock_db)

    # Verify commits happen at the end
    upsert_comp.assert_called_once()
    mock_db.commit.assert_called_once()


def test_perform_sync_does_not_close_db(monkeypatch, mock_db):
    # Setup minimal mocks to let perform_sync run
    client = MagicMock()
    client.fetch_all_matches.return_value = ([], [], [])
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)

    # Mock sync service functions
    from app.services import sync_service

    monkeypatch.setattr(sync_service, "get_sync_freshness", lambda db, key: False)
    monkeypatch.setattr(sync_service, "update_sync_metadata", MagicMock())

    sync_db.perform_sync(mock_db)

    # Ensure close was never called inside the unit
    assert mock_db.close.call_count == 0


def test_perform_sync_skips_when_fresh(monkeypatch, mock_db):
    """Verify perform_sync returns early if data is already fresh."""
    from app.services import sync_service

    mock_client = MagicMock()
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: mock_client)

    # Mock get_sync_freshness to return True (data is fresh)
    monkeypatch.setattr(sync_service, "get_sync_freshness", lambda db, key: True)
    mock_update = MagicMock()
    monkeypatch.setattr(sync_service, "update_sync_metadata", mock_update)

    # Execute
    sync_db.perform_sync(mock_db)

    # Verify API client was never called (early return)
    mock_client.fetch_all_matches.assert_not_called()
    # Verify no commit happened
    mock_db.commit.assert_not_called()


def test_perform_sync_updates_status_on_success(monkeypatch, mock_db, sample_match):
    """Verify perform_sync updates metadata status to SUCCESS on completion."""
    from app.services import sync_service

    client = MagicMock()
    client.fetch_all_matches.return_value = ([sample_match], [], [])
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)
    monkeypatch.setattr(sync_db, "get_sync_start_date", lambda db: "2026-01-01")

    mock_update = MagicMock()
    monkeypatch.setattr(sync_service, "get_sync_freshness", lambda db, key: False)
    monkeypatch.setattr(sync_service, "update_sync_metadata", mock_update)

    # Mock upsert functions
    monkeypatch.setattr(sync_db, "upsert_competition", MagicMock())
    monkeypatch.setattr(sync_db, "upsert_team", MagicMock())
    monkeypatch.setattr(sync_db, "upsert_match", MagicMock())

    # Execute
    sync_db.perform_sync(mock_db)

    # Verify update_sync_metadata was called with IN_PROGRESS at start
    assert mock_update.call_count >= 2  # At least IN_PROGRESS and SUCCESS
    # Check the final call is SUCCESS
    final_call_args = mock_update.call_args_list[-1]
    assert "SUCCESS" in final_call_args[0] or final_call_args[1].get("status") == "SUCCESS"


def test_perform_sync_updates_status_on_failure(monkeypatch, mock_db):
    """Verify perform_sync updates metadata status to FAILED on error."""
    from app.services import sync_service

    client = MagicMock()
    client.fetch_all_matches.side_effect = Exception("API Error")
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)
    monkeypatch.setattr(sync_db, "get_sync_start_date", lambda db: "2026-01-01")

    mock_update = MagicMock()
    monkeypatch.setattr(sync_service, "get_sync_freshness", lambda db, key: False)
    monkeypatch.setattr(sync_service, "update_sync_metadata", mock_update)

    # Execute (should not raise, just handle gracefully)
    sync_db.perform_sync(mock_db)

    # Verify rollback was called
    mock_db.rollback.assert_called_once()

    # Verify update_sync_metadata was called with FAILED status
    final_call_args = mock_update.call_args_list[-1]
    assert "FAILED" in final_call_args[0] or final_call_args[1].get("status") == "FAILED"


# Real upserts against the test database (SQLite or Postgres: both accept ON CONFLICT ... DO UPDATE).
# The tests above only check the statement; these run it.
def _upsert_all(db, match):
    """What perform_sync() does for one match."""
    upsert_competition(db, match.competition)
    upsert_team(db, match.home_team)
    upsert_team(db, match.away_team)
    upsert_match(db, match)


def test_upsert_match_twice_updates_instead_of_duplicating(db_session, sample_match):
    _upsert_all(db_session, sample_match)
    db_session.commit()
    first = db_session.scalars(select(Match).filter_by(external_id=sample_match.match_id)).one()
    first_id = first.id

    # The same match a week later: the API now reports a different score and status.
    later = sample_match.model_copy(
        update={
            "status": "AWARDED",
            "score": ScoreSchema(
                winner="AWAY_TEAM",
                duration="REGULAR",
                fullTime=ScoreValues(home=0, away=3),
                halfTime=ScoreValues(home=0, away=0),
            ),
        }
    )
    _upsert_all(db_session, later)
    db_session.commit()
    db_session.expire_all()

    rows = db_session.scalars(select(Match).filter_by(external_id=sample_match.match_id)).all()
    assert len(rows) == 1
    assert rows[0].id == first_id  # updated in place, not deleted and re-inserted
    assert rows[0].status == "AWARDED"
    assert rows[0].score["fullTime"] == {"home": 0, "away": 3}
    assert rows[0].score["winner"] == "AWAY_TEAM"


def test_upsert_team_and_competition_twice_updates_names(db_session, sample_match):
    _upsert_all(db_session, sample_match)
    renamed_team = sample_match.home_team.model_copy(update={"name": "Home United", "tla": "HMU"})
    renamed_comp = sample_match.competition.model_copy(
        update={"name": "Premier League 2", "code": "PL2"}
    )
    upsert_team(db_session, renamed_team)
    upsert_competition(db_session, renamed_comp)
    db_session.commit()
    db_session.expire_all()

    team = db_session.scalars(select(Team).filter_by(external_id=renamed_team.id)).one()
    assert (team.name, team.tla) == ("Home United", "HMU")
    comp = db_session.scalars(select(Competition).filter_by(external_id=renamed_comp.id)).one()
    assert (comp.name, comp.code) == ("Premier League 2", "PL2")
    assert db_session.scalar(select(func.count()).select_from(Team)) == 2
    assert db_session.scalar(select(func.count()).select_from(Competition)) == 1


# #31: teams and competitions get their `id` from the database, not from the API, so Postgres's
# id sequences advance and a row created without an id doesn't collide with a synced one.
def test_upsert_match_points_at_internal_ids(db_session, sample_match):
    # A team created first takes the low ids, so internal and API ids differ.
    db_session.add(Team(external_id=999_001, name="Already Here"))
    db_session.add(Competition(external_id=999_002, name="Already Here Cup", code="AHC"))
    db_session.flush()

    _upsert_all(db_session, sample_match)
    db_session.flush()
    db_session.expire_all()

    match = db_session.scalars(select(Match).filter_by(external_id=sample_match.match_id)).one()
    assert match.home_team.external_id == sample_match.home_team.id
    assert match.away_team.external_id == sample_match.away_team.id
    assert match.competition.external_id == sample_match.competition.id
    assert match.home_team.id != sample_match.home_team.id  # the id is ours, not the API's


def test_upsert_match_update_points_at_the_new_internal_ids(db_session, sample_match):
    db_session.add(Team(external_id=999_001, name="Already Here"))
    db_session.flush()
    _upsert_all(db_session, sample_match)

    # The API later reports a different home team (e.g. a corrected fixture).
    new_home = TeamSchema(id=777, name="Replacement FC", short_name="Replacement", tla="RFC")
    _upsert_all(db_session, sample_match.model_copy(update={"home_team": new_home}))
    db_session.flush()
    db_session.expire_all()

    match = db_session.scalars(select(Match).filter_by(external_id=sample_match.match_id)).one()
    assert match.home_team.external_id == 777
    assert match.away_team.external_id == sample_match.away_team.id


@pytest.mark.postgres_only
def test_rows_created_without_id_after_a_sync_do_not_collide(db_session):
    # The issue's case: synced teams with API ids 1 and 2, then a team added without an id.
    # Before #31, the untouched sequence gave it id 1: duplicate key "teams_pkey".
    _upsert_all(db_session, _match(3001, 1, 2, competition_id=1))
    db_session.flush()

    team = Team(external_id=999, name="New")
    competition = Competition(external_id=998, name="New Cup", code="NEW")
    db_session.add_all([team, competition])
    db_session.flush()

    assert db_session.scalar(select(func.count()).select_from(Team)) == 3
    assert db_session.scalar(select(func.count()).select_from(Competition)) == 2
    # And the sync keeps working after them.
    _upsert_all(db_session, _match(3002, 3, 4, competition_id=2))
    db_session.flush()
    assert _stored_team_ids(db_session) == [1, 2, 3, 4, 999]


# perform_sync() for real: mocked API, real upserts and sync metadata, on SQLite and Postgres.
# Only Postgres showed the bug (#7): there, one failed statement aborts the whole transaction,
# so every other match was lost and the sync still recorded SUCCESS.
def _match(match_id, home_id, away_id, competition_id=2001, **changes):
    score = ScoreSchema(
        winner="HOME_TEAM",
        duration="REGULAR",
        fullTime=ScoreValues(home=2, away=1),
        halfTime=ScoreValues(home=1, away=0),
    )
    m = MatchSchema(
        match_id=match_id,
        status="FINISHED",
        utc_date=datetime(2026, 1, 10, 15, 0),
        home_team=TeamSchema(
            id=home_id, name=f"Team {home_id}", short_name=f"T{home_id}", tla="TTT"
        ),
        away_team=TeamSchema(
            id=away_id, name=f"Team {away_id}", short_name=f"T{away_id}", tla="TTT"
        ),
        competition=CompetitionSchema(id=competition_id, name=f"Comp {competition_id}", code="CMP"),
        score=score,
    )
    # model_copy skips validation, so a test can build a match the database will refuse.
    return m.model_copy(update=changes)


def _run_sync(db, monkeypatch, matches, failed_competitions=(), expected_outcome=None):
    """Run perform_sync() with the API mocked; returns the sync_metadata row. Checks that the
    outcome it returns matches the status it stored (or `expected_outcome`, e.g. FRESH)."""
    client = MagicMock()
    client.fetch_all_matches.return_value = (matches, [], list(failed_competitions))
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)
    outcome = sync_db.perform_sync(db, source="test")
    db.expire_all()
    meta = db.scalars(select(SyncMetadata).filter_by(sync_key="matches_sync")).one()
    assert outcome == (expected_outcome or meta.status)
    return meta


def _stored_match_ids(db):
    return sorted(m.external_id for m in db.scalars(select(Match)))


def _stored_team_ids(db):
    return sorted(t.external_id for t in db.scalars(select(Team)))


def test_perform_sync_skips_a_failed_match_and_keeps_the_rest(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.scripts.sync_db")
    # teams.name is NOT NULL, so the database refuses match 1002's away team.
    nameless_team = TeamSchema.model_construct(id=4, name=None, short_name="Bad", tla="BAD")
    matches = [_match(1001, 1, 2), _match(1002, 3, 4, away_team=nameless_team), _match(1003, 5, 6)]

    meta = _run_sync(db_session, monkeypatch, matches)

    assert _stored_match_ids(db_session) == [1001, 1003]  # before and after the bad one
    assert _stored_team_ids(db_session) == [1, 2, 5, 6]  # 1002's home team (3) rolled back with it
    assert meta.status == "PARTIAL"
    assert meta.last_error.startswith("Skipped 1 of 3 matches: [1002]")
    assert "1002" in meta.last_error and "name" in meta.last_error  # the first error, briefly
    # The summary is a warning, and the failed match is logged with its traceback.
    summary = [r for r in caplog.records if r.getMessage().startswith("Skipped 1 of 3")]
    assert [r.levelno for r in summary] == [logging.WARNING]
    (skip,) = [r for r in caplog.records if r.getMessage().startswith("Skipping match")]
    assert skip.levelno == logging.WARNING and "1002" in skip.getMessage() and skip.exc_info


def test_perform_sync_rolls_back_a_failed_match_with_its_teams(db_session, monkeypatch):
    # matches.utc_date is NOT NULL: the match insert fails after its competition and teams went in.
    matches = [_match(2001, 1, 2), _match(2002, 7, 8, competition_id=2002, utc_date=None)]

    meta = _run_sync(db_session, monkeypatch, matches)

    assert _stored_match_ids(db_session) == [2001]
    assert _stored_team_ids(db_session) == [1, 2]
    assert [c.external_id for c in db_session.scalars(select(Competition))] == [2001]
    assert meta.status == "PARTIAL"
    assert meta.last_error.startswith("Skipped 1 of 2 matches: [2002]")


def test_perform_sync_lists_every_skipped_match(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.scripts.sync_db")
    matches = [_match(3000 + i, 10 + i, 20 + i, utc_date=None) for i in range(3)] + [
        _match(3100, 1, 2)
    ]

    meta = _run_sync(db_session, monkeypatch, matches)

    assert _stored_match_ids(db_session) == [3100]
    assert meta.status == "PARTIAL"
    assert meta.last_error.startswith("Skipped 3 of 4 matches: [3000, 3001, 3002]")
    # Each skipped match is logged, but only the first with a traceback.
    skips = [r for r in caplog.records if r.getMessage().startswith("Skipping match")]
    assert [bool(r.exc_info) for r in skips] == [True, False, False]


def test_perform_sync_clean_run_records_success(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.scripts.sync_db")
    meta = _run_sync(db_session, monkeypatch, [_match(4001, 1, 2), _match(4002, 3, 4)])

    assert _stored_match_ids(db_session) == [4001, 4002]
    assert meta.status == "SUCCESS"
    assert meta.last_error is None
    assert "Skipped" not in caplog.text
    assert "Starting sync (triggered by test)" in caplog.text


def test_skipped_summary_names_every_match_and_the_first_error_line():
    skipped = [(1, ValueError("bad name\n[SQL: INSERT ...]")), (2, ValueError("other"))]
    assert (
        sync_db.skipped_summary(skipped, 5)
        == "Skipped 2 of 5 matches: [1, 2]. First error (1): bad name"
    )


def test_skipped_summary_error_without_message_uses_its_type():
    assert (
        sync_db.skipped_summary([(7, KeyError())], 1)
        == "Skipped 1 of 1 matches: [7]. First error (7): KeyError"
    )


def test_skipped_summary_is_capped():
    summary = sync_db.skipped_summary([(i, ValueError("x")) for i in range(1000)], 1000)
    assert len(summary) == sync_db.SKIPPED_SUMMARY_MAX_CHARS
    assert summary.startswith("Skipped 1000 of 1000 matches: [0, 1, 2")
    assert summary.endswith("…")


def test_perform_sync_skips_a_match_that_fails_in_python(db_session, monkeypatch):
    # Not a database error: competition=None raises AttributeError inside the savepoint.
    matches = [_match(5001, 1, 2), _match(5002, 3, 4, competition=None), _match(5003, 5, 6)]

    meta = _run_sync(db_session, monkeypatch, matches)

    assert _stored_match_ids(db_session) == [5001, 5003]
    assert meta.status == "PARTIAL"
    assert meta.last_error.startswith("Skipped 1 of 3 matches: [5002]")


# How perform_sync() ends: what it returns is what the manual sync route reports (#50).


def test_perform_sync_returns_fresh_without_syncing(db_session, monkeypatch):
    from app.services.sync_service import update_sync_metadata

    update_sync_metadata(db_session, "matches_sync", status="SUCCESS")

    meta = _run_sync(db_session, monkeypatch, [_match(6001, 1, 2)], expected_outcome="FRESH")

    assert _stored_match_ids(db_session) == []
    assert meta.status == "SUCCESS"


def test_perform_sync_returns_failed_when_it_fails(db_session, monkeypatch, caplog):
    def no_token():
        raise ValueError("API token is required. Set FOOTBALL_DATA_API_TOKEN environment variable.")

    monkeypatch.setattr(sync_db, "FootballAPIClient", no_token)

    with caplog.at_level(logging.ERROR, logger="app.scripts.sync_db"):
        assert sync_db.perform_sync(db_session, source="test") == "FAILED"

    meta = db_session.scalars(select(SyncMetadata).filter_by(sync_key="matches_sync")).one()
    assert meta.status == "FAILED"
    assert meta.last_error.startswith("API token is required.")
    assert "Sync failed" in caplog.text


def test_perform_sync_fails_when_every_competition_failed(db_session, monkeypatch):
    client = MagicMock()
    client.fetch_all_matches.side_effect = AllCompetitionsFailedError(
        "All 8 competitions failed. First error (serie a): 403 Client Error"
    )
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)

    assert sync_db.perform_sync(db_session, source="test") == "FAILED"

    meta = db_session.scalars(select(SyncMetadata).filter_by(sync_key="matches_sync")).one()
    assert meta.status == "FAILED"
    assert meta.last_error == "All 8 competitions failed. First error (serie a): 403 Client Error"


def test_perform_sync_failed_competition_makes_it_partial(db_session, monkeypatch, caplog):
    """The matches of the other competitions are stored, but the sync isn't SUCCESS (#50)."""
    caplog.set_level(logging.INFO, logger="app.scripts.sync_db")
    failed = [("bundesliga", Exception("429 Client Error: Too Many Requests\nmore detail"))]

    meta = _run_sync(db_session, monkeypatch, [_match(7001, 1, 2)], failed_competitions=failed)

    assert _stored_match_ids(db_session) == [7001]
    assert meta.status == "PARTIAL"
    assert meta.last_error == (
        "Couldn't fetch competitions: ['bundesliga']. "
        "First error (bundesliga): 429 Client Error: Too Many Requests"
    )
    summary = [r for r in caplog.records if r.getMessage() == meta.last_error]
    assert [r.levelno for r in summary] == [logging.WARNING]


def test_perform_sync_partial_names_failed_competitions_and_skipped_matches(
    db_session, monkeypatch
):
    failed = [("bundesliga", Exception("429")), ("euros", Exception("500"))]
    matches = [_match(8001, 1, 2), _match(8002, 3, 4, utc_date=None)]

    meta = _run_sync(db_session, monkeypatch, matches, failed_competitions=failed)

    assert _stored_match_ids(db_session) == [8001]
    assert meta.status == "PARTIAL"
    assert meta.last_error.startswith(
        "Couldn't fetch competitions: ['bundesliga', 'euros']. First error (bundesliga): 429 "
        "Skipped 1 of 2 matches: [8002]."
    )


def test_failed_competitions_summary_is_capped():
    failed = [(f"competition {i}", ValueError("x")) for i in range(500)]
    summary = sync_db.failed_competitions_summary(failed)
    assert len(summary) == sync_db.SKIPPED_SUMMARY_MAX_CHARS
    assert summary.endswith("…")


# The CloudWatch metric filter behind the sync email alert (#37, docs/hosting/sync_alerts.md):
# it counts any sync worker log event that contains one of these phrases (case-sensitive). The
# last two are written by the Lambda runtime, not by the app. If a test below fails because a log
# line was reworded, update the pattern here, in the doc, and in the metric filter in AWS.
SYNC_ALERT_PATTERN = (
    '?"Skipped" ?"Couldn\'t fetch competitions" ?"Sync failed" ?"Sync run failed" '
    '?"Task timed out" ?"Runtime exited"'
)
SYNC_ALERT_PHRASES = re.findall(r'"([^"]+)"', SYNC_ALERT_PATTERN)
SYNC_ALERTS_DOC = Path(__file__).resolve().parents[2] / "docs" / "hosting" / "sync_alerts.md"


def _alerting_lines(caplog):
    """The log messages the metric filter would count."""
    return [
        r.getMessage()
        for r in caplog.records
        if any(phrase in r.getMessage() for phrase in SYNC_ALERT_PHRASES)
    ]


def test_sync_alert_pattern_is_the_one_in_the_doc():
    assert SYNC_ALERT_PHRASES == [
        "Skipped",
        "Couldn't fetch competitions",
        "Sync failed",
        "Sync run failed",
        "Task timed out",
        "Runtime exited",
    ]
    doc = SYNC_ALERTS_DOC.read_text(encoding="utf-8")
    assert SYNC_ALERT_PATTERN in doc  # the console copy
    # The CLI copy, in single quotes, where the shell writes the apostrophe as '\''.
    assert "PATTERN='" + SYNC_ALERT_PATTERN.replace("'", "'\\''") + "'" in doc


def test_sync_alert_fires_once_for_skipped_matches(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    matches = [_match(9001, 1, 2), _match(9002, 3, 4, utc_date=None)]

    meta = _run_sync(db_session, monkeypatch, matches)

    assert meta.status == "PARTIAL"
    assert _alerting_lines(caplog) == [meta.last_error]  # the summary, not each "Skipping match"


def test_sync_alert_fires_for_a_failed_competition(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    failed = [("bundesliga", Exception("429 Client Error: Too Many Requests"))]

    meta = _run_sync(db_session, monkeypatch, [_match(9101, 1, 2)], failed_competitions=failed)

    assert meta.status == "PARTIAL"
    assert _alerting_lines(caplog) == [meta.last_error]


def test_sync_alert_fires_for_a_failed_sync(db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    client = MagicMock()
    client.fetch_all_matches.side_effect = AllCompetitionsFailedError("All 8 competitions failed.")
    monkeypatch.setattr(sync_db, "FootballAPIClient", lambda: client)

    assert sync_db.perform_sync(db_session, source="test") == "FAILED"

    assert _alerting_lines(caplog) == ["Sync failed"]


def test_sync_alert_fires_when_an_error_escapes_perform_sync(monkeypatch, caplog):
    """E.g. the database is down, so even recording FAILED fails: the status stays IN_PROGRESS."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(sync_db, "SessionLocal", MagicMock)
    monkeypatch.setattr(sync_db, "perform_sync", MagicMock(side_effect=Exception("db down")))

    sync_db.sync_data(event={"source": "aws.scheduler"})

    assert _alerting_lines(caplog) == ["Sync run failed"]


@pytest.mark.parametrize("fresh", [False, True])
def test_sync_alert_stays_quiet_for_a_clean_or_fresh_run(db_session, monkeypatch, caplog, fresh):
    from app.services.sync_service import update_sync_metadata

    caplog.set_level(logging.INFO)
    if fresh:
        update_sync_metadata(db_session, "matches_sync", status="SUCCESS")

    _run_sync(
        db_session,
        monkeypatch,
        [_match(9201, 1, 2), _match(9202, 3, 4)],
        expected_outcome="FRESH" if fresh else None,
    )
    # sync_data's own start and finish lines too (the Lambda handler around perform_sync).
    monkeypatch.setattr(sync_db, "SessionLocal", MagicMock)
    monkeypatch.setattr(sync_db, "perform_sync", MagicMock(return_value="SUCCESS"))
    sync_db.sync_data(event={"source": "aws.scheduler"})

    assert "Sync run finished (triggered by scheduled)" in caplog.text
    assert _alerting_lines(caplog) == []
