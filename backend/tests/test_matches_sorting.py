"""GET /matches sorted oldest first and filtered by competition, and GET /competitions (#54)."""

from datetime import datetime, timedelta

import pytest

from app.models import Competition, Match, Team

KICK_OFF = datetime(2026, 3, 7, 15, 0)
SCORE = {"duration": "REGULAR", "fullTime": {"home": 1, "away": 0}}


@pytest.fixture
def league(db_session) -> dict[str, object]:
    """Two teams and two competitions: Example League (7101) and Other Cup (7102)."""
    home = Team(external_id=81, name="Home FC", short_name="Home", tla="HME")
    away = Team(external_id=82, name="Away FC", short_name="Away", tla="AWY")
    example = Competition(external_id=7101, name="Example League", code="EXL")
    cup = Competition(external_id=7102, name="Other Cup", code="OTC")
    db_session.add_all([home, away, example, cup])
    db_session.flush()
    return {"home": home, "away": away, 7101: example, 7102: cup}


def add_matches(db_session, league, dates: dict[int, datetime], competition: int = 7101) -> None:
    """One match per external_id, kicking off at the given UTC time, in that competition."""
    db_session.add_all(
        Match(
            external_id=external_id,
            status="FINISHED",
            utc_date=utc_date,
            home_team_id=league["home"].id,
            away_team_id=league["away"].id,
            competition_id=league[competition].id,
            score=SCORE,
        )
        for external_id, utc_date in dates.items()
    )
    db_session.flush()


def get_ids(client, headers, **params) -> list[int]:
    res = client.get("/matches", params=params, headers=headers)
    assert res.status_code == 200, res.text
    return [m["external_id"] for m in res.json()]


def all_pages(client, headers, **params) -> list[int]:
    """Every page, as the frontend's Load More asks for them, with pages of 2."""
    ascending = params.get("sort") == "date_asc"
    seen: list[int] = []
    cursor: dict = {}
    while page := client.get(
        "/matches", params={"limit": 2, **params, **cursor}, headers=headers
    ).json():
        seen += [m["external_id"] for m in page]
        prefix = "after" if ascending else "before"
        cursor = {
            f"{prefix}_utc_date": page[-1]["utc_date"],
            f"{prefix}_match_id": page[-1]["external_id"],
        }
    return seen


def test_oldest_first_pages_forward_with_ties_by_external_id(
    client_with_db, db_session, league, session_test_user
):
    """Three 15:00 kick-offs between an earlier and a later one: each match once, in order."""
    headers = session_test_user["headers"]
    add_matches(db_session, league, {200 + i: KICK_OFF for i in range(3)})
    add_matches(db_session, league, {300: KICK_OFF - timedelta(days=1)})
    add_matches(db_session, league, {100: KICK_OFF + timedelta(days=1)})

    assert all_pages(client_with_db, headers, sort="date_asc") == [300, 200, 201, 202, 100]
    # Newest first is unchanged, and is still the default.
    assert all_pages(client_with_db, headers) == [100, 202, 201, 200, 300]
    assert all_pages(client_with_db, headers, sort="date_desc") == [100, 202, 201, 200, 300]


def test_oldest_first_with_hide_done_skips_nothing_after_a_tick(
    client_with_db, db_session, league, session_test_user
):
    """#48's reproduction, oldest first: ticking a match between pages shifts nothing."""
    headers = session_test_user["headers"]
    add_matches(db_session, league, {400 + i: KICK_OFF + timedelta(days=i) for i in range(4)})

    page_1 = client_with_db.get(
        "/matches", params={"limit": 2, "hide_done": True, "sort": "date_asc"}, headers=headers
    ).json()
    assert [m["external_id"] for m in page_1] == [400, 401]

    client_with_db.post("/matches/400/status", params={"is_done": True}, headers=headers)

    cursor = {"after_utc_date": page_1[-1]["utc_date"], "after_match_id": 401}
    page_2 = get_ids(client_with_db, headers, limit=2, hide_done=True, sort="date_asc", **cursor)
    assert page_2 == [402, 403]


@pytest.mark.parametrize(
    "after_utc_date",
    ["2026-03-07T15:00:00", "2026-03-07T15:00:00Z", "2026-03-07T16:00:00+01:00"],
)
def test_an_after_cursor_with_a_time_zone_means_the_same_utc_time(
    client_with_db, db_session, league, session_test_user, after_utc_date
):
    add_matches(
        db_session,
        league,
        {
            498: KICK_OFF - timedelta(minutes=1),
            499: KICK_OFF,
            500: KICK_OFF,
            501: KICK_OFF + timedelta(minutes=1),
        },
    )
    ids = get_ids(
        client_with_db,
        session_test_user["headers"],
        sort="date_asc",
        after_utc_date=after_utc_date,
        after_match_id=499,
    )
    assert ids == [500, 501]


