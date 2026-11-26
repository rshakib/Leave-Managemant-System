"""add creator_name to calendar_event_archives

Revision ID: e71f92a18342
Revises: cd0661263b18
Create Date: 2026-11-23 15:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e71f92a18342'
down_revision: Union[str, Sequence[str], None] = 'cd0661263b18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'calendar_event_archives',
        sa.Column('creator_name', sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('calendar_event_archives', 'creator_name')
