"""Idempotent startup bootstrap for fresh databases."""

import datetime
from decimal import Decimal
import logging
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed_admin import _has_active_admin, create_first_admin
from app.cli.seed_leave_types import TYPES as DEFAULT_LEAVE_TYPES
from app.core.config import settings
from app.db.session import async_session_factory
from app.models.employee import Employee
from app.models.leave_type import LeaveType
from app.models.leave_year import LeaveYear
from app.models.weekend_setting import WeekendSetting

logger = logging.getLogger(__name__)

DEFAULT_GLOBAL_WEEKEND_DAYS = [5, 6]  # Friday, Saturday (Sunday=0 ... Saturday=6)


def default_leave_year_spec(today: datetime.date | None = None) -> tuple[str, datetime.date, datetime.date]:
    """Return (name, start_date, end_date) for the current July-June leave year."""
    if today is None:
        try:
            today = datetime.datetime.now(ZoneInfo(settings.org_timezone)).date()
        except Exception:  # noqa: BLE001 - fallback to UTC if timezone is invalid
            today = datetime.datetime.now(datetime.timezone.utc).date()
    start_year = today.year if today.month >= 7 else today.year - 1
    end_year = start_year + 1
    return (
        f"{start_year} - {end_year}",
        datetime.date(start_year, 7, 1),
        datetime.date(end_year, 6, 30),
    )


async def bootstrap_defaults(
    session: AsyncSession,
    *,
    admin_creator=create_first_admin,
) -> dict[str, bool]:
    """Create Super Admin, global weekend [5, 6], active leave year, and leave types if missing."""
    created_admin = False
    created_weekend = False
    created_leave_year = False
    created_leave_types = False

    if not await _has_active_admin(session):
        email = (settings.bootstrap_admin_email or "").strip().lower()
        name = (settings.bootstrap_admin_name or "").strip() or "Super Admin"
        password = settings.bootstrap_admin_password or ""
        if email and password:
            existing_user = await session.scalar(
                select(Employee.id).where(func.lower(Employee.email) == email).limit(1)
            )
            if existing_user is None:
                await admin_creator(
                    full_name=name,
                    email=email,
                    password=password,
                )
                created_admin = True
                logger.info("Startup bootstrap created default Super Admin (%s)", email)

    existing_weekend = await session.scalar(
        select(WeekendSetting.id).where(WeekendSetting.employee_id.is_(None)).limit(1)
    )
    if existing_weekend is None:
        session.add(
            WeekendSetting(
                employee_id=None,
                days_of_week=list(DEFAULT_GLOBAL_WEEKEND_DAYS),
            )
        )
        created_weekend = True
        logger.info(
            "Startup bootstrap initialized default global weekend %s",
            DEFAULT_GLOBAL_WEEKEND_DAYS,
        )

    existing_year = await session.scalar(select(LeaveYear.id).limit(1))
    if existing_year is None:
        year_name, start_date, end_date = default_leave_year_spec()
        session.add(
            LeaveYear(
                name=year_name,
                start_date=start_date,
                end_date=end_date,
                is_active=True,
                is_closed=False,
            )
        )
        created_leave_year = True
        logger.info("Startup bootstrap initialized active leave year '%s'", year_name)

    existing_type = await session.scalar(select(LeaveType.id).limit(1))
    if existing_type is None:
        for code, name, quota, half_day, carry, max_carry, attach in DEFAULT_LEAVE_TYPES:
            session.add(
                LeaveType(
                    code=code,
                    name=name,
                    default_quota=Decimal(quota),
                    accrual_mode="fixed",
                    allow_half_day=half_day,
                    carry_forward_allowed=carry,
                    max_carry_forward_days=Decimal(max_carry),
                    require_attachment_after_days=attach,
                    is_active=True,
                )
            )
        created_leave_types = True
        logger.info(
            "Startup bootstrap seeded %s default leave type(s)",
            len(DEFAULT_LEAVE_TYPES),
        )

    if created_weekend or created_leave_year or created_leave_types:
        await session.commit()

    return {
        "admin_created": created_admin,
        "weekend_created": created_weekend,
        "leave_year_created": created_leave_year,
        "leave_types_created": created_leave_types,
    }


async def ensure_startup_bootstrap() -> dict[str, bool]:
    """Run startup bootstrap safely against the configured database."""
    try:
        async with async_session_factory() as session:
            return await bootstrap_defaults(session)
    except Exception as exc:  # noqa: BLE001 - never block app startup on bootstrap
        logger.warning("Startup bootstrap skipped: %s", exc)
        return {
            "admin_created": False,
            "weekend_created": False,
            "leave_year_created": False,
            "leave_types_created": False,
        }
