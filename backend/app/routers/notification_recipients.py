from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models.employee import Employee, Role
from app.models.employee_notification_recipient import (
    EmployeeNotificationRecipient,
    EmployeeNotificationRecipientsRead,
    NotificationRecipientRead,
    NotificationRecipientsUpdate,
)
from app.services.notification_recipients import set_notification_recipients

router = APIRouter(tags=["notification-recipients"])

ADMIN_ONLY = [Depends(require_roles(Role.ADMIN))]


@router.put(
    "/employees/{employee_id}/notification-recipients",
    response_model=list[NotificationRecipientRead],
    dependencies=ADMIN_ONLY,
)
async def put_employee_notification_recipients(
    employee_id: int,
    payload: NotificationRecipientsUpdate,
    session: AsyncSession = Depends(get_session),
    actor: Employee = Depends(get_current_user),
) -> list[NotificationRecipientRead]:
    employee = await session.get(Employee, employee_id)
    if employee is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Employee {employee_id} not found."
        )
    return await set_notification_recipients(
        session, employee, payload.recipient_ids, actor_id=actor.id
    )


@router.get(
    "/notification-assignments",
    response_model=list[EmployeeNotificationRecipientsRead],
    dependencies=ADMIN_ONLY,
)
async def list_notification_assignments(
    division_id: int | None = None,
    department_id: int | None = None,
    only_missing: bool = False,
    session: AsyncSession = Depends(get_session),
) -> list[EmployeeNotificationRecipientsRead]:
    statement = (
        select(Employee).where(Employee.is_active.is_(True)).order_by(Employee.id)
    )
    if division_id is not None:
        statement = statement.where(Employee.division_id == division_id)
    if department_id is not None:
        statement = statement.where(Employee.department_id == department_id)
    employees = (await session.scalars(statement)).all()
    if not employees:
        return []

    rows = (
        await session.scalars(
            select(EmployeeNotificationRecipient)
            .where(
                EmployeeNotificationRecipient.employee_id.in_(
                    [employee.id for employee in employees]
                ),
                EmployeeNotificationRecipient.is_active.is_(True),
            )
            .order_by(EmployeeNotificationRecipient.recipient_id)
        )
    ).all()

    by_employee: dict[int, list[int]] = {employee.id: [] for employee in employees}
    for row in rows:
        by_employee[row.employee_id].append(row.recipient_id)

    if only_missing:
        employees = [
            employee for employee in employees if not by_employee[employee.id]
        ]
        if not employees:
            return []

    recipient_ids = {
        rid for employee in employees for rid in by_employee[employee.id]
    }
    people = {}
    if recipient_ids:
        people = {
            person.id: person
            for person in (
                await session.scalars(
                    select(Employee).where(
                        Employee.id.in_(recipient_ids),
                        Employee.is_active.is_(True),
                    )
                )
            ).all()
        }

    return [
        EmployeeNotificationRecipientsRead(
            employee_id=employee.id,
            employee_code=employee.employee_code,
            employee_name=employee.full_name,
            division_id=employee.division_id,
            department_id=employee.department_id,
            recipients=[
                NotificationRecipientRead(
                    id=rid,
                    employee_code=people[rid].employee_code,
                    full_name=people[rid].full_name,
                    email=people[rid].email,
                )
                for rid in by_employee[employee.id]
                if rid in people
            ],
        )
        for employee in employees
    ]
