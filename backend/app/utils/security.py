# app/utils/security.py
"""Password hashing (pwdlib: Argon2, still verifying old bcrypt hashes) and JWTs (PyJWT)."""

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User

# New hashes use Argon2id with OWASP's minimum settings (19 MiB, 2 passes, 1 lane),
# sized for a small Lambda (ADR-0007). Hashes made with other settings, and bcrypt
# hashes from before pwdlib, still verify and are upgraded at the next login.
password_hash = PasswordHash(
    (
        Argon2Hasher(memory_cost=19456, time_cost=2, parallelism=1),
        BcryptHasher(),
    )
)

# JWT Configuration
# Fail fast at import: nothing that signs or checks tokens can run without it.
SECRET_KEY = get_settings().secret_key or ""
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is not set in the environment variables.")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = get_settings().access_token_expire_minutes


def hash_password(password: str) -> str:
    """Returns an Argon2id hash of the plain-text password."""
    return password_hash.hash(password)


def verify_and_update_password(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """Checks the password; returns (valid, new_hash). `new_hash` is set when the
    stored hash should be replaced (bcrypt, or Argon2 with other settings).

    A hash the hashers refuse counts as a wrong password, not an error: bcrypt 5
    raises for a password over 72 bytes checked against a bcrypt hash, and that
    must be a 401, not a 500."""
    try:
        return password_hash.verify_and_update(plain_password, hashed_password)
    except PwdlibError:
        return False, None


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Checks if the provided password matches the stored hash."""
    return verify_and_update_password(plain_password, hashed_password)[0]


def create_access_token(user_id: int, expires_delta: timedelta | None = None) -> str:
    """Generates a JWT signed with our SECRET_KEY, whose subject is the user's id."""
    if expires_delta is None:
        expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    expire = datetime.now(timezone.utc) + expires_delta
    # `sub` must be a string (RFC 7519; PyJWT checks it when decoding).
    to_encode = {"exp": expire, "sub": str(user_id)}
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


# This tells FastAPI where to look for the token (the /token endpoint)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
        )
        # Tokens from before #11 carry the email here: not a number, so 401.
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise credentials_exception

    user = db.get(User, user_id)
    if user is None:
        raise credentials_exception
    return user
