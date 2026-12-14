"""advance the teams and competitions id sequences past their highest id

Revision ID: 48b3ee4b29cf
Revises: b7e3c9d2a4f1
Create Date: 2026-12-14

Data only, Postgres only (on SQLite it does nothing). Until #31 the sync inserted
teams and competitions with the football-data.org id as their primary key, so
Postgres never used, and never advanced, `teams_id_seq` and
`competitions_id_seq`. The sync now lets the database assign `id`, so the
sequences must start past the ids already taken: football-data numbers some
Bundesliga clubs 1 to 5, so without this the first new team would get id 1 and
fail on "teams_pkey". Upgrade sets each sequence so that its next value is
max(id) + 1 (1 for an empty table). It can run again safely.

Downgrade changes nothing, on purpose: moving the sequences back to 1 would
only bring the collision back, and no earlier revision depends on where they
stand.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '48b3ee4b29cf'
down_revision: Union[str, Sequence[str], None] = 'b7e3c9d2a4f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("teams", "competitions")


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return  # SQLite assigns max(id) + 1 by itself: no sequence to move.
    for table in TABLES:
        sequence = bind.execute(
            sa.text(f"SELECT pg_get_serial_sequence('{table}', 'id')")
        ).scalar()
        if sequence is None:
            # setval(NULL, ...) returns NULL without an error: fail instead of doing nothing.
            raise RuntimeError(f"no id sequence on {table}")
        # is_called = false: the next nextval() returns exactly this value.
        bind.execute(
            sa.text(
                f"SELECT setval(CAST(:sequence AS regclass), "
                f"COALESCE((SELECT max(id) FROM {table}), 0) + 1, false)"
            ),
            {"sequence": sequence},
        )


def downgrade() -> None:
    """Downgrade schema: nothing to undo (see the module docstring)."""
