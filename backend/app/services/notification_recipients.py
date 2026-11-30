"""Per-employee leave notification recipient (watcher) assignment rules."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.employee import Employee
from app.models.employee_notification_recipient import (
    EmployeeNotificationRecipient,
    NotificationRecipientRead,
)
from app.services.audit import record

MAX_RECIPIENTS = 20


async def active_recipient_rows(
    session: AsyncSession, employee_id: int
) -> list[EmployeeNotificationRecipient]:
    return list(
        (
            await session.scalars(
                select(EmployeeNotificationRecipient)
                .where(
                    EmployeeNotificationRecipient.employee_id == employee_id,
                    EmployeeNotificationRecipient.is_active.is_(True),
                )
                .order_by(EmployeeNotificationRecipient.recipient_id)
            )
        ).all()
    )


async def active_recipient_employees(
    session: AsyncSession, employee_id: int
) -> list[Employee]:
    """Return active Employee objects configured as notification watchers for employee_id."""
    return list(
        (
            await session.scalars(
                select(Employee)
                .join(
                    EmployeeNotificationRecipient,
                    EmployeeNotificationRecipient.recipient_id == Employee.id,
                )
                .where(
                    EmployeeNotificationRecipient.employee_id == employee_id,
                    EmployeeNotificationRecipient.is_active.is_(True),
                    Employee.is_active.is_(True),
                )
                .order_by(Employee.id)
            )
        ).all()
    )


async def recipient_reads(
    session: AsyncSession, employee_id: int
) -> list[NotificationRecipientRead]:
    people = await active_recipient_employees(session, employee_id)
    return [
        NotificationRecipientRead(
            id=person.id,
            employee_code=person.employee_code,
            full_name=person.full_name,
            email=person.email,
        )
        for person in people
    ]


async def set_notification_recipients(
    session: AsyncSession,
    employee: Employee,
    recipient_ids: list[int],
    actor_id: int | None = None,
) -> list[NotificationRecipientRead]:
    """Replace active notification recipients for an employee."""
    deduped = list(dict.fromkeys(recipient_ids))
    if len(deduped) > MAX_RECIPIENTS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"An employee can have at most {MAX_RECIPIENTS} notification recipients.",
        )
    if employee.id in deduped:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "An employee cannot be added to their own notification list.",
        )

    if deduped:
        people = list(
            (
                await session.scalars(
                    select(Employee).where(Employee.id.in_(deduped))
                )
            ).all()
        )
        by_id = {person.id: person for person in people}
        missing = [rid for rid in deduped if rid not in by_id]
        if missing:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Employee(s) not found: {missing}"
            )
        inactive = [
            person.employee_code for person in people if not person.is_active
        ]
        if inactive:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Inactive employees cannot receive notifications: {', '.join(inactive)}",
            )

    existing = list(
        (
            await session.scalars(
                select(EmployeeNotificationRecipient).where(
                    EmployeeNotificationRecipient.employee_id == employee.id
                )
            )
        ).all()
    )
    old_active = sorted(row.recipient_id for row in existing if row.is_active)
    by_recipient = {row.recipient_id: row for row in existing}
    wanted = set(deduped)

    for row in existing:
        if row.is_active and row.recipient_id not in wanted:
            row.is_active = False

    for rid in deduped:
        if rid in by_recipient:
            if not by_recipient[rid].is_active:
                by_recipient[rid].is_active = True
        else:
            session.add(
                EmployeeNotificationRecipient(
                    employee_id=employee.id,
                    recipient_id=rid,
                    is_active=True,
                )
            )

    await record(
        session,
        actor_id,
        "employee",
        employee.id,
        "NOTIFICATION_RECIPIENTS_SET",
        old={"recipient_ids": old_active},
        new={"recipient_ids": sorted(wanted)},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Notification recipient conflict."
        ) from exc

    return await recipient_reads(session, employee.id)
