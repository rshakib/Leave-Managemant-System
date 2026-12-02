"""Offline unit tests for startup bootstrap defaults."""

import asyncio
import datetime

from app.cli.seed_leave_types import TYPES as DEFAULT_LEAVE_TYPES
from app.models.leave_type import LeaveType
from app.models.leave_year import LeaveYear
from app.models.weekend_setting import WeekendSetting
from app.services.bootstrap import (
    DEFAULT_GLOBAL_WEEKEND_DAYS,
    bootstrap_defaults,
    default_leave_year_spec,
)


class _FakeSession:
    def __init__(self, scalar_results):
        self._results = list(scalar_results)
        self.added = []
        self.committed = False

    async def scalar(self, _stmt):
        return self._results.pop(0) if self._results else None

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True


def test_default_leave_year_spec_july_june():
    assert default_leave_year_spec(datetime.date(2026, 12, 2)) == (
        "2026 - 2027",
        datetime.date(2026, 7, 1),
        datetime.date(2027, 6, 30),
    )
    assert default_leave_year_spec(datetime.date(2026, 3, 15)) == (
        "2025 - 2026",
        datetime.date(2025, 7, 1),
        datetime.date(2026, 6, 30),
    )


def test_bootstrap_creates_all_defaults_when_empty():
    # scalar(): _has_active_admin, existing email, weekend, leave_year, leave_type
    session = _FakeSession([None, None, None, None, None])
    calls = []

    async def fake_creator(**kwargs):
        calls.append(kwargs)
        return None, "ADMIN"

    result = asyncio.run(bootstrap_defaults(session, admin_creator=fake_creator))

    assert result == {
        "admin_created": True,
        "weekend_created": True,
        "leave_year_created": True,
        "leave_types_created": True,
    }
    assert len(calls) == 1
    assert calls[0]["email"] == "admin@solshare.com"
    assert session.committed is True

    weekends = [obj for obj in session.added if isinstance(obj, WeekendSetting)]
    years = [obj for obj in session.added if isinstance(obj, LeaveYear)]
    types = [obj for obj in session.added if isinstance(obj, LeaveType)]
    assert len(weekends) == 1 and weekends[0].days_of_week == DEFAULT_GLOBAL_WEEKEND_DAYS
    assert len(years) == 1 and years[0].is_active is True
    assert len(types) == len(DEFAULT_LEAVE_TYPES)


def test_bootstrap_skips_when_defaults_already_exist():
    # scalar(): _has_active_admin -> 1, weekend -> 1, leave_year -> 1, leave_type -> 1
    session = _FakeSession([1, 1, 1, 1])
    calls = []

    async def fake_creator(**kwargs):
        calls.append(kwargs)
        return None, "ADMIN"

    result = asyncio.run(bootstrap_defaults(session, admin_creator=fake_creator))

    assert result == {
        "admin_created": False,
        "weekend_created": False,
        "leave_year_created": False,
        "leave_types_created": False,
    }
    assert calls == []
    assert session.added == []
    assert session.committed is False
