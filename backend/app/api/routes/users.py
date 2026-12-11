"""Account routes: sign-up, login, profile, deletion and settings."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession
from app.models import User as UserModel
from app.schemas import MessageResponse, Token, UserCreate, UserResponse, UserSettingsUpdate
from app.utils.security import create_access_token, hash_password, verify_and_update_password

router = APIRouter(tags=["users"])


@router.post("/users", response_model=UserResponse)
def create_user(user: UserCreate, db: DbSession):
    """Create a new user. The password (at least 12 characters) is stored as an Argon2 hash."""
    existing = db.query(UserModel).filter(UserModel.email == user.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_pwd = hash_password(user.password)
    new_user = UserModel(email=user.email, hashed_password=hashed_pwd, is_active=True)
    db.add(new_user)
    try:
        db.commit()
        db.refresh(new_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Email already registered")

    return new_user


@router.post("/token", response_model=Token)
def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DbSession,
):
    # Find user by email (OAuth2 uses 'username' field for the login ID)
    user = db.query(UserModel).filter(UserModel.email == form_data.username).first()

    valid, new_hash = (False, None)
    if user:
        valid, new_hash = verify_and_update_password(
            form_data.password, user.hashed_password, user_id=user.id
        )
    if not valid:
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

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
    """Delete the current user; their user_matches rows go with them (cascade)."""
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
