"""Create the first administrator user (``python -m app.cli.seed_admin``)."""

import argparse
import asyncio
import getpass
import sys
from datetime import date

from sqlalchemy import select

from app.core.security import MIN_PASSWORD_LENGTH, hash_password
from app.db.session import async_session_factory
from app.models.department import Department
from app.models.division import Division
from app.models.employee import Employee, EmployeeRole, Role

DEFAULT_DIVISION_NAME = "Head Office"
DEFAULT_DEPARTMENT_NAME = "Administration"


async def _has_active_admin(session) -> bool:
    admin = await session.scalar(
        select(Employee)
        .join(EmployeeRole, EmployeeRole.employee_id == Employee.id)
        .where(EmployeeRole.role == Role.ADMIN, Employee.is_active.is_(True))
        .limit(1)
    )
    return admin is not None


async def _ensure_org(
    session,
    division_name: str = DEFAULT_DIVISION_NAME,
    department_name: str = DEFAULT_DEPARTMENT_NAME,
) -> tuple[int, int]:
    division = await session.scalar(select(Division).order_by(Division.id).limit(1))
    if division is None:
        division = Division(name=division_name)
        session.add(division)
        await session.flush()

    department = await session.scalar(
        select(Department)
        .where(Department.division_id == division.id)
        .order_by(Department.id)
        .limit(1)
    )
    if department is None:
        department = Department(division_id=division.id, name=department_name)
        session.add(department)
        await session.flush()

    return division.id, department.id


async def _free_code(session, base: str = "ADMIN") -> str:
    code = base
    counter = 2
    while await session.scalar(
        select(Employee).where(Employee.employee_code == code)
    ):
        code = f"{base}-{counter}"
        counter += 1
    return code


async def create_first_admin(
    *,
    full_name: str,
    email: str,
    password: str,
    division_name: str = DEFAULT_DIVISION_NAME,
    department_name: str = DEFAULT_DEPARTMENT_NAME,
) -> tuple[Employee, str]:
    """Create an administrator employee (and org if missing) and return (employee, code)."""
    normalized_email = email.strip().lower()
    async with async_session_factory() as session:
        division_id, department_id = await _ensure_org(
            session, division_name=division_name, department_name=department_name
        )
        code = await _free_code(session)
        employee = Employee(
            employee_code=code,
            full_name=full_name.strip(),
            email=normalized_email,
            password_hash=hash_password(password),
            division_id=division_id,
            department_id=department_id,
            joining_date=date.today(),
        )
        session.add(employee)
        await session.flush()
        session.add(EmployeeRole(employee_id=employee.id, role=Role.ADMIN))
        session.add(EmployeeRole(employee_id=employee.id, role=Role.EMPLOYEE))
        await session.commit()
        await session.refresh(employee)
        return employee, code


async def _seed(force: bool) -> int:
    async with async_session_factory() as session:
        if not force and await _has_active_admin(session):
            print(
                "An active ADMIN already exists. "
                "Re-run with --force to create another."
            )
            return 1

    full_name = input("Full name: ").strip()
    email = input("Email: ").strip().lower()
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Confirm password: ")

    if not full_name or not email:
        print("Full name and email are required.")
        return 1
    if password != confirm:
        print("Passwords do not match.")
        return 1
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
        return 1

    async with async_session_factory() as session:
        if await session.scalar(select(Employee).where(Employee.email == email)):
            print(f"An employee with email '{email}' already exists.")
            return 1

    _, code = await create_first_admin(
        full_name=full_name, email=email, password=password
    )
    print(f"Created admin '{email}' (employee code {code}) with roles ADMIN, EMPLOYEE.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the first administrator.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="create another admin even if an active admin already exists",
    )
    args = parser.parse_args()
    return asyncio.run(_seed(args.force))


if __name__ == "__main__":
    sys.exit(main())
