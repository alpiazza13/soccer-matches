"""Sync routes: trigger a match sync, and report when the last one ran."""

import json
import logging
from typing import Annotated

import boto3
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import CurrentUser, DbSession
from app.config import Settings, get_settings
from app.schemas import SyncStatusResponse, SyncTriggerResponse
from app.scripts.sync_db import SyncOutcome, perform_sync
from app.services.sync_service import (
    get_last_sync_status,
    get_last_sync_time,
    get_sync_freshness,
    update_sync_metadata,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sync"])

SYNC_FAILED_DETAIL = "Failed to sync with Football API. Check server logs."

# What a direct (local) sync answers, by perform_sync()'s outcome. FAILED is a 500 instead.
SYNC_MESSAGES: dict[SyncOutcome, str] = {
    "FRESH": "Data is already fresh.",
    "SUCCESS": "Database synced successfully",
    "PARTIAL": "Database synced, but some matches were skipped.",
}


@router.post("/api/matches/sync", response_model=SyncTriggerResponse)
def trigger_sync(
    db: DbSession,
    current_user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """
    Manually triggers a sync with the Football API to update local matches.
    Uses Lambda for async processing if configured, otherwise executes directly, and then
    reports how that sync ended: a failed one is a 500, as a failure to start the Lambda is.
    """
    try:
        # Check freshness first to avoid unnecessary work
        if get_sync_freshness(db, "matches_sync"):
            return SyncTriggerResponse(success=True, message="Data is already fresh.")

        if settings.use_lambda_for_sync:
            # Offload to Lambda for async execution
            lambda_client = boto3.client("lambda")
            lambda_client.invoke(
                FunctionName=settings.lambda_function_name,
                InvocationType="Event",
                Payload=json.dumps({"source": "manual_api_trigger"}),
            )
            return SyncTriggerResponse(success=True, message="Sync started in the background.")

        # Direct execution (local development or testing). perform_sync() handles its own
        # errors: it has recorded FAILED with the real error and logged it.
        outcome = perform_sync(db, source="manual_api_trigger")

    except Exception as e:
        # First, so the error is logged even if recording it below fails too (e.g. the database
        # is what failed).
        logger.exception("Manual sync failed")
        db.rollback()
        update_sync_metadata(db, "matches_sync", status="FAILED", error=str(e))
        raise HTTPException(status_code=500, detail=SYNC_FAILED_DETAIL) from e

    # Outside the try: raised inside it, this 500 would be caught above and overwrite the
    # recorded error with its own text.
    if outcome == "FAILED":
        raise HTTPException(status_code=500, detail=SYNC_FAILED_DETAIL)
    return SyncTriggerResponse(success=True, message=SYNC_MESSAGES[outcome])


@router.get("/api/matches/sync/status", response_model=SyncStatusResponse)
def get_sync_status(db: DbSession):
    """Public: when the last sync ran, how it ended, and whether the data is fresh.
    The error details (last_error) stay in the database: they aren't for the public."""
    return SyncStatusResponse(
        last_run_at=get_last_sync_time(db, "matches_sync"),
        is_fresh=get_sync_freshness(db, "matches_sync"),
        status=get_last_sync_status(db, "matches_sync"),
    )
