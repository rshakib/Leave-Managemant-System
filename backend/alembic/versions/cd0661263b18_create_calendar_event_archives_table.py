"""create calendar_event_archives table

Revision ID: cd0661263b18
Revises: 33f9dace77a1
Create Date: 2026-11-23 07:29:20.370046

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cd0661263b18'
down_revision: Union[str, Sequence[str], None] = '33f9dace77a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'calendar_event_archives',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('calendar_id', sa.String(length=255), nullable=False),
        sa.Column('google_event_id', sa.String(length=255), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('all_day', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('start_time', sa.String(length=50), nullable=True),
        sa.Column('creator_email', sa.String(length=255), nullable=True),
        sa.Column('html_link', sa.String(length=1000), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_calendar_event_archives_calendar_id', 'calendar_event_archives', ['calendar_id'])
    op.create_index('ix_calendar_event_archives_google_event_id', 'calendar_event_archives', ['google_event_id'], unique=True)
    op.create_index('ix_calendar_event_archives_start_date', 'calendar_event_archives', ['start_date'])
    op.create_index('ix_calendar_event_archives_end_date', 'calendar_event_archives', ['end_date'])


def downgrade() -> None:
    op.drop_index('ix_calendar_event_archives_end_date', table_name='calendar_event_archives')
    op.drop_index('ix_calendar_event_archives_start_date', table_name='calendar_event_archives')
    op.drop_index('ix_calendar_event_archives_google_event_id', table_name='calendar_event_archives')
    op.drop_index('ix_calendar_event_archives_calendar_id', table_name='calendar_event_archives')
    op.drop_table('calendar_event_archives')
