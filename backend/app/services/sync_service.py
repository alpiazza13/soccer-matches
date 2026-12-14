from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SyncMetadata


def _get_sync_metadata(db: Session, sync_key: str) -> SyncMetadata | None:
    """The row for `sync_key` (unique), or None if that sync never ran."""
    return db.scalar(select(SyncMetadata).where(SyncMetadata.sync_key == sync_key))


# Helper to check if a sync is actually needed. The frontend's FRESHNESS_WINDOW_MS
# (frontend/components/RefreshButton.tsx) repeats the 300 s for its "Retry in N min": keep the two the same.
def get_sync_freshness(db: Session, sync_key: str, threshold_seconds: int = 300) -> bool:
    sync_meta = _get_sync_metadata(db, sync_key)
    if not sync_meta or not sync_meta.last_run_at:
        return False

    last_run = sync_meta.last_run_at
    if last_run.tzinfo is None:  # If the DB returns a naive datetime, assume it was UTC
        last_run = last_run.replace(tzinfo=UTC)

    time_diff = datetime.now(UTC) - last_run
    return time_diff.total_seconds() < threshold_seconds


# Helper to update metadata records
def update_sync_metadata(db: Session, sync_key: str, status: str, error: str | None = None):
    sync_meta = _get_sync_metadata(db, sync_key)
    if not sync_meta:
        sync_meta = SyncMetadata(sync_key=sync_key)
        db.add(sync_meta)

    sync_meta.last_run_at = datetime.now(UTC)
    sync_meta.status = status
    sync_meta.last_error = error
    db.commit()


def get_last_sync_time(db: Session, sync_key: str) -> datetime | None:
    sync_meta = _get_sync_metadata(db, sync_key)
    return sync_meta.last_run_at if sync_meta else None


def get_last_sync_status(db: Session, sync_key: str) -> str | None:
    """IN_PROGRESS, SUCCESS, PARTIAL (some competitions or matches skipped) or FAILED; None if
    never run."""
    sync_meta = _get_sync_metadata(db, sync_key)
    return sync_meta.status if sync_meta else None
