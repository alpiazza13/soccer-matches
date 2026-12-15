"""A user's own icon: PUT, GET and DELETE /users/me/icon, and `has_custom_icon` on the profile."""

import base64
import struct
import zlib
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.models import User, UserIcon
from app.services import user_icons

T1 = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 16, 18, 30, tzinfo=UTC)


def png_bytes(width: int = 128, height: int = 128, colour: bytes = b"\xff\x00\x00\xff") -> bytes:
    """A real (decodable) RGBA PNG of one colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + colour * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


@pytest.fixture
def make_user(client_with_db, user_payload, auth_headers):
    """Sign up a user and return their auth headers."""

    def _make(email: str) -> dict:
        assert client_with_db.post("/users", json=user_payload(email=email)).status_code == 200
        return auth_headers(email)

    return _make


def icon_rows(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(UserIcon))


def test_new_user_has_no_icon(client_with_db, make_user):
    headers = make_user("noicon@example.com")

    assert client_with_db.get("/users/me", headers=headers).json()["has_custom_icon"] is False
    res = client_with_db.get("/users/me/icon", headers=headers)
    assert res.status_code == 404
    assert res.json() == {"detail": "No icon uploaded"}


def test_upload_then_read_returns_the_same_image(client_with_db, make_user, fixed_utc_clock):
    headers = make_user("upload@example.com")
    fixed_utc_clock(T1)
    url = data_url(png_bytes())

    res = client_with_db.put("/users/me/icon", json={"data_url": url}, headers=headers)
    assert res.status_code == 200
    assert res.json()["has_custom_icon"] is True

    res = client_with_db.get("/users/me/icon", headers=headers)
    assert res.status_code == 200
    assert res.json() == {"data_url": url}
    assert client_with_db.get("/users/me", headers=headers).json()["has_custom_icon"] is True


def test_second_upload_replaces_the_first(client_with_db, db_session, make_user, fixed_utc_clock):
    headers = make_user("replace@example.com")
    clock = fixed_utc_clock(T1)
    first = data_url(png_bytes(colour=b"\xff\x00\x00\xff"))
    second = data_url(png_bytes(colour=b"\x00\x00\xff\xff"))
    client_with_db.put("/users/me/icon", json={"data_url": first}, headers=headers)

    clock.set_datetime(T2)
    res = client_with_db.put("/users/me/icon", json={"data_url": second}, headers=headers)
    assert res.status_code == 200

    assert client_with_db.get("/users/me/icon", headers=headers).json() == {"data_url": second}
    assert icon_rows(db_session) == 1
    # The row records when the icon last changed.
    stored = db_session.scalar(select(UserIcon.updated_at))
    assert stored.replace(tzinfo=UTC) == T2  # SQLite returns it without a time zone


def test_users_see_only_their_own_icon(client_with_db, make_user):
    alice = make_user("alice-icon@example.com")
    bob = make_user("bob-icon@example.com")
    alice_url = data_url(png_bytes(colour=b"\x00\xff\x00\xff"))
    client_with_db.put("/users/me/icon", json={"data_url": alice_url}, headers=alice)

    assert client_with_db.get("/users/me/icon", headers=bob).status_code == 404
    assert client_with_db.get("/users/me", headers=bob).json()["has_custom_icon"] is False

    bob_url = data_url(png_bytes(colour=b"\x00\x00\x00\xff"))
    client_with_db.put("/users/me/icon", json={"data_url": bob_url}, headers=bob)
    assert client_with_db.get("/users/me/icon", headers=alice).json()["data_url"] == alice_url

    # Bob's reset leaves Alice's icon alone.
    client_with_db.delete("/users/me/icon", headers=bob)
    assert client_with_db.get("/users/me/icon", headers=alice).json()["data_url"] == alice_url


@pytest.mark.parametrize(
    ("method", "body"),
    [("put", {"data_url": data_url(png_bytes())}), ("get", None), ("delete", None)],
)
def test_icon_routes_need_a_token(client_with_db, method, body):
    kwargs = {"json": body} if body else {}
    res = getattr(client_with_db, method)("/users/me/icon", **kwargs)
    assert res.status_code == 401


def test_icon_routes_refuse_a_deleted_user(client_with_db, auth_headers):
    """A valid token for an account that no longer exists gets 401, not someone else's icon."""
    headers = auth_headers("nobody@example.com")
    assert client_with_db.get("/users/me/icon", headers=headers).status_code == 401
    res = client_with_db.put(
        "/users/me/icon", json={"data_url": data_url(png_bytes())}, headers=headers
    )
    assert res.status_code == 401


