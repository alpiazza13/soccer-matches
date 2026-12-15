"""GET /matches?search=: the match list searched by team name (#74)."""

from datetime import datetime, timedelta

import pytest

from app.models import Competition, Match, Team
from app.services.matches import matches_page_query

KICK_OFF = datetime(2026, 3, 7, 15, 0)
SCORE = {"duration": "REGULAR", "fullTime": {"home": 1, "away": 0}}


@pytest.fixture
def world(db_session) -> dict[str, object]:
    """Teams with names chosen to test the search, and two competitions."""
    teams = {
        "ars": Team(external_id=57, name="Arsenal FC", short_name="Arsenal", tla="ARS"),
        "che": Team(external_id=61, name="Chelsea FC", short_name="Chelsea", tla="CHE"),
        "liv": Team(external_id=64, name="Liverpool FC", short_name="Liverpool", tla="LIV"),
        # short_name and tla are the only places these texts appear.
        "wol": Team(
            external_id=76, name="Wolverhampton Wanderers FC", short_name="Wolves", tla="WOL"
        ),
        "bha": Team(
            external_id=397, name="Brighton & Hove Albion FC", short_name="Brighton", tla="BHA"
        ),
        # % and _ in names, to check they are matched literally.
        "pct": Team(external_id=901, name="100% Club", short_name=None, tla=None),
        "und": Team(external_id=902, name="Under_Score FC", short_name=None, tla=None),
    }
    league = Competition(external_id=2021, name="Premier League", code="PL")
    cup = Competition(external_id=2055, name="FA Cup", code="FAC")
    db_session.add_all([*teams.values(), league, cup])
    db_session.flush()
    return {**teams, "league": league, "cup": cup}


def add_match(db_session, world, external_id, home, away, *, days=0, competition="league"):
    db_session.add(
        Match(
            external_id=external_id,
            status="FINISHED",
            utc_date=KICK_OFF + timedelta(days=days),
            home_team_id=world[home].id,
            away_team_id=world[away].id,
            competition_id=world[competition].id,
            score=SCORE,
        )
    )
    db_session.flush()


@pytest.fixture
def matches(db_session, world):
    """1: ARS-CHE, 2: LIV-ARS (cup), 3: CHE-LIV, 4: WOL-BHA, 5: 100%-Under_Score."""
    add_match(db_session, world, 1, "ars", "che", days=0)
    add_match(db_session, world, 2, "liv", "ars", days=1, competition="cup")
    add_match(db_session, world, 3, "che", "liv", days=2)
    add_match(db_session, world, 4, "wol", "bha", days=3)
    add_match(db_session, world, 5, "pct", "und", days=4)


def get_ids(client, headers, **params) -> list[int]:
    res = client.get("/matches", params=params, headers=headers)
    assert res.status_code == 200, res.text
    return [m["external_id"] for m in res.json()]


def all_pages(client, headers, **params) -> list[int]:
    """Every page, as the frontend's Load More asks for them, with pages of 2."""
    ascending = params.get("sort") == "date_asc"
    prefix = "after" if ascending else "before"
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
    ("search", "expected"),
    [
        ("Arsenal", [2, 1]),  # home in 1, away in 2
        ("liverpool fc", [3, 2]),  # name, other case
        ("Wolves", [4]),  # short_name only
        ("bha", [4]),  # tla only, lower case
        ("hOvE", [4]),  # the middle of a name
        ("FC", [5, 4, 3, 2, 1]),  # every match has a team named "... FC" (5: Under_Score FC)
    ],
)
def test_search_finds_home_and_away_team_by_name_short_name_or_tla(
    client_with_db, session_test_user, matches, search, expected
):
    assert get_ids(client_with_db, session_test_user["headers"], search=search) == expected


def test_a_search_matching_no_team_gives_an_empty_list(client_with_db, session_test_user, matches):
    assert get_ids(client_with_db, session_test_user["headers"], search="zzz") == []


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("%", [5]),  # only "100% Club", not every team
        ("0% C", [5]),
        ("_", [5]),  # only "Under_Score FC", not every team
        ("e_s", []),  # as a wildcard it would match "Chelsea" ("els")
        ("r_s", [5]),  # "Under_Score", literally
    ],
)
def test_percent_and_underscore_are_matched_literally(
    client_with_db, session_test_user, matches, search, expected
):
    assert get_ids(client_with_db, session_test_user["headers"], search=search) == expected


