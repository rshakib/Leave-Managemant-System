"""add can_import_data column to employee

Revision ID: a1b2c3d4e5f6
Revises: f4a9b1c2d3e4
Create Date: 2026-11-30 12:42:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f4a9b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add can_import_data boolean flag to employee table."""
    op.add_column(
        "employee",
        sa.Column(
            "can_import_data",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove can_import_data column from employee table."""
    op.drop_column("employee", "can_import_data")
