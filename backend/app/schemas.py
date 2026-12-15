from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import Competition, Match, Team

# Config for schemas sent in responses. The serializer always writes a field that has a default
# (`is_done`, `short_name`, …), so the OpenAPI schema marks it required. The frontend types are
# generated from that schema (scripts/gen-api-types.sh): without this, `is_done` would be typed as
# optional although every response has it. Validation is unchanged: the default still applies.
RESPONSE_SCHEMA = ConfigDict(json_schema_serialization_defaults_required=True)


class TeamSchema(BaseModel):
    """Data structure for Teams."""

    id: int = Field(alias=Team.external_id.key)
    name: str
    short_name: str | None = None
    tla: str | None = None

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, **RESPONSE_SCHEMA)


class MatchSort(StrEnum):
    """`GET /matches`' order (#54): by kick-off time, newest or oldest first."""

    DATE_DESC = "date_desc"
    DATE_ASC = "date_asc"


class CompetitionSchema(BaseModel):
    """Data structure for Competitions."""

    id: int = Field(alias=Competition.external_id.key)
    name: str
    code: str

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, **RESPONSE_SCHEMA)


class ScoreValues(BaseModel):
    """Sub-structure for actual score numbers."""

    home: int | None = None
    away: int | None = None
    model_config = ConfigDict(from_attributes=True, extra="allow", **RESPONSE_SCHEMA)


class ScoreSchema(BaseModel):
    """Structured score data with 'extra=allow' for API flexibility."""

    winner: str | None = None
    duration: str
    fullTime: ScoreValues
    halfTime: ScoreValues | None = None

    # if the API adds new fields, Pydantic will still accept them in _extract_match_info and store them in the object
    model_config = ConfigDict(from_attributes=True, extra="allow", **RESPONSE_SCHEMA)


class MatchSchema(BaseModel):
    """
    The master structure for a Match.
    Nests Team and Competition schemas for full type-safety.
    """

    match_id: int = Field(alias=Match.external_id.key)  # use external_id from DB as match_id
    status: str
    utc_date: datetime
    home_team: TeamSchema
    away_team: TeamSchema
    competition: CompetitionSchema
    score: ScoreSchema
    is_done: bool = False

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, **RESPONSE_SCHEMA)

    @field_validator("utc_date")
    @classmethod
    def _utc_date_is_utc(cls, value: datetime) -> datetime:
        """The column holds naive UTC wall-clock time: say it's UTC, so the API sends
        `2026-12-06T15:00:00Z`, not `2026-12-06T15:00:00`, which a browser reads as local time
        (each card showed the UTC clock time; #80). An aware value (the sync's) is kept."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=12)


class Token(BaseModel):
    access_token: str
    token_type: str


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    hide_scores: bool
    # Whether the user has uploaded their own icon; if so, `GET /users/me/icon` returns it.
    has_custom_icon: bool

    model_config = ConfigDict(from_attributes=True)


class IconUpload(BaseModel):
    """Body of `PUT /users/me/icon`: the cropped icon as a PNG data URL.

    The size and format checks are in app/services/user_icons.py (over 100 KB
    gets 413 there). `max_length` only spares decoding a huge string: the JSON
    body is already read by then, and what bounds its size (and memory) is
    Lambda's 6 MB request payload limit."""

    data_url: str = Field(
        max_length=1_000_000,
        examples=["data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAIAAAACA..."],
    )


class IconResponse(BaseModel):
    """Result of `GET /users/me/icon`: the user's icon, ready for an `<img src>` or a tab icon."""

    data_url: str


class MatchCountResponse(BaseModel):
    """Result of `GET /matches/count` (#80): how many matches the list's filters give."""

    count: int


class UserMatchResponse(BaseModel):
    user_id: int
    match_id: int
    is_done: bool

    model_config = ConfigDict()


class UserSettingsUpdate(BaseModel):
    hide_scores: bool


class MessageResponse(BaseModel):
    """A response that carries only a human-readable message."""

    message: str


class ErrorDetail(BaseModel):
    """The body of every error the API sends on purpose: an `HTTPException`, e.g.
    `{"detail": "Incorrect email or password"}`, and a 422 (main.py's validation handler).
    Only used to document error responses in OpenAPI (app/api/openapi.py)."""

    detail: str


class SyncTriggerResponse(BaseModel):
    """Result of `POST /api/matches/sync`."""

    success: bool
    message: str


class SyncStatusResponse(BaseModel):
    """Result of `GET /api/matches/sync/status`."""

    last_run_at: datetime | None
    is_fresh: bool
    # IN_PROGRESS, SUCCESS, PARTIAL (some competitions or matches skipped) or FAILED;
    # None if no sync has run.
    status: str | None
