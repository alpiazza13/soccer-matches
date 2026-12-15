"""GET /matches?date_from=&date_to=, and GET /matches/count (#80)."""

from datetime import datetime, timedelta

import pytest

from app.models import Competition, Match, Team, User

# 1 to 5 kick off at 15:00 UTC on 1 to 5 March 2026; 1, 3 and 5 are league, 2 and 4 cup.
FIRST = datetime(2026, 3, 1, 15, 0)
SCORE = {"duration": "REGULAR", "fullTime": {"home": 1, "away": 0}}


@pytest.fixture
def matches(db_session) -> dict[str, object]:
    ars = Team(external_id=57, name="Arsenal FC", short_name="Arsenal", tla="ARS")
    che = Team(external_id=61, name="Chelsea FC", short_name="Chelsea", tla="CHE")
    liv = Team(external_id=64, name="Liverpool FC", short_name="Liverpool", tla="LIV")
    league = Competition(external_id=2021, name="Premier League", code="PL")
    cup = Competition(external_id=2055, name="FA Cup", code="FAC")
    db_session.add_all([ars, che, liv, league, cup])
    db_session.flush()
    for n in range(1, 6):
        db_session.add(
            Match(
                external_id=n,
                status="FINISHED",
                utc_date=FIRST + timedelta(days=n - 1),
                # 4 is Chelsea v Liverpool, the others Arsenal v Chelsea.
                home_team_id=che.id if n == 4 else ars.id,
                away_team_id=liv.id if n == 4 else che.id,
                competition_id=(league if n % 2 else cup).id,
                score=SCORE,
            )
        )
    db_session.flush()
    return {"ars": ars, "che": che, "liv": liv, "league": league, "cup": cup}


def get_ids(client, headers, **params) -> list[int]:
    res = client.get("/matches", params=params, headers=headers)
    assert res.status_code == 200, res.text
    return [m["external_id"] for m in res.json()]


def get_count(client, headers, **params) -> int:
    res = client.get("/matches/count", params=params, headers=headers)
    assert res.status_code == 200, res.text
    assert set(res.json()) == {"count"}
    return res.json()["count"]


def all_pages(client, headers, **params) -> list[int]:
    """Every page, as Load More asks for them, with pages of 2."""
    prefix = "after" if params.get("sort") == "date_asc" else "before"
    seen: list[int] = []
    cursor: dict = {}
    while page := client.get(
        "/matches", params={"limit": 2, **params, **cursor}, headers=headers
    ).json():
        seen += [m["external_id"] for m in page]
        cursor = {
            f"{prefix}_utc_date": page[-1]["utc_date"],
            f"{prefix}_match_id": page[-1]["external_id"],
        }
    return seen


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        # date_from is included (a match at exactly that time), date_to isn't.
        ({"date_from": "2026-03-02T15:00:00", "date_to": "2026-03-04T15:00:00"}, [3, 2]),
        ({"date_from": "2026-03-02T15:00:01", "date_to": "2026-03-04T15:00:01"}, [4, 3]),
        # One whole day, as the frontend sends it in UTC: from its midnight to the next.
        ({"date_from": "2026-03-03T00:00:00", "date_to": "2026-03-04T00:00:00"}, [3]),
        ({"date_from": "2026-03-04T00:00:00"}, [5, 4]),
        ({"date_to": "2026-03-02T00:00:00"}, [1]),
        ({"date_from": "2027-01-01T00:00:00"}, []),
    ],
)
def test_date_from_is_included_and_date_to_is_not(
    client_with_db, session_test_user, matches, params, expected
):
    headers = session_test_user["headers"]
    assert get_ids(client_with_db, headers, **params) == expected
    assert get_count(client_with_db, headers, **params) == len(expected)


def test_a_date_with_a_time_zone_is_compared_in_utc(client_with_db, session_test_user, matches):
    """16:00 in Paris (UTC+1 in March) is 15:00 UTC: match 2's kick-off, so it's included.
    The frontend sends local midnight this way, e.g. New York's 3 March is 05:00Z to 05:00Z."""
    headers = session_test_user["headers"]
    params = {"date_from": "2026-03-02T16:00:00+01:00", "date_to": "2026-03-03T16:00:00+01:00"}
    assert get_ids(client_with_db, headers, **params) == [2]
    assert get_ids(
        client_with_db,
        headers,
        date_from="2026-03-03T05:00:00.000Z",
        date_to="2026-03-04T05:00:00.000Z",
    ) == [3]


@pytest.mark.parametrize("route", ["/matches", "/matches/count"])
@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-03-04T00:00:00", "date_to": "2026-03-03T00:00:00"},
        {"date_from": "2026-03-03T00:00:00", "date_to": "2026-03-03T00:00:00"},
        # The same instant written in two zones is an empty range too.
        {"date_from": "2026-03-03T01:00:00+01:00", "date_to": "2026-03-03T00:00:00Z"},
    ],
)
def test_a_range_that_is_backwards_or_empty_is_422(
    client_with_db, session_test_user, route, params
):
    res = client_with_db.get(route, params=params, headers=session_test_user["headers"])
    assert res.status_code == 422
    assert res.json() == {"detail": "Invalid date range: date_from must be before date_to"}


@pytest.mark.parametrize("route", ["/matches", "/matches/count"])
def test_a_malformed_date_is_422(client_with_db, session_test_user, route):
    res = client_with_db.get(
        route, params={"date_from": "yesterday"}, headers=session_test_user["headers"]
    )
    assert res.status_code == 422
    assert res.json()["detail"].startswith("Invalid date_from: ")


