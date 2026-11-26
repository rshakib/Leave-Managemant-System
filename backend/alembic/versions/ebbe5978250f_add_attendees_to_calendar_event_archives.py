"""add attendees to calendar_event_archives

Revision ID: ebbe5978250f
Revises: e71f92a18342
Create Date: 2026-11-23 09:55:37.576209

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ebbe5978250f'
down_revision: Union[str, Sequence[str], None] = 'e71f92a18342'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "calendar_event_archives",
        sa.Column("attendees", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("calendar_event_archives", "attendees")
