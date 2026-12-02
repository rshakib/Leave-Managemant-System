from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, UniqueConstraint, text
from sqlmodel import Field, SQLModel

from app.models.base import BaseModel


class EmployeeNotificationRecipient(BaseModel, SQLModel, table=True):
    __tablename__ = "employee_notification_recipient"
    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "recipient_id",
            name="uq_employee_notification_recipient",
        ),
        CheckConstraint(
            "employee_id <> recipient_id",
            name="ck_employee_notification_recipient_not_self",
        ),
    )

    id: int | None = Field(default=None, primary_key=True, sa_type=BigInteger)
    employee_id: int = Field(
        foreign_key="employee.id", sa_type=BigInteger, nullable=False, index=True
    )
    recipient_id: int = Field(foreign_key="employee.id", sa_type=BigInteger, nullable=False)
    is_active: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )


class NotificationRecipientRead(SQLModel):
    id: int
    employee_code: str
    full_name: str
    email: str


class NotificationRecipientsUpdate(SQLModel):
    recipient_ids: list[int] = Field(default_factory=list)


class EmployeeNotificationRecipientsRead(SQLModel):
    employee_id: int
    employee_code: str
    employee_name: str
    division_id: int
    department_id: int
    recipients: list[NotificationRecipientRead]
