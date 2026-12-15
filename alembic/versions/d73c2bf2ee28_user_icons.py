"""add user_icons

Revision ID: d73c2bf2ee28
Revises: e4a7c2b9f031
Create Date: 2026-12-15

Upgrade creates `user_icons`: one row per user holding the icon they uploaded
(a small PNG, at most 100 KB), deleted with the user. A new, empty table that
code from before it never reads, so this can run before the backend is deployed.

Downgrade drops the table, and with it every uploaded icon. On production, roll
the backend back first: code that maps the table fails on every profile read
without it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd73c2bf2ee28'
down_revision: Union[str, Sequence[str], None] = 'e4a7c2b9f031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'user_icons',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('png', sa.LargeBinary(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('user_icons')
