"""add users.created_at

Revision ID: e4a7c2b9f031
Revises: 48b3ee4b29cf
Create Date: 2026-12-14

Upgrade adds the nullable, timezone-aware column `users.created_at` (issue #73).
New accounts get their sign-up time from POST /users. Existing accounts stay
NULL: their sign-up time was never recorded, and filling in the migration's time
would make every one of them look as if it signed up that day. Adding a nullable
column without a default doesn't rewrite the table, and code from before #73
never reads it, so this can run before the backend is deployed.

Downgrade drops the column, and with it the sign-up times recorded since.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4a7c2b9f031'
down_revision: Union[str, Sequence[str], None] = '48b3ee4b29cf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('users', sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Batch mode, so SQLite (local and tests) can drop the column too.
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('created_at')
