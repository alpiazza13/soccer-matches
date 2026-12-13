"""Fill a local Postgres with made-up competitions, teams and matches, so the app works
without the football API.

The Docker Compose stack runs it on every `docker compose up` (the `seed` service), after
the migrations. It writes through the sync's own upserts (keyed by `external_id`), so a
second run updates the same rows instead of adding more. It only runs on a Postgres on
`localhost`, `127.0.0.1` or `db` (the Compose service). How-to:
docs/backend/local_testing.md, "Run the whole app with Docker Compose".

    PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5434/matches \
        ../venv/bin/python -m app.scripts.seed_dev
"""

import random
from datetime import timedelta

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.config import get_settings
from app.schemas import CompetitionSchema, MatchSchema, ScoreSchema, TeamSchema
from app.scripts.sync_db import upsert_competition, upsert_match, upsert_team
from app.utils.local_postgres import check_local_postgres_url
from app.utils.time_provider import DatetimeProvider, UtcDatetimeProvider

LOCAL_HOSTS = {"localhost", "127.0.0.1", "db"}  # `db`: the Compose service

# External ids far above football-data.org's, so a real sync into the same database
# never meets them. Teams and competitions also get them as `id`, as the sync does (#31).
COMPETITIONS = [
    CompetitionSchema(id=990001, name="Demo League", code="DL"),
    CompetitionSchema(id=990002, name="Demo Cup", code="DC"),
]
TEAM_NAMES = [
    ("Riverside FC", "Riverside", "RIV"),
    ("Northgate United", "Northgate", "NGU"),
    ("Harbor City", "Harbor", "HAR"),
    ("Old Mill Athletic", "Old Mill", "OMA"),
    ("Lakeshore Rovers", "Lakeshore", "LAK"),
    ("Eastfield Town", "Eastfield", "EAS"),
    ("Granite Park", "Granite", "GRA"),
    ("Westbrook Albion", "Westbrook", "WES"),
    ("Kingsbridge FC", "Kingsbridge", "KIN"),
    ("Southport Wanderers", "Southport", "SOU"),
    ("Hillcrest Rangers", "Hillcrest", "HIL"),
    ("Meadowvale City", "Meadowvale", "MEA"),
]
TEAMS = [
    TeamSchema(id=990101 + i, name=name, short_name=short, tla=tla)
    for i, (name, short, tla) in enumerate(TEAM_NAMES)
]
FIRST_MATCH_ID = 99000001
FINISHED_MATCHES = 26  # one a day, ending yesterday
SCHEDULED_MATCHES = 4  # one a day, starting tomorrow
KICKOFF_HOURS = [12, 15, 17, 20]


def check_seed_url(url: str) -> URL:
    """Refuse anything but a Postgres on a local host. Never echoes the URL."""
    return check_local_postgres_url(
        url,
        setting="DATABASE_URL",
        allowed_hosts=LOCAL_HOSTS,
        why="seed_dev writes made-up matches",
    )


def _score(rnd: random.Random, finished: bool) -> ScoreSchema:
    """A score in the football API's shape; no goals yet for a match not played."""
    if not finished:
        return ScoreSchema(
            winner=None,
            duration="REGULAR",
            fullTime={"home": None, "away": None},
            halfTime={"home": None, "away": None},
        )
    home, away = rnd.randint(0, 4), rnd.randint(0, 3)
    winner = "HOME_TEAM" if home > away else "AWAY_TEAM" if away > home else "DRAW"
    return ScoreSchema(
        winner=winner,
        duration="REGULAR",
        fullTime={"home": home, "away": away},
        halfTime={"home": min(home, rnd.randint(0, 2)), "away": min(away, rnd.randint(0, 1))},
    )


def build_matches(clock: DatetimeProvider) -> list[MatchSchema]:
    """The made-up matches, dated from today (UTC): finished ones on the days before,
    scheduled ones on the days after. The same on every run of the same day; only the
    dates move from one day to the next."""
    rnd = random.Random(17)
    today = clock.now().replace(hour=0, minute=0, second=0, microsecond=0)
    days = [-d for d in range(FINISHED_MATCHES, 0, -1)] + list(range(1, SCHEDULED_MATCHES + 1))
    matches = []
    for i, day in enumerate(days):
        home, away = rnd.sample(TEAMS, 2)
        finished = day < 0
        matches.append(
            MatchSchema(
                match_id=FIRST_MATCH_ID + i,
                status="FINISHED" if finished else "SCHEDULED",
                utc_date=today + timedelta(days=day, hours=rnd.choice(KICKOFF_HOURS)),
                home_team=home,
                away_team=away,
                competition=COMPETITIONS[0] if i % 4 else COMPETITIONS[1],
                score=_score(rnd, finished),
            )
        )
    return matches


def seed(db: Session, clock: DatetimeProvider) -> dict:
    """Upsert the made-up competitions, teams and matches. Doesn't commit. Returns the counts."""
    for competition in COMPETITIONS:
        upsert_competition(db, competition)
    for team in TEAMS:
        upsert_team(db, team)
    matches = build_matches(clock)
    for match in matches:
        upsert_match(db, match)
    return {"competitions": len(COMPETITIONS), "teams": len(TEAMS), "matches": len(matches)}


def main() -> None:
    engine = create_engine(check_seed_url(get_settings().database_url))
    try:
        with Session(engine) as db:
            counts = seed(db, UtcDatetimeProvider())
            db.commit()
        print(
            f"seeded {counts['competitions']} competitions, {counts['teams']} teams, "
            f"{counts['matches']} matches (made-up)"
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
