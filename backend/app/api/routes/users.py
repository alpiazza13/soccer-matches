"""Account routes: sign-up, login, profile, deletion and settings."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession
from app.config import Settings, get_settings
from app.models import User as UserModel
from app.schemas import (
    ErrorDetail,
    IconResponse,
    IconUpload,
    MessageResponse,
    Token,
    UserCreate,
    UserResponse,
    UserSettingsUpdate,
)
from app.services import login_attempts, user_icons
from app.utils.security import create_access_token, hash_password, verify_and_update_password
from app.utils.time_provider import DatetimeProvider, get_utc_clock

router = APIRouter(tags=["users"])


@router.post(
    "/users",
    response_model=UserResponse,
    responses={400: {"model": ErrorDetail, "description": "Email already registered"}},
)
def create_user(
    user: UserCreate,
    db: DbSession,
    clock: Annotated[DatetimeProvider, Depends(get_utc_clock)],
):
    """Create a new user. The password (at least 12 characters) is stored as an Argon2 hash."""
    # The sign-up time (users.created_at, #73) is stored but not returned: UserResponse omits it.
    existing = db.scalar(select(UserModel).where(UserModel.email == user.email))
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_pwd = hash_password(user.password)
    new_user = UserModel(
        email=user.email, hashed_password=hashed_pwd, is_active=True, created_at=clock.now()
    )
    db.add(new_user)
    try:
        db.commit()
        db.refresh(new_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Email already registered") from None

    return new_user


# The longest valid email address. Longer usernames can't belong to an account
# (sign-up validates emails), so they're refused without writing a row.
MAX_EMAIL_LENGTH = 254


def _invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Incorrect email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post(
    "/token",
    response_model=Token,
    responses={
        401: {"model": ErrorDetail, "description": "Incorrect email or password"},
        429: {
            "model": ErrorDetail,
            "description": "Too many failed sign-in attempts for this email; see the Retry-After header",
        },
    },
)
def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    clock: Annotated[DatetimeProvider, Depends(get_utc_clock)],
):
    """Sign in with the OAuth2 form (`username` is the email). After
    `login_max_failures` failures for one email within `login_window_minutes`,
    answers 429 with `Retry-After` until the oldest of them ages out (ADR-0008)."""
    if len(form_data.username) > MAX_EMAIL_LENGTH:
        raise _invalid_credentials()

    # Exactly as typed, like the account lookup below (ADR-0008).
    email = form_data.username
    now = clock.now()
    limits = login_attempts.LoginLimits(
        max_failures=settings.login_max_failures,
        window=timedelta(minutes=settings.login_window_minutes),
    )
    ip = request.client.host if request.client else None
    # Written before the password check, so concurrent guesses count against each other.
    try:
        login_attempts.start_attempt(db, email, ip, limits, now)
    except login_attempts.LoginBlocked as blocked:
        raise HTTPException(
            status_code=429,
            detail=login_attempts.blocked_message(blocked.retry_after),
            headers={"Retry-After": str(blocked.retry_after)},
        ) from None

    # Find user by email (OAuth2 uses 'username' field for the login ID)
    user = db.scalar(select(UserModel).where(UserModel.email == form_data.username))

    valid, new_hash = (False, None)
    if user:
        valid, new_hash = verify_and_update_password(
            form_data.password, user.hashed_password, user_id=user.id
        )
    if not valid or user is None:
        # Unknown emails count too, so a 429 doesn't tell whether an account exists.
        login_attempts.record_failure(db, now)
        raise _invalid_credentials()

    login_attempts.clear(db, email)
    # An old bcrypt hash (or Argon2 with older settings) is replaced now that we
    # have the plain password. No length check here: accounts from before the
    # 12-character minimum still sign in.
    if new_hash:
        user.hashed_password = new_hash
    db.commit()

    access_token = create_access_token(user_id=user.id)
    return Token(access_token=access_token, token_type="bearer")


@router.get("/users/me", response_model=UserResponse)
def read_user_me(current_user: CurrentUser):
    """Fetch the current user's profile using their JWT token."""
    return current_user


@router.delete("/users/me", response_model=MessageResponse)
def delete_user(db: DbSession, current_user: CurrentUser):
    """Delete the current user; their user_matches rows and icon go with them (cascade)."""
    db.delete(current_user)
    db.commit()
    return MessageResponse(message="Account deleted successfully")


@router.put("/users/settings", response_model=UserResponse)
def update_user_settings(settings: UserSettingsUpdate, db: DbSession, current_user: CurrentUser):
    """Update the current user's preferences (hide_scores)."""
    current_user.hide_scores = settings.hide_scores

    db.commit()
    db.refresh(current_user)
    return current_user


@router.put(
    "/users/me/icon",
    response_model=UserResponse,
    responses={
        413: {"model": ErrorDetail, "description": "The icon is larger than 100 KB"},
        422: {"model": ErrorDetail, "description": "Not a square PNG data URL"},
    },
)
def upload_icon(
    upload: IconUpload,
    db: DbSession,
    current_user: CurrentUser,
    clock: Annotated[DatetimeProvider, Depends(get_utc_clock)],
):
    """Set the current user's icon, replacing any earlier one. The body is a square PNG
    (16-512 px a side, at most 100 KB) as a data URL; the browser crops and resizes it."""
    try:
        png = user_icons.decode_png_data_url(upload.data_url)
    except user_icons.IconTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except user_icons.InvalidIcon as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    user_icons.save_icon(db, current_user.id, png, clock.now())
    return current_user


@router.get(
    "/users/me/icon",
    response_model=IconResponse,
    responses={404: {"model": ErrorDetail, "description": "The user has no icon"}},
)
def read_icon(db: DbSession, current_user: CurrentUser):
    """The current user's icon as a PNG data URL, or 404 if they haven't uploaded one."""
    icon = user_icons.read_icon(db, current_user.id)
    if icon is None:
        raise HTTPException(status_code=404, detail="No icon uploaded")
    png, updated_at = icon
    return IconResponse(data_url=user_icons.encode_png_data_url(png), updated_at=updated_at)


@router.delete("/users/me/icon", response_model=UserResponse)
def delete_icon(db: DbSession, current_user: CurrentUser):
    """Remove the current user's icon, so they see no icon again. Succeeds when there is none."""
    user_icons.delete_icon(db, current_user.id)
    return current_user