@pytest.mark.parametrize(
    ("url", "detail"),
    [
        ("data:image/jpeg;base64,/9j/4AAQSkZJRg==", "The icon must be a PNG image"),
        (
            "data:image/svg+xml;base64,"
            + base64.b64encode(b"<svg><script>alert(1)</script></svg>").decode(),
            "The icon must be a PNG image",
        ),
        ("https://example.com/icon.png", "The icon must be a PNG image"),
        ("data:image/png;base64,not base64!", "The icon is not valid base64"),
        (data_url(b"GIF89a" + b"\x00" * 40), "The icon must be a PNG image"),
        (data_url(png_bytes()[:20]), "The icon must be a PNG image"),
        (
            data_url(png_bytes(128, 64)),
            "The icon must be square, between 16 and 512 pixels a side",
        ),
        (data_url(png_bytes(8, 8)), "The icon must be square, between 16 and 512 pixels a side"),
        (
            data_url(png_bytes(1024, 1024)),
            "The icon must be square, between 16 and 512 pixels a side",
        ),
    ],
)
def test_upload_rejects_what_is_not_a_square_png(
    client_with_db, db_session, make_user, url, detail
):
    headers = make_user("bad-icon@example.com")
    res = client_with_db.put("/users/me/icon", json={"data_url": url}, headers=headers)
    assert res.status_code == 422
    assert res.json() == {"detail": detail}
    assert icon_rows(db_session) == 0


def test_upload_over_the_size_limit_is_413_and_keeps_the_old_icon(client_with_db, make_user):
    headers = make_user("big-icon@example.com")
    old = data_url(png_bytes())
    client_with_db.put("/users/me/icon", json={"data_url": old}, headers=headers)

    too_big = png_bytes() + b"\x00" * user_icons.MAX_ICON_BYTES
    res = client_with_db.put(
        "/users/me/icon", json={"data_url": data_url(too_big)}, headers=headers
    )
    assert res.status_code == 413
    assert res.json() == {"detail": "The icon must be at most 100 KB"}
    assert client_with_db.get("/users/me/icon", headers=headers).json()["data_url"] == old


def test_size_limit_is_exact():
    """Trailing bytes after the PNG's header aren't checked, so padding sets the exact size."""
    header = png_bytes()
    at_limit = header + b"\x00" * (user_icons.MAX_ICON_BYTES - len(header))
    assert user_icons.decode_png_data_url(data_url(at_limit)) == at_limit
    with pytest.raises(user_icons.IconTooLarge):
        user_icons.decode_png_data_url(data_url(at_limit + b"\x00"))


def test_a_huge_body_is_refused_before_decoding(client_with_db, make_user):
    headers = make_user("huge-icon@example.com")
    url = "data:image/png;base64," + "A" * 1_000_000
    res = client_with_db.put("/users/me/icon", json={"data_url": url}, headers=headers)
    assert res.status_code == 422


def test_reset_removes_the_icon_and_is_safe_to_repeat(client_with_db, db_session, make_user):
    headers = make_user("reset@example.com")
    client_with_db.put("/users/me/icon", json={"data_url": data_url(png_bytes())}, headers=headers)

    res = client_with_db.delete("/users/me/icon", headers=headers)
    assert res.status_code == 200
    assert res.json()["has_custom_icon"] is False
    assert client_with_db.get("/users/me/icon", headers=headers).status_code == 404
    assert icon_rows(db_session) == 0

    assert client_with_db.delete("/users/me/icon", headers=headers).status_code == 200


def test_deleting_the_account_deletes_the_icon(client_with_db, db_session, make_user):
    headers = make_user("gone@example.com")
    client_with_db.put("/users/me/icon", json={"data_url": data_url(png_bytes())}, headers=headers)
    assert icon_rows(db_session) == 1

    assert client_with_db.delete("/users/me", headers=headers).status_code == 200
    assert icon_rows(db_session) == 0
    assert db_session.scalar(select(User).where(User.email == "gone@example.com")) is None


def test_settings_response_includes_has_custom_icon(client_with_db, make_user):
    headers = make_user("settings-icon@example.com")
    client_with_db.put("/users/me/icon", json={"data_url": data_url(png_bytes())}, headers=headers)

    res = client_with_db.put("/users/settings", json={"hide_scores": True}, headers=headers)
    assert res.json()["has_custom_icon"] is True


def test_profile_does_not_load_the_image(db_session):
    """`has_custom_icon` reads the icon row without its PNG (deferred), so `/users/me` stays small."""
    user = User(email="deferred@example.com", hashed_password="x")
    db_session.add(user)
    db_session.commit()
    user_icons.save_icon(db_session, user.id, png_bytes(), T1)
    db_session.expire_all()

    user = db_session.get(User, user.id)
    assert user.has_custom_icon is True
    assert "png" not in user.icon.__dict__
