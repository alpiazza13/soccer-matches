"""login_attempts table for brute-force protection on POST /token

Revision ID: b7e3c9d2a4f1
Revises: aa4f28ec7f28
Create Date: 2026-12-11

Upgrade creates the empty table `login_attempts` (one row per failed sign-in,
by email exactly as typed) and two indexes: (email, attempted_at), which the route
uses to count an email's recent failures, and attempted_at, for the delete of
rows older than a day that runs on each failure (issue #12, ADR-0008).

Downgrade drops the table and its indexes. The rows only matter for the 15-minute window, so
nothing of lasting value is lost; anyone locked out at that moment is
unlocked.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e3c9d2a4f1'
down_revision: Union[str, Sequence[str], None] = 'aa4f28ec7f28'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'login_attempts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(), nullable=False),
        sa.Column('ip', sa.String(), nullable=True),
        sa.Column('attempted_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_login_attempts_email_attempted_at',
        'login_attempts',
        ['email', 'attempted_at'],
        unique=False,
    )
    op.create_index(
        'ix_login_attempts_attempted_at',
        'login_attempts',
        ['attempted_at'],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_login_attempts_attempted_at', table_name='login_attempts')
    op.drop_index('ix_login_attempts_email_attempted_at', table_name='login_attempts')
    op.drop_table('login_attempts')
