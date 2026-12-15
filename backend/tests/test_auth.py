from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.main import app
from app.models import User
from app.schemas import Token
from app.utils.security import ALGORITHM, SECRET_KEY, create_access_token
from app.utils.time_provider import get_utc_clock
from tests.conftest import MockDatetimeProvider
from tests.test_security import (
    LONG_OLD_BCRYPT_HASH,
    LONG_OLD_PASSWORD,
    OLD_BCRYPT_HASH,
    OLD_BCRYPT_PASSWORD,
)


def test_login_success(client_with_db, session_test_user):
    """Test successful login with existing session user."""
    email = session_test_user["email"]
    password = session_test_user["password"]

    # OAuth2 uses form data (username/password), not JSON
    response = client_with_db.post("/token", data={"username": email, "password": password})
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"access_token", "token_type"}
    token = Token.model_validate(data)
    assert token.access_token
    assert token.token_type == "bearer"


def test_login_invalid_credentials(client_with_db, session_test_user):
    """Test login failure with wrong password for existing session user."""
    response = client_with_db.post(
        "/token", data={"username": session_test_user["email"], "password": "wrong"}
    )
    assert response.status_code == 401


def test_login_unknown_email(client_with_db):
    response = client_with_db.post(
        "/token", data={"username": "nobody@example.com", "password": "whatever-password"}
    )
    assert response.status_code == 401


def test_login_token_subject_is_user_id(client_with_db, session_test_user):
    response = client_with_db.post(
        "/token",
        data={"username": session_test_user["email"], "password": session_test_user["password"]},
    )

    payload = jwt.decode(response.json()["access_token"], SECRET_KEY, algorithms=[ALGORITHM])
    assert payload["sub"] == str(session_test_user["id"])


def test_login_token_works_on_a_protected_route(client_with_db, session_test_user):
    response = client_with_db.post(
        "/token",
        data={"username": session_test_user["email"], "password": session_test_user["password"]},
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    me = client_with_db.get("/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == session_test_user["email"]


def _bearer(claims: dict) -> dict:
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)}"}


def _in(minutes: int) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param(
            {"sub": "session_test_user@example.com", "exp": _in(60)}, id="email-sub-from-old-tokens"
        ),
        pytest.param({"exp": _in(60)}, id="no-sub"),
        pytest.param({"sub": "1"}, id="no-exp"),
    ],
)
def test_token_with_bad_claims_gets_401(client_with_db, session_test_user, claims):
    response = client_with_db.get("/users/me", headers=_bearer(claims))
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_expired_token_gets_401(client_with_db, session_test_user):
    token = create_access_token(
        user_id=session_test_user["id"], expires_delta=timedelta(minutes=-1)
    )

    response = client_with_db.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_token_for_deleted_user_gets_401(client_with_db, auth_headers):
    response = client_with_db.get("/users/me", headers=auth_headers("nobody@example.com"))
    assert response.status_code == 401


def _old_bcrypt_user(db_session, email: str, hashed_password: str = OLD_BCRYPT_HASH) -> User:
    user = User(email=email, hashed_password=hashed_password, is_active=True)
    db_session.add(user)
    db_session.commit()
    return user


def test_login_with_old_bcrypt_hash_upgrades_it_to_argon2(client_with_db, db_session):
    user = _old_bcrypt_user(db_session, "bcrypt_user@example.com")

    first = client_with_db.post(
        "/token", data={"username": user.email, "password": OLD_BCRYPT_PASSWORD}
    )
    assert first.status_code == 200
    db_session.refresh(user)
    assert user.hashed_password.startswith("$argon2id$")

    # The upgraded hash still accepts the same password, and isn't replaced again.
    upgraded = user.hashed_password
    second = client_with_db.post(
        "/token", data={"username": user.email, "password": OLD_BCRYPT_PASSWORD}
    )
    assert second.status_code == 200
    db_session.refresh(user)
    assert user.hashed_password == upgraded


def test_failed_login_leaves_old_bcrypt_hash_alone(client_with_db, db_session):
    user = _old_bcrypt_user(db_session, "bcrypt_wrong@example.com")

    response = client_with_db.post(
        "/token", data={"username": user.email, "password": "wrong-password"}
    )
    assert response.status_code == 401
    db_session.refresh(user)
    assert user.hashed_password == OLD_BCRYPT_HASH


def test_login_with_long_password_against_bcrypt_hash_is_401_not_500(client_with_db, db_session):
    user = _old_bcrypt_user(db_session, "bcrypt_long@example.com")

    response = client_with_db.post("/token", data={"username": user.email, "password": "a" * 100})
    assert response.status_code == 401


def test_old_account_with_long_password_still_signs_in_and_upgrades(client_with_db, db_session):
    user = _old_bcrypt_user(db_session, "bcrypt_long_ok@example.com", LONG_OLD_BCRYPT_HASH)

    response = client_with_db.post(
        "/token", data={"username": user.email, "password": LONG_OLD_PASSWORD}
    )
    assert response.status_code == 200
    db_session.refresh(user)
    assert user.hashed_password.startswith("$argon2id$")

    # Afterwards the whole password is what counts, not its first 72 bytes.
    again = client_with_db.post(
        "/token", data={"username": user.email, "password": LONG_OLD_PASSWORD}
    )
    assert again.status_code == 200
    cut = client_with_db.post(
        "/token", data={"username": user.email, "password": LONG_OLD_PASSWORD[:72]}
    )
    assert cut.status_code == 401


def test_existing_short_password_account_can_still_sign_in(client_with_db, db_session):
    from app.utils.security import hash_password

    user = User(
        email="short_pw@example.com", hashed_password=hash_password("sixsix"), is_active=True
    )
    db_session.add(user)
    db_session.commit()

    response = client_with_db.post("/token", data={"username": user.email, "password": "sixsix"})
    assert response.status_code == 200


@pytest.mark.parametrize("password, status", [("a" * 11, 422), ("a" * 12, 200)])
def test_sign_up_needs_12_characters(client_with_db, user_payload, password, status):
    response = client_with_db.post("/users", json=user_payload(password=password))

    assert response.status_code == status
    if status == 422:
        assert "password" in response.json()["detail"].lower()


SIGN_UP_TIME = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)


@pytest.fixture
def fixed_clock():
    """Serve a fixed time through `get_utc_clock`, the clock POST /users reads."""
    provider = MockDatetimeProvider(SIGN_UP_TIME)
    app.dependency_overrides[get_utc_clock] = lambda: provider
    yield provider
    app.dependency_overrides.pop(get_utc_clock, None)


def test_sign_up_records_created_at(client_with_db, db_session, user_payload, fixed_clock):
    """POST /users stores the sign-up time (issue #73), read back from the database.
    SQLite drops the time zone, so a naive value read there is UTC."""
    response = client_with_db.post("/users", json=user_payload())
    assert response.status_code == 200

    db_session.expire_all()
    created_at = db_session.get(User, response.json()["id"]).created_at
    assert created_at is not None
    assert created_at.replace(tzinfo=created_at.tzinfo or UTC) == SIGN_UP_TIME


def test_sign_up_response_does_not_include_created_at(client_with_db, user_payload, fixed_clock):
    """The column is for the database only: the API's user profile is unchanged (#73)."""
    response = client_with_db.post("/users", json=user_payload())
    assert set(response.json()) == {"id", "email", "hide_scores"}
