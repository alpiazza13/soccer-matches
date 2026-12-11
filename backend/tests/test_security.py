"""Unit tests for app/utils/security.py: pwdlib hashing and PyJWT tokens."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.utils.security import (
    ALGORITHM,
    SECRET_KEY,
    create_access_token,
    hash_password,
    verify_and_update_password,
    verify_password,
)

# bcrypt hash of a made-up password, as passlib stored hashes before #11.
OLD_BCRYPT_PASSWORD = "old-bcrypt-made-up-pw"
OLD_BCRYPT_HASH = "$2b$04$KzanoFeXiB8MBVgjOT6VreaXXv6DJsj6jbV/uvmuv4SsSYstFJd6C"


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


def test_password_over_72_bytes_against_bcrypt_hash_is_just_wrong():
    # bcrypt 5 raises for passwords over 72 bytes; that must not become a 500.
    assert verify_and_update_password("a" * 100, OLD_BCRYPT_HASH) == (False, None)


def test_unrecognised_hash_is_just_wrong():
    assert verify_password("anything", "not-a-real-hash") is False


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
