"""Unit tests for app/utils/security.py: pwdlib hashing and PyJWT tokens."""

import logging
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from pwdlib.exceptions import HashGenerationError

from app.utils import security
from app.utils.security import (
    ALGORITHM,
    SECRET_KEY,
    create_access_token,
    hash_password,
    verify_and_update_password,
)

# bcrypt hash of a made-up password, as passlib stored hashes before #11.
OLD_BCRYPT_PASSWORD = "old-bcrypt-made-up-pw"
OLD_BCRYPT_HASH = "$2b$04$KzanoFeXiB8MBVgjOT6VreaXXv6DJsj6jbV/uvmuv4SsSYstFJd6C"

# A made-up 96-byte password, and the hash passlib/bcrypt < 5 stored for it:
# bcrypt of its first 72 bytes (they cut longer passwords silently).
LONG_OLD_PASSWORD = "long-made-up-pw-" * 6
LONG_OLD_BCRYPT_HASH = "$2b$04$00T/aMUtWbbgRQ5WjRhQXue4UkrLiX3tnSzO96ZGVXcFCNxBJL6JK"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return verify_and_update_password(plain_password, hashed_password)[0]


# 1. Password hashing
def test_hash_password_uses_argon2id_with_owasp_settings():
    hashed = hash_password("my_secure_password")

    assert hashed.startswith("$argon2id$v=19$m=19456,t=2,p=1$")


def test_verify_password_correct():
    hashed = hash_password("test_password")
    assert verify_password("test_password", hashed) is True


def test_verify_password_incorrect():
    hashed = hash_password("test_password")
    assert verify_password("wrong_password", hashed) is False


def test_salting_logic():
    # Even with the same password, hashes should be different due to random salt
    assert hash_password("same_password") != hash_password("same_password")


def test_current_argon2_hash_needs_no_update():
    hashed = hash_password("test_password")
    assert verify_and_update_password("test_password", hashed) == (True, None)


def test_old_bcrypt_hash_verifies_and_gets_an_argon2_replacement():
    valid, new_hash = verify_and_update_password(OLD_BCRYPT_PASSWORD, OLD_BCRYPT_HASH)

    assert valid is True
    assert new_hash.startswith("$argon2id$")
    assert verify_password(OLD_BCRYPT_PASSWORD, new_hash) is True


def test_old_bcrypt_hash_rejects_wrong_password_without_update():
    assert verify_and_update_password("wrong_password", OLD_BCRYPT_HASH) == (False, None)


def test_argon2_hash_with_other_settings_is_upgraded():
    from pwdlib.hashers.argon2 import Argon2Hasher

    other = Argon2Hasher().hash("test_password")  # pwdlib's defaults: m=65536,t=3,p=4

    valid, new_hash = verify_and_update_password("test_password", other)
    assert valid is True
    assert new_hash.startswith("$argon2id$v=19$m=19456,t=2,p=1$")


def test_long_password_still_matches_its_old_truncated_bcrypt_hash():
    # bcrypt 5 raises for passwords over 72 bytes; the old hash was made from the
    # first 72, so the right password must still sign in, and be rehashed whole.
    valid, new_hash = verify_and_update_password(LONG_OLD_PASSWORD, LONG_OLD_BCRYPT_HASH)

    assert valid is True
    assert new_hash.startswith("$argon2id$")
    assert verify_password(LONG_OLD_PASSWORD, new_hash) is True
    assert verify_password(LONG_OLD_PASSWORD[:72], new_hash) is False


def test_wrong_long_password_against_bcrypt_hash_is_just_wrong():
    assert verify_and_update_password("a" * 100, OLD_BCRYPT_HASH) == (False, None)
    assert verify_and_update_password("a" * 100, LONG_OLD_BCRYPT_HASH) == (False, None)


def test_long_password_against_argon2_hash_works():
    hashed = hash_password(LONG_OLD_PASSWORD)
    assert verify_and_update_password(LONG_OLD_PASSWORD, hashed) == (True, None)
    assert verify_password(LONG_OLD_PASSWORD[:72], hashed) is False


def test_unrecognised_hash_is_wrong_and_logged_without_the_hash(caplog):
    with caplog.at_level(logging.WARNING, logger="app.utils.security"):
        assert verify_and_update_password("anything", "not-a-real-hash", user_id=7) == (False, None)

    assert "user id 7" in caplog.text
    assert "not-a-real-hash" not in caplog.text


def test_failing_to_make_the_new_hash_is_an_error_not_a_wrong_password(monkeypatch):
    # e.g. Argon2 running out of memory: must surface as a 500, not a 401.
    def fail(*args, **kwargs):
        raise HashGenerationError()

    monkeypatch.setattr(security.password_hash, "verify_and_update", fail)
    with pytest.raises(HashGenerationError):
        verify_and_update_password(OLD_BCRYPT_PASSWORD, OLD_BCRYPT_HASH)


# 2. JWT tokens
def test_create_access_token_payload():
    token = create_access_token(user_id=42)

    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    assert payload["sub"] == "42"
    assert "exp" in payload


def test_default_expiry_is_24_hours():
    token = create_access_token(user_id=1)

    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    expiration = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    minutes = (expiration - datetime.now(timezone.utc)).total_seconds() / 60
    assert 24 * 60 - 1 < minutes <= 24 * 60


def test_create_access_token_custom_expiry():
    token = create_access_token(user_id=1, expires_delta=timedelta(minutes=10))

    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    expiration = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    minutes = (expiration - datetime.now(timezone.utc)).total_seconds() / 60
    assert 9 < minutes <= 10


def test_token_is_invalid_with_wrong_secret():
    token = create_access_token(user_id=1)

    with pytest.raises(jwt.InvalidTokenError):
        jwt.decode(token, "wrong-secret-key-of-reasonable-length", algorithms=[ALGORITHM])
