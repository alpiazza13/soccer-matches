"""EXPLAIN ANALYZE the `GET /matches` query on a local Postgres filled with made-up data.

For learning and for checking a change to the match list (#10). It only runs on a
local Postgres database whose name starts with `explain_`, because `seed` empties
the tables first. How-to: docs/backend/local_testing.md, "See the match list's
query plan".

    PYTHON_DOTENV_DISABLED=1 DATABASE_URL=postgresql://postgres:postgres@localhost:5433/explain_scratch \
        ../venv/bin/python -m app.scripts.explain_matches seed 200000
    ... -m app.scripts.explain_matches explain
"""

import argparse
import json
import random
from datetime import datetime, timedelta

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import URL

from app.config import get_settings
from app.services.matches import matches_page_query
from app.utils.local_postgres import check_local_postgres_url

LOCAL_HOSTS = {"localhost", "127.0.0.1"}
# A score `MatchSchema` accepts, so the app can list the seeded matches too (docs/backend/local_testing.md).
SCORE = json.dumps(
    {
        "winner": "HOME_TEAM",
        "duration": "REGULAR",
        "fullTime": {"home": 1, "away": 0},
        "halfTime": {"home": 1, "away": 0},
    }
)
NAME_PREFIX = "explain_"


def check_explain_url(url: str) -> URL:
    """Refuse anything but a local Postgres database named `explain_*`. Never echoes the URL."""
    parsed = check_local_postgres_url(
        url,
        setting="DATABASE_URL",
        allowed_hosts=LOCAL_HOSTS,
        why="explain_matches empties its tables",
    )
    if not (parsed.database or "").startswith(NAME_PREFIX):
        raise RuntimeError(
            f"explain_matches only runs on a database named {NAME_PREFIX}*: seed empties its tables."
        )
    return parsed


def seed(
    engine: Engine, n_matches: int, n_users: int = 20, done_share: float = 0.05, rng_seed: int = 10
) -> dict:
    """Empty the tables, then insert made-up competitions, teams, users, matches
    (dates spread over 2015–2026) and, per user, rows for `done_share` of the
    matches (80% done). Returns the row counts."""
    rnd = random.Random(rng_seed)
    start = datetime(2015, 1, 1)
    span = (datetime(2027, 1, 1) - start).total_seconds()
    matches = [
        {
            "ext": 500000 + i,
            "d": start + timedelta(seconds=rnd.random() * span),
            "h": rnd.randint(1, 100),
            "a": rnd.randint(1, 100),
            "c": rnd.randint(1, 5),
        }
        for i in range(n_matches)
    ]
    per_user = int(n_matches * done_share)
    user_matches = [
        {"u": u, "m": m, "done": rnd.random() < 0.8}
        for u in range(1, n_users + 1)
        for m in rnd.sample(range(1, n_matches + 1), per_user)
    ]
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE user_matches, matches, teams, competitions, users RESTART IDENTITY CASCADE"
            )
        )
        conn.execute(
            text(
                "INSERT INTO competitions (id, external_id, name, code) "
                "SELECT g, 2000 + g, 'Comp ' || g, 'C' || g FROM generate_series(1, 5) g"
            )
        )
        conn.execute(
            text(
                "INSERT INTO teams (id, external_id, name) "
                "SELECT g, 100 + g, 'Team ' || g FROM generate_series(1, 100) g"
            )
        )
        conn.execute(
            text(
                "INSERT INTO users (email, hashed_password, is_active, is_verified, hide_scores) "
                "SELECT 'user' || g || '@example.com', 'not-a-hash', true, false, false "
                "FROM generate_series(1, :n) g"
            ),
            {"n": n_users},
        )
        conn.execute(
            text(
                "INSERT INTO matches (external_id, utc_date, status, home_team_id, away_team_id, "
                "competition_id, score, created_at) VALUES (:ext, :d, 'FINISHED', :h, :a, :c, "
                "CAST(:score AS json), now())"
            ),
            [{**m, "score": SCORE} for m in matches],
        )
        if user_matches:
            conn.execute(
                text(
                    "INSERT INTO user_matches (user_id, match_id, is_done, last_updated) "
                    "VALUES (:u, :m, :done, now())"
                ),
                user_matches,
            )
    # Fresh statistics, so the planner sees the real table sizes.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("VACUUM ANALYZE"))
    return {"matches": n_matches, "users": n_users, "user_matches": len(user_matches)}


def page_query_sql(
    user_id: int, hide_done: bool, limit: int = 20, before: tuple[datetime, int] | None = None
) -> str:
    """The route's own query, as Postgres SQL with the values filled in.

    The first page, or with `before` (`(utc_date, external_id)`) the page after that match,
    as Load More asks for it."""
    stmt = matches_page_query(user_id=user_id, hide_done=hide_done, limit=limit, before=before)
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def explain(engine: Engine, user_id: int = 1) -> str:
    """EXPLAIN ANALYZE, for `hide_done` false and true, the first page and a Load More page
    whose cursor is the match halfway down the list; returns the report."""
    lines = []
    with engine.connect() as conn:
        total = conn.execute(text("SELECT count(*) FROM matches")).scalar() or 0
        lines.append(f"-- matches: {total}")
        # The cursor: the match halfway down, in the route's order.
        halfway = conn.execute(
            text(
                "SELECT utc_date, external_id FROM matches"
                " ORDER BY utc_date DESC, external_id DESC OFFSET :n LIMIT 1"
            ),
            {"n": total // 2},
        ).first()
        pages: list[tuple[str, tuple[datetime, int] | None]] = [("first page", None)]
        if halfway is not None:
            pages.append(
                (f"Load More after the match {total // 2 + 1} down", (halfway[0], halfway[1]))
            )
        for label, before in pages:
            for hide_done in (False, True):
                sql = page_query_sql(user_id, hide_done, before=before)
                conn.execute(
                    text(sql)
                ).all()  # warm the cache once, so the timing isn't a cold read
                plan = conn.execute(text("EXPLAIN (ANALYZE, COSTS OFF) " + sql)).scalars().all()
                lines += [
                    "",
                    f"-- {label}, hide_done={str(hide_done).lower()}, user {user_id}",
                    *plan,
                ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    seed_cmd = sub.add_parser("seed", help="empty the tables and insert made-up data")
    seed_cmd.add_argument("matches", type=int)
    seed_cmd.add_argument("--users", type=int, default=20)
    explain_cmd = sub.add_parser(
        "explain", help="EXPLAIN ANALYZE GET /matches: the first page and one Load More page"
    )
    explain_cmd.add_argument("--user-id", type=int, default=1)
    args = parser.parse_args(argv)

    engine = create_engine(check_explain_url(get_settings().database_url))
    try:
        if args.command == "seed":
            counts = seed(engine, args.matches, n_users=args.users)
            print(
                f"seeded {counts['matches']} matches, {counts['users']} users, {counts['user_matches']} user_matches"
            )
        else:
            print(explain(engine, user_id=args.user_id))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
