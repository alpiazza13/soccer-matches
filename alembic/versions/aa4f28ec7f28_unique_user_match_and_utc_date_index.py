"""unique (user_id, match_id) on user_matches, index on matches.utc_date

Revision ID: aa4f28ec7f28
Revises: c1fd413d454f
Create Date: 2026-12-11

Upgrade:
1. Deletes duplicate `user_matches` rows, keeping the highest `id` of each
   (user_id, match_id) pair. Duplicates could be created by two toggles of the
   same match at the same time (issue #10).
2. Adds the unique constraint `uq_user_matches_user_id_match_id`, which the
   toggle route's `INSERT ... ON CONFLICT (user_id, match_id)` needs.
3. Adds the index `ix_matches_utc_date`; `GET /matches` sorts by that column.

Downgrade drops the constraint and the index. The duplicate rows deleted in
step 1 are gone for good: downgrading does not bring them back.

The constraint is added in Alembic's batch mode so the migration also runs on
SQLite (which can't add a constraint to an existing table); on Postgres batch
mode is a plain ALTER TABLE.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aa4f28ec7f28'
down_revision: Union[str, Sequence[str], None] = 'c1fd413d454f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(sa.text(
        "DELETE FROM user_matches WHERE id NOT IN ("
        "SELECT MAX(id) FROM user_matches GROUP BY user_id, match_id)"
    ))
    with op.batch_alter_table('user_matches') as batch_op:
        batch_op.create_unique_constraint(
            'uq_user_matches_user_id_match_id', ['user_id', 'match_id']
        )
    op.create_index('ix_matches_utc_date', 'matches', ['utc_date'], unique=False)


def downgrade() -> None:
    """Downgrade schema. Deleted duplicates are not restored."""
    op.drop_index('ix_matches_utc_date', table_name='matches')
    with op.batch_alter_table('user_matches') as batch_op:
        batch_op.drop_constraint('uq_user_matches_user_id_match_id', type_='unique')
