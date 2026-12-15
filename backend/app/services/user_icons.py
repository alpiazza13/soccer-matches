"""A user's own icon (`user_icons`): checking an upload, saving, reading and removing it.

The browser crops and resizes the picture and sends a PNG as a data URL
(`data:image/png;base64,...`), the same form `GET /users/me/icon` returns, so
no binary body passes through API Gateway in either direction. Only PNG is
accepted: it is what the browser's canvas produces, and SVG (which can carry
scripts) never gets in.
"""

import base64
import binascii
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import UserIcon
from app.services.upsert import dialect_insert

DATA_URL_PREFIX = "data:image/png;base64,"
# The browser sends 128x128, usually 5-40 KB; this leaves room without letting rows grow large.
MAX_ICON_BYTES = 100_000
# Longest base64 text that can decode to MAX_ICON_BYTES: 4 characters per 3 bytes, padded.
_MAX_BASE64_LENGTH = 4 * -(-MAX_ICON_BYTES // 3)
MIN_ICON_SIDE = 16
MAX_ICON_SIDE = 512

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class IconTooLarge(ValueError):
    """The image is over `MAX_ICON_BYTES`."""


class InvalidIcon(ValueError):
    """Not a square PNG data URL within the size limits; the message says what's wrong."""


def decode_png_data_url(data_url: str) -> bytes:
    """The PNG bytes in `data_url`, after checking they really are a square PNG.

    Checks the PNG signature and the size in its header (IHDR) chunk, not every
    pixel: the image is only ever shown back to the user who uploaded it.
    """
    if not data_url.startswith(DATA_URL_PREFIX):
        raise InvalidIcon("The icon must be a PNG image")
    encoded = data_url[len(DATA_URL_PREFIX) :]
    if len(encoded) > _MAX_BASE64_LENGTH:
        raise IconTooLarge(f"The icon must be at most {MAX_ICON_BYTES // 1000} KB")
    try:
        png = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidIcon("The icon is not valid base64") from None
    if len(png) > MAX_ICON_BYTES:
        raise IconTooLarge(f"The icon must be at most {MAX_ICON_BYTES // 1000} KB")

    # Signature (8 bytes), then the IHDR chunk: length (4), type (4), width (4), height (4).
    if len(png) < 24 or not png.startswith(_PNG_SIGNATURE) or png[12:16] != b"IHDR":
        raise InvalidIcon("The icon must be a PNG image")
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    if width != height or not MIN_ICON_SIDE <= width <= MAX_ICON_SIDE:
        raise InvalidIcon(
            f"The icon must be square, between {MIN_ICON_SIDE} and {MAX_ICON_SIDE} pixels a side"
        )
    return png


def encode_png_data_url(png: bytes) -> str:
    return DATA_URL_PREFIX + base64.b64encode(png).decode("ascii")


def save_icon(db: Session, user_id: int, png: bytes, now: datetime) -> None:
    """Store the user's icon, replacing any earlier one, then commit.

    One statement (`INSERT ... ON CONFLICT (user_id) DO UPDATE`), so two uploads
    at once can't both insert: the second replaces the first.
    """
    stmt = dialect_insert(db)(UserIcon).values(user_id=user_id, png=png, updated_at=now)
    stmt = stmt.on_conflict_do_update(
        index_elements=[UserIcon.user_id],
        set_={"png": stmt.excluded.png, "updated_at": stmt.excluded.updated_at},
    )
    db.execute(stmt)
    db.commit()


def read_icon(db: Session, user_id: int) -> tuple[bytes, datetime] | None:
    """The user's PNG and when it was uploaded, or `None` if they have none."""
    row = db.execute(
        select(UserIcon.png, UserIcon.updated_at).where(UserIcon.user_id == user_id)
    ).first()
    return (row.png, row.updated_at) if row else None


def delete_icon(db: Session, user_id: int) -> None:
    """Remove the user's icon, if any, then commit. Nothing to remove is not an error."""
    icon = db.get(UserIcon, user_id)
    if icon is not None:
        db.delete(icon)
    db.commit()
