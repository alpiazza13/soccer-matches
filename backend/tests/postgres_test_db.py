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
import re
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.utils.local_postgres import check_local_postgres_url

LOCAL_HOSTS = {"localhost", "127.0.0.1", "postgres"}  # `postgres`: a CI or compose service name
MAX_NAME_LENGTH = 63  # Postgres truncates longer identifiers
PREFIX = "test_"


def check_local_url(url: str) -> URL:
    """Parse `url` and refuse anything but a Postgres on a local host."""
    return check_local_postgres_url(
        url,
        setting="TEST_DATABASE_URL",
        allowed_hosts=LOCAL_HOSTS,
        why="the tests drop every table",
        postgres_hint="; unset it to use SQLite",
    )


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
