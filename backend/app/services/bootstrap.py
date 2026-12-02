"""Idempotent startup bootstrap for fresh databases."""

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed_admin import _has_active_admin, create_first_admin
from app.core.config import settings
from app.db.session import async_session_factory
from app.models.employee import Employee
from app.models.weekend_setting import WeekendSetting

logger = logging.getLogger(__name__)

DEFAULT_GLOBAL_WEEKEND_DAYS = [5, 6]  # Friday, Saturday (Sunday=0 ... Saturday=6)


async def bootstrap_defaults(
    session: AsyncSession,
    *,
    admin_creator=create_first_admin,
) -> dict[str, bool]:
    """Create initial Super Admin and default global weekend [5, 6] if missing."""
    created_admin = False
    created_weekend = False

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
        await session.commit()
        created_weekend = True
        logger.info(
            "Startup bootstrap initialized default global weekend %s",
            DEFAULT_GLOBAL_WEEKEND_DAYS,
        )

    return {"admin_created": created_admin, "weekend_created": created_weekend}


async def ensure_startup_bootstrap() -> dict[str, bool]:
    """Run startup bootstrap safely against the configured database."""
    try:
        async with async_session_factory() as session:
            return await bootstrap_defaults(session)
    except Exception as exc:  # noqa: BLE001 - never block app startup on bootstrap
        logger.warning("Startup bootstrap skipped: %s", exc)
        return {"admin_created": False, "weekend_created": False}
