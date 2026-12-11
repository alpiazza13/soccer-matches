"""One check for "this URL can only reach a local Postgres", for tools that empty or drop tables.

Used by the test suite (`tests/postgres_test_db.py`, TEST_DATABASE_URL) and
`app.scripts.explain_matches` (DATABASE_URL). Error messages never include the
URL: it may hold a password.
"""
import os

from sqlalchemy.engine import URL, make_url


def check_local_postgres_url(url: str, *, setting: str, allowed_hosts: set[str], why: str,
                             postgres_hint: str = "") -> URL:
    """Parse `url` and refuse anything but a Postgres on one of `allowed_hosts`.

    `setting` names the variable in the messages; `why` says what the caller would
    destroy; `postgres_hint` is appended to the not-Postgres message.
    """
    try:
        parsed = make_url(url)
    except Exception:
        raise RuntimeError(f"{setting} is not a valid database URL.") from None
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError(f"{setting} must be a postgresql:// URL{postgres_hint}.")
    if parsed.host not in allowed_hosts:
        raise RuntimeError(
            f"{setting} must point at a local Postgres (host {', '.join(sorted(allowed_hosts))}): "
            f"{why}. Refusing to start."
        )
    # libpq lets the query string (`?host=`, `?hostaddr=`, `?service=`) and the PGHOSTADDR /
    # PGSERVICE variables override the host above, so none of them may be used.
    if parsed.query:
        raise RuntimeError(f"{setting} must not have a query string (?...): it can change the host.")
    for var in ("PGHOSTADDR", "PGSERVICE"):
        if os.environ.get(var):
            raise RuntimeError(f"Unset {var}: it can send the connection to another host.")
    return parsed