def test_competition_filter_returns_only_that_competition_in_either_order(
    client_with_db, db_session, league, session_test_user
):
    headers = session_test_user["headers"]
    add_matches(db_session, league, {600 + i: KICK_OFF + timedelta(days=i) for i in range(3)})
    add_matches(
        db_session, league, {700 + i: KICK_OFF + timedelta(hours=i) for i in range(3)}, 7102
    )

    assert all_pages(client_with_db, headers, competition_id=7102) == [702, 701, 700]
    assert all_pages(client_with_db, headers, competition_id=7101, sort="date_asc") == [
        600,
        601,
        602,
    ]
    body = client_with_db.get("/matches", params={"competition_id": 7102}, headers=headers).json()
    assert {m["competition"]["external_id"] for m in body} == {7102}


def test_competition_filter_accepts_multiple_ids_for_list_and_count(
    client_with_db, db_session, league, session_test_user
):
    add_matches(db_session, league, {720: KICK_OFF, 721: KICK_OFF + timedelta(days=1)})
    add_matches(db_session, league, {722: KICK_OFF + timedelta(days=2)}, 7102)
    params = [("competition_id", 7101), ("competition_id", 7102)]

    assert get_ids(client_with_db, session_test_user["headers"], competition_id=[7101, 7102]) == [
        722,
        721,
        720,
    ]
    count = client_with_db.get(
        "/matches/count", params=params, headers=session_test_user["headers"]
    )
    assert count.status_code == 200
    assert count.json() == {"count": 3}


def test_unknown_competition_gives_no_matches(
    client_with_db, db_session, league, session_test_user
):
    add_matches(db_session, league, {800: KICK_OFF})
    assert get_ids(client_with_db, session_test_user["headers"], competition_id=999999) == []


def test_competition_filter_with_hide_done_hides_only_my_done_matches(
    client_with_db, db_session, league, session_test_user, user_payload, auth_headers
):
    """Filter and hide_done together; another user's tick changes nothing for me."""
    me = session_test_user["headers"]
    add_matches(db_session, league, {900 + i: KICK_OFF + timedelta(days=i) for i in range(3)})
    add_matches(db_session, league, {950: KICK_OFF}, 7102)

    payload = user_payload()
    assert client_with_db.post("/users", json=payload).status_code == 200
    other = auth_headers(payload["email"])
    client_with_db.post("/matches/901/status", params={"is_done": True}, headers=other)
    client_with_db.post("/matches/902/status", params={"is_done": True}, headers=me)

    assert get_ids(client_with_db, me, competition_id=7101, hide_done=True) == [901, 900]
    assert get_ids(client_with_db, other, competition_id=7101, hide_done=True) == [902, 900]


@pytest.mark.parametrize(
    ("params", "detail"),
    [
        (
            {"after_utc_date": "2026-03-07T15:00:00", "sort": "date_asc"},
            "Invalid cursor: send after_utc_date and after_match_id together",
        ),
        (
            {"after_match_id": 5, "sort": "date_asc"},
            "Invalid cursor: send after_utc_date and after_match_id together",
        ),
        (
            {"after_utc_date": "2026-03-07T15:00:00", "after_match_id": 5},
            "Invalid cursor: use before_* with sort=date_desc, after_* with sort=date_asc",
        ),
        (
            {"before_utc_date": "2026-03-07T15:00:00", "before_match_id": 5, "sort": "date_asc"},
            "Invalid cursor: use before_* with sort=date_desc, after_* with sort=date_asc",
        ),
    ],
)
def test_a_cursor_that_does_not_fit_the_sort_is_rejected(
    client_with_db, session_test_user, params, detail
):
    res = client_with_db.get("/matches", params=params, headers=session_test_user["headers"])
    assert res.status_code == 422
    assert res.json() == {"detail": detail}


def test_an_unknown_sort_is_rejected(client_with_db, session_test_user):
    res = client_with_db.get(
        "/matches", params={"sort": "team"}, headers=session_test_user["headers"]
    )
    assert res.status_code == 422
    assert res.json()["detail"].startswith("Invalid sort:")


def test_competitions_need_a_token(client_with_db):
    res = client_with_db.get("/competitions")
    assert res.status_code == 401


def test_competitions_are_listed_by_name(client_with_db, db_session, league, session_test_user):
    """Every stored competition, matches or not, as the match list names them."""
    db_session.add(Competition(external_id=7103, name="A First Cup", code="AFC"))
    db_session.flush()
    res = client_with_db.get("/competitions", headers=session_test_user["headers"])
    assert res.status_code == 200
    ours = [c for c in res.json() if c["external_id"] in (7101, 7102, 7103)]
    assert ours == [
        {"external_id": 7103, "name": "A First Cup", "code": "AFC"},
        {"external_id": 7101, "name": "Example League", "code": "EXL"},
        {"external_id": 7102, "name": "Other Cup", "code": "OTC"},
    ]
