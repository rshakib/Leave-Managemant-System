"""Offline unit tests for startup bootstrap defaults."""

import asyncio

from app.models.weekend_setting import WeekendSetting
from app.services.bootstrap import DEFAULT_GLOBAL_WEEKEND_DAYS, bootstrap_defaults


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


def test_bootstrap_creates_admin_and_weekend_when_missing():
    # scalar() sequence: _has_active_admin -> None, existing email -> None, weekend -> None
    session = _FakeSession([None, None, None])
    calls = []

    async def fake_creator(**kwargs):
        calls.append(kwargs)
        return None, "ADMIN"

    result = asyncio.run(bootstrap_defaults(session, admin_creator=fake_creator))

    assert result == {"admin_created": True, "weekend_created": True}
    assert len(calls) == 1
    assert calls[0]["email"] == "admin@solshare.com"
    assert session.committed is True
    assert len(session.added) == 1
    assert isinstance(session.added[0], WeekendSetting)
    assert session.added[0].employee_id is None
    assert session.added[0].days_of_week == DEFAULT_GLOBAL_WEEKEND_DAYS


def test_bootstrap_skips_when_admin_and_weekend_already_exist():
    # scalar() sequence: _has_active_admin -> 1, weekend -> 1
    session = _FakeSession([1, 1])
    calls = []

    async def fake_creator(**kwargs):
        calls.append(kwargs)
        return None, "ADMIN"

    result = asyncio.run(bootstrap_defaults(session, admin_creator=fake_creator))

    assert result == {"admin_created": False, "weekend_created": False}
    assert calls == []
    assert session.added == []
    assert session.committed is False