@pytest.mark.parametrize("search", ["", "   "])
def test_an_empty_or_blank_search_is_no_search(client_with_db, session_test_user, matches, search):
    assert get_ids(client_with_db, session_test_user["headers"], search=search) == [5, 4, 3, 2, 1]


def test_search_is_trimmed(client_with_db, session_test_user, matches):
    assert get_ids(client_with_db, session_test_user["headers"], search="  wolves ") == [4]


def test_a_search_longer_than_50_characters_is_422(client_with_db, session_test_user):
    res = client_with_db.get(
        "/matches", params={"search": "a" * 51}, headers=session_test_user["headers"]
    )
    assert res.status_code == 422
    assert res.json() == {"detail": "Invalid search: String should have at most 50 characters"}
    ok = client_with_db.get(
        "/matches", params={"search": "a" * 50}, headers=session_test_user["headers"]
    )
    assert ok.status_code == 200


def test_a_search_with_a_nul_character_is_422(client_with_db, session_test_user):
    """psycopg2 refuses NUL in a string: without the check this was a 500 on Postgres only."""
    res = client_with_db.get(
        "/matches", params={"search": "a\x00b"}, headers=session_test_user["headers"]
    )
    assert res.status_code == 422
    assert res.json() == {"detail": "Invalid search: must not contain NUL"}


def test_search_combines_with_competition(client_with_db, session_test_user, matches):
    headers = session_test_user["headers"]
    assert get_ids(client_with_db, headers, search="arsenal", competition_id=2021) == [1]
    assert get_ids(client_with_db, headers, search="arsenal", competition_id=2055) == [2]
    assert get_ids(client_with_db, headers, search="wolves", competition_id=2055) == []


def test_search_combines_with_hide_done(client_with_db, session_test_user, matches):
    headers = session_test_user["headers"]
    client_with_db.post("/matches/1/status", params={"is_done": True}, headers=headers)
    assert get_ids(client_with_db, headers, search="arsenal", hide_done=True) == [2]
    assert get_ids(client_with_db, headers, search="arsenal") == [2, 1]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [("date_desc", [5, 4, 3, 2, 1]), ("date_asc", [1, 2, 3, 4, 5])],
)
def test_load_more_pages_continue_the_same_search_in_both_orders(
    client_with_db, db_session, world, session_test_user, matches, sort, expected
):
    """More Chelsea matches than one page holds, with ties at one kick-off time."""
    for external_id in (10, 11, 12):
        add_match(db_session, world, external_id, "che", "wol", days=10)
    headers = session_test_user["headers"]

    chelsea = all_pages(client_with_db, headers, search="chelsea", sort=sort)
    if sort == "date_desc":
        assert chelsea == [12, 11, 10, 3, 1]
    else:
        assert chelsea == [1, 3, 10, 11, 12]
    # Without a search, the same paging returns everything, as before.
    everything = all_pages(client_with_db, headers, sort=sort)
    assert sorted(everything) == sorted([*expected, 10, 11, 12])


def test_the_query_handles_a_match_with_a_team_missing(db_session, world, matches):
    """home_team_id is nullable: such a match is found through its other team, or not at all.

    Checked on the query, because GET /matches can't serialize a match without both teams
    (MatchSchema requires them), with or without a search.
    """
    db_session.add(
        Match(
            external_id=20,
            status="SCHEDULED",
            utc_date=KICK_OFF + timedelta(days=20),
            home_team_id=None,
            away_team_id=world["liv"].id,
            competition_id=world["league"].id,
        )
    )
    db_session.flush()

    def ids(search: str) -> list[int]:
        rows = db_session.execute(
            matches_page_query(user_id=1, hide_done=False, limit=20, search=search)
        )
        return [match.external_id for match, _ in rows]

    assert ids("LIV") == [20, 3, 2]
    assert ids("arsenal") == [2, 1]
