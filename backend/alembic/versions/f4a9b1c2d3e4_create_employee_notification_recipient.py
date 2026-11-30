"""create employee_notification_recipient table

Revision ID: f4a9b1c2d3e4
Revises: ebbe5978250f
Create Date: 2026-11-26 16:58:30.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f4a9b1c2d3e4"
down_revision: Union[str, Sequence[str], None] = "ebbe5978250f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create employee_notification_recipient table."""
    op.create_table(
        "employee_notification_recipient",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("employee_id", sa.BigInteger(), nullable=False),
        sa.Column("recipient_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "employee_id <> recipient_id",
            name="ck_employee_notification_recipient_not_self",
        ),
        sa.ForeignKeyConstraint(["employee_id"], ["employee.id"]),
        sa.ForeignKeyConstraint(["recipient_id"], ["employee.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "employee_id",
            "recipient_id",
            name="uq_employee_notification_recipient",
        ),
    )
    op.create_index(
        op.f("ix_employee_notification_recipient_employee_id"),
        "employee_notification_recipient",
        ["employee_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop employee_notification_recipient table."""
    op.drop_index(
        op.f("ix_employee_notification_recipient_employee_id"),
        table_name="employee_notification_recipient",
    )
    op.drop_table("employee_notification_recipient")
