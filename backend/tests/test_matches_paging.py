"""GET /matches paging: Load More asks for the matches older than the last one shown (#48)."""

from datetime import datetime, timedelta

import pytest

from app.models import Competition, Match, Team

KICK_OFF = datetime(2026, 3, 7, 15, 0)


@pytest.fixture
def teams(db_session) -> tuple[Team, Team, Competition]:
    home = Team(external_id=71, name="Home FC", short_name="Home", tla="HME")
    away = Team(external_id=72, name="Away FC", short_name="Away", tla="AWY")
    comp = Competition(external_id=7001, name="Example League", code="EXL")
    db_session.add_all([home, away, comp])
    db_session.flush()
    return home, away, comp


def add_matches(db_session, teams, dates: dict[int, datetime]) -> None:
    """One match per external_id, kicking off at the given UTC time."""
    home, away, comp = teams
    db_session.add_all(
        Match(
            external_id=external_id,
            status="FINISHED",
            utc_date=utc_date,
            home_team_id=home.id,
            away_team_id=away.id,
            competition_id=comp.id,
            score={"duration": "REGULAR", "fullTime": {"home": 1, "away": 0}},
        )
        for external_id, utc_date in dates.items()
    )
    db_session.flush()


def get_ids(client, headers, **params) -> list[int]:
    res = client.get("/matches", params=params, headers=headers)
    assert res.status_code == 200, res.text
    return [m["external_id"] for m in res.json()]


def cursor_after(client, headers, external_id: int, **params) -> dict[str, str | int]:
    """The cursor the page sends for Load More: the last match it fetched."""
    body = client.get("/matches", params={"limit": 100, **params}, headers=headers).json()
    last = next(m for m in body if m["external_id"] == external_id)
    return {"before_utc_date": last["utc_date"], "before_match_id": last["external_id"]}


def test_ticking_a_match_with_hide_done_skips_nothing_on_load_more(
    client_with_db, db_session, teams, session_test_user
):
    """The issue's reproduction, with pages of 2: ticking 100 used to make Load More skip 102."""
    headers = session_test_user["headers"]
    add_matches(db_session, teams, {100 + i: KICK_OFF - timedelta(days=i) for i in range(4)})

    page_1 = get_ids(client_with_db, headers, limit=2, hide_done=True)
    assert page_1 == [100, 101]
    cursor = cursor_after(client_with_db, headers, 101, hide_done=True)

    client_with_db.post("/matches/100/status", params={"is_done": True}, headers=headers)

    page_2 = get_ids(client_with_db, headers, limit=2, hide_done=True, **cursor)
    assert page_2 == [102, 103]


def test_matches_at_the_same_time_page_by_external_id_with_none_skipped_or_repeated(
    client_with_db, db_session, teams, session_test_user
):
    """Five 15:00 kick-offs and pages of 2: every match once, ties broken by external_id."""
    headers = session_test_user["headers"]
    add_matches(db_session, teams, {200 + i: KICK_OFF for i in range(5)})
    add_matches(db_session, teams, {300: KICK_OFF + timedelta(hours=1)})

    seen: list[int] = []
    params: dict = {"limit": 2}
    while page := client_with_db.get("/matches", params=params, headers=headers).json():
        seen += [m["external_id"] for m in page]
        params = {
            "limit": 2,
            "before_utc_date": page[-1]["utc_date"],
            "before_match_id": page[-1]["external_id"],
        }

    assert seen == [300, 204, 203, 202, 201, 200]


def test_another_users_ticks_do_not_change_my_pages(
    client_with_db, db_session, teams, session_test_user, user_payload, auth_headers
):
    """Hide-done filters only the requester's ticks, so someone else's tick shifts nothing."""
    me = session_test_user["headers"]
    add_matches(db_session, teams, {400 + i: KICK_OFF - timedelta(days=i) for i in range(4)})
    assert get_ids(client_with_db, me, limit=2, hide_done=True) == [400, 401]

    payload = user_payload()
    assert client_with_db.post("/users", json=payload).status_code == 200
    other = auth_headers(payload["email"])
    client_with_db.post("/matches/402/status", params={"is_done": True}, headers=other)

    cursor = cursor_after(client_with_db, me, 401, hide_done=True)
    assert get_ids(client_with_db, me, limit=2, hide_done=True, **cursor) == [402, 403]
    assert get_ids(client_with_db, other, hide_done=True) == [400, 401, 403]


@pytest.mark.parametrize(
    "params",
    [{"before_utc_date": "2026-03-07T15:00:00"}, {"before_match_id": 100}],
)
def test_half_a_cursor_is_rejected(client_with_db, session_test_user, params):
    res = client_with_db.get("/matches", params=params, headers=session_test_user["headers"])
    assert res.status_code == 422
    assert res.json() == {
        "detail": "Invalid cursor: send before_utc_date and before_match_id together"
    }


@pytest.mark.parametrize(
    "before_utc_date",
    ["2026-03-07T15:00:00", "2026-03-07T15:00:00Z", "2026-03-07T16:00:00+01:00"],
)
def test_a_cursor_with_a_time_zone_means_the_same_utc_time(
    client_with_db, db_session, teams, session_test_user, before_utc_date
):
    """The column holds naive UTC; 15:00Z and 16:00+01:00 are both 15:00 UTC."""
    add_matches(
        db_session,
        teams,
        {
            501: KICK_OFF + timedelta(minutes=1),
            500: KICK_OFF,
            499: KICK_OFF,
            498: KICK_OFF - timedelta(minutes=1),
        },
    )
    ids = get_ids(
        client_with_db,
        session_test_user["headers"],
        before_utc_date=before_utc_date,
        before_match_id=500,
    )
    assert ids == [499, 498]


def test_a_cursor_past_the_oldest_match_returns_an_empty_page(
    client_with_db, db_session, teams, session_test_user
):
    add_matches(db_session, teams, {600: KICK_OFF})
    ids = get_ids(
        client_with_db,
        session_test_user["headers"],
        before_utc_date="2026-03-07T15:00:00",
        before_match_id=600,
    )
    assert ids == []
