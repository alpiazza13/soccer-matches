"""
Choosing the test database when the suite runs against Postgres (`TEST_DATABASE_URL`).

The session fixture in `conftest.py` drops every table, so:
- the URL must be a `postgresql` URL on a local host (`LOCAL_HOSTS`), checked before connecting;
- the tests never use the database named in the URL. Each branch gets its own, `test_<branch>`,
  created on that server if missing, so test runs in parallel worktrees (ADR-0002) sharing one
  Postgres don't drop each other's tables. The URL's own database is only used to create it.

Error messages never include the URL: it may hold a password.
"""
import hashlib
import os
import re
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

LOCAL_HOSTS = {"localhost", "127.0.0.1", "postgres"}  # `postgres`: a CI or compose service name
MAX_NAME_LENGTH = 63  # Postgres truncates longer identifiers
PREFIX = "test_"


def check_local_url(url: str) -> URL:
    """Parse `url` and refuse anything but a Postgres on a local host."""
    try:
        parsed = make_url(url)
    except Exception:
        raise RuntimeError("TEST_DATABASE_URL is not a valid database URL.") from None
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError("TEST_DATABASE_URL must be a postgresql:// URL; unset it to use SQLite.")
    if parsed.host not in LOCAL_HOSTS:
        raise RuntimeError(
            "TEST_DATABASE_URL must point at a local Postgres (host "
            f"{', '.join(sorted(LOCAL_HOSTS))}): the tests drop every table. Refusing to start."
        )
    # libpq lets the query string (`?host=`, `?hostaddr=`, `?service=`) and the PGHOSTADDR /
    # PGSERVICE variables override the host above, so none of them may be used.
    if parsed.query:
        raise RuntimeError("TEST_DATABASE_URL must not have a query string (?...): it can change the host.")
    for var in ("PGHOSTADDR", "PGSERVICE"):
        if os.environ.get(var):
            raise RuntimeError(f"Unset {var}: it can send the tests' connection to another host.")
    return parsed


def test_database_name(branch: str, folder: str) -> str:
    """`test_<branch>`, or `test_<folder>` on a detached HEAD: lowercase, `[a-z0-9_]` only,
    at most 63 characters. A longer name is cut and ends in a hash of the full label, so two
    long branches that start alike still get different databases."""
    label = branch.strip() or folder.strip() or "local"
    name = PREFIX + re.sub(r"[^a-z0-9_]", "_", label.lower())
    if len(name) <= MAX_NAME_LENGTH:
        return name
    digest = hashlib.sha256(label.encode()).hexdigest()[:8]
    return name[: MAX_NAME_LENGTH - 9] + "_" + digest


# Not a test, despite the name: keep pytest from collecting it if a test module imports it.
test_database_name.__test__ = False


def _git(*args: str, cwd: Path) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return ""
    return result.stdout.strip()


def current_test_database_name(cwd: Path) -> str:
    """The database name for the checkout `cwd` is in (its branch, else its folder)."""
    branch = _git("branch", "--show-current", cwd=cwd)
    toplevel = _git("rev-parse", "--show-toplevel", cwd=cwd)
    return test_database_name(branch, Path(toplevel).name if toplevel else "")


def prepare_postgres_test_database(url: str, cwd: Path) -> URL:
    """Check `url`, create this checkout's test database on that server if missing, and
    return the URL of the test database."""
    server = check_local_url(url)
    name = current_test_database_name(cwd)
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
            if not exists:
                # `name` contains only [a-z0-9_], so quoting it is enough.
                conn.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        admin.dispose()
    return server.set(database=name)