def test_dates_combine_with_competition_search_and_hide_done(
    client_with_db, session_test_user, matches
):
    headers = session_test_user["headers"]
    march_2_to_4 = {"date_from": "2026-03-02T00:00:00", "date_to": "2026-03-05T00:00:00"}
    assert get_ids(client_with_db, headers, competition_id=2055, **march_2_to_4) == [4, 2]
    assert get_ids(client_with_db, headers, search="arsenal", **march_2_to_4) == [3, 2]
    client_with_db.post("/matches/3/status", params={"is_done": True}, headers=headers)
    assert get_ids(client_with_db, headers, hide_done=True, **march_2_to_4) == [4, 2]
    assert get_count(client_with_db, headers, hide_done=True, **march_2_to_4) == 2
    assert get_count(client_with_db, headers, **march_2_to_4) == 3


@pytest.mark.parametrize(("sort", "expected"), [("date_desc", [4, 3, 2]), ("date_asc", [2, 3, 4])])
def test_load_more_stays_inside_the_range_in_both_orders(
    client_with_db, session_test_user, matches, sort, expected
):
    pages = all_pages(
        client_with_db,
        session_test_user["headers"],
        sort=sort,
        date_from="2026-03-02T00:00:00",
        date_to="2026-03-05T00:00:00",
    )
    assert pages == expected


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"competition_id": 2021},
        {"competition_id": 999},
        {"search": "arsenal"},
        {"search": "  "},
        {"search": "zzz"},
        {"hide_done": True},
        {"hide_done": True, "competition_id": 2021, "date_to": "2026-03-04T00:00:00"},
    ],
)
def test_the_count_is_what_every_page_of_the_list_adds_up_to(
    client_with_db, session_test_user, matches, params
):
    headers = session_test_user["headers"]
    client_with_db.post("/matches/1/status", params={"is_done": True}, headers=headers)
    assert get_count(client_with_db, headers, **params) == len(
        all_pages(client_with_db, headers, **params)
    )


def test_the_count_uses_only_the_current_users_done_state(
    client_with_db, db_session, session_test_user, auth_headers, matches
):
    db_session.add(User(email="other@example.com", hashed_password="x"))
    db_session.flush()
    other = auth_headers("other@example.com")
    for match_id in (1, 2, 3):
        client_with_db.post(f"/matches/{match_id}/status", params={"is_done": True}, headers=other)

    assert get_count(client_with_db, other, hide_done=True) == 2
    assert get_count(client_with_db, session_test_user["headers"], hide_done=True) == 5


def test_the_count_needs_the_jwt(client_with_db, matches):
    assert client_with_db.get("/matches/count").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client_with_db.get("/matches/count", headers=bad).status_code == 401


def test_the_count_refuses_what_the_list_refuses(client_with_db, session_test_user):
    headers = session_test_user["headers"]
    nul = client_with_db.get("/matches/count", params={"search": "a\x00b"}, headers=headers)
    assert nul.status_code == 422
    assert nul.json() == {"detail": "Invalid search: must not contain NUL"}
    long = client_with_db.get("/matches/count", params={"search": "a" * 51}, headers=headers)
    assert long.status_code == 422


def test_the_count_of_an_empty_table_is_zero(client_with_db, session_test_user):
    assert get_count(client_with_db, session_test_user["headers"]) == 0


@pytest.mark.parametrize(
    ("params", "name"),
    [
        ({"date_from": "0001-01-01T00:00:00+05:00"}, "date_from"),
        ({"date_to": "9999-12-31T23:00:00-05:00"}, "date_to"),
        (
            {"before_utc_date": "0001-01-01T00:00:00+05:00", "before_match_id": 1},
            "before_utc_date",
        ),
    ],
)
def test_a_date_whose_utc_time_is_out_of_range_is_422_not_500(
    client_with_db, session_test_user, params, name
):
    res = client_with_db.get("/matches", params=params, headers=session_test_user["headers"])
    assert res.status_code == 422
    assert res.json() == {"detail": f"Invalid {name}: date out of range"}


def test_utc_date_is_sent_as_utc_and_a_page_continues_from_it(
    client_with_db, session_test_user, matches
):
    """The column holds naive UTC; the API says so with `Z` (#80), so a browser shows the real
    local time (without it, `new Date()` read 15:00 UTC as 15:00 local). The frontend sends it
    back as the cursor, which reads the `Z` as UTC."""
    headers = session_test_user["headers"]
    page = client_with_db.get("/matches", params={"limit": 2}, headers=headers).json()
    assert [m["utc_date"] for m in page] == ["2026-03-05T15:00:00Z", "2026-03-04T15:00:00Z"]
    cursor = {"before_utc_date": page[-1]["utc_date"], "before_match_id": page[-1]["external_id"]}
    assert get_ids(client_with_db, headers, **cursor) == [3, 2, 1]


@pytest.mark.parametrize(
    ("route", "query_function", "message"),
    [
        ("/matches", "matches_page_query", "Reading matches from the database failed"),
        ("/matches/count", "matches_count_query", "Counting matches in the database failed"),
    ],
)
def test_a_database_error_is_a_logged_500_without_its_text(
    client_with_db, session_test_user, monkeypatch, caplog, route, query_function, message
):
    def broken(*args, **kwargs):
        raise RuntimeError("connection to server at 10.0.0.1 failed")

    monkeypatch.setattr(f"app.api.routes.matches.{query_function}", broken)
    res = client_with_db.get(route, headers=session_test_user["headers"])

    assert res.status_code == 500
    assert res.json() == {"detail": "Internal server error"}
    assert message in caplog.text
    assert "connection to server" in caplog.text  # the traceback is logged
