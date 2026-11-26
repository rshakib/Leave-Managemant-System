"""Unit tests for the Google Calendar event archive service."""

import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.calendar_event import CalendarEventArchive
from app.services.calendar_archive import archive_calendar_events
from app.services.google_calendar import CalendarFetchResult, ParsedCalendarEvent


@pytest.mark.anyio
async def test_archive_calendar_events_inserts_new_events():
    mock_events = [
        ParsedCalendarEvent(
            event_id="evt_001",
            title="Team Meeting",
            start_date=datetime.date(2026, 11, 10),
            end_date=datetime.date(2026, 11, 10),
            all_day=True,
            start_time=None,
            description="Discussion",
            html_link="https://calendar.google.com/event?eid=1",
        ),
    ]

    mock_result = CalendarFetchResult(
        enabled=True,
        calendar_id="test_calendar@group.calendar.google.com",
        calendar_summary="Test Calendar",
        events=mock_events,
        error=None,
    )

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_scalars = MagicMock()
    # First query returns None (not existing)
    mock_scalars.first.return_value = None
    mock_session.scalars.return_value = mock_scalars

    with patch("app.services.calendar_archive.fetch_events_safe", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = mock_result

        res = await archive_calendar_events(
            session=mock_session,
            calendar_id="test_calendar@group.calendar.google.com",
            days_back=30,
            days_forward=30,
        )

        assert res["success"] is True
        assert res["scanned_count"] == 1
        assert res["inserted_count"] == 1
        assert res["updated_count"] == 0
        assert res["skipped_count"] == 0
        assert mock_session.add.called
        assert mock_session.commit.called


@pytest.mark.anyio
async def test_archive_calendar_events_updates_and_skips():
    existing_row = CalendarEventArchive(
        id=1,
        calendar_id="test_calendar@group.calendar.google.com",
        google_event_id="evt_002",
        title="Old Title",
        description="Old description",
        start_date=datetime.date(2026, 11, 15),
        end_date=datetime.date(2026, 11, 15),
        all_day=True,
        start_time=None,
        html_link="https://calendar.google.com/event?eid=2",
    )

    mock_events = [
        # evt_002 has a new title -> should update
        ParsedCalendarEvent(
            event_id="evt_002",
            title="New Title",
            start_date=datetime.date(2026, 11, 15),
            end_date=datetime.date(2026, 11, 15),
            all_day=True,
            start_time=None,
            description="Old description",
            html_link="https://calendar.google.com/event?eid=2",
        ),
    ]

    mock_result = CalendarFetchResult(
        enabled=True,
        calendar_id="test_calendar@group.calendar.google.com",
        calendar_summary="Test Calendar",
        events=mock_events,
        error=None,
    )

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_scalars = MagicMock()
    mock_scalars.first.return_value = existing_row
    mock_session.scalars.return_value = mock_scalars

    with patch("app.services.calendar_archive.fetch_events_safe", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = mock_result

        res = await archive_calendar_events(
            session=mock_session,
            calendar_id="test_calendar@group.calendar.google.com",
            days_back=30,
            days_forward=30,
        )

        assert res["success"] is True
        assert res["updated_count"] == 1
        assert res["inserted_count"] == 0
        assert res["skipped_count"] == 0
        assert existing_row.title == "New Title"


@pytest.mark.anyio
async def test_archive_calendar_events_resolves_multiple_attendees():
    import json
    from app.models.employee import Employee

    mock_events = [
        ParsedCalendarEvent(
            event_id="evt_003",
            title="Sulayman & Rasel at HKL for Cleaning",
            start_date=datetime.date(2026, 11, 23),
            end_date=datetime.date(2026, 11, 23),
            all_day=True,
            start_time=None,
            creator_email="sulayman@solshare.com",
            creator_name="Md. Sulayman",
            attendees=(
                {"email": "rasel.zarif@solshare.com", "name": "Rasel Khan Zarif"},
            ),
        ),
    ]

    mock_result = CalendarFetchResult(
        enabled=True,
        calendar_id="test_calendar@group.calendar.google.com",
        calendar_summary="Test Calendar",
        events=mock_events,
        error=None,
    )

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    # Emulate employees scalar query
    emp1 = Employee(id=22, full_name="Md. Sulayman Sulayman", email="sulayman@solshare.com")
    emp2 = Employee(id=44, full_name="Rasel Khan Zarif", email="rasel.zarif@solshare.com")

    # Configure session.scalars to return employees, departments, then None for existing event check
    mock_emp_scalars = MagicMock()
    mock_emp_scalars.all.return_value = [emp1, emp2]

    mock_dept_scalars = MagicMock()
    mock_dept_scalars.all.return_value = []

    mock_event_scalars = MagicMock()
    mock_event_scalars.first.return_value = None

    mock_session.scalars.side_effect = [mock_emp_scalars, mock_dept_scalars, mock_event_scalars]

    with patch("app.services.calendar_archive.fetch_events_safe", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = mock_result

        res = await archive_calendar_events(
            session=mock_session,
            calendar_id="test_calendar@group.calendar.google.com",
            days_back=30,
            days_forward=30,
        )

        assert res["success"] is True
        assert res["inserted_count"] == 1
        added_row = mock_session.add.call_args[0][0]
        assert added_row.attendees is not None
        participants = json.loads(added_row.attendees)
        assert len(participants) == 2
        emails = [p["email"] for p in participants]
        assert "sulayman@solshare.com" in emails
        assert "rasel.zarif@solshare.com" in emails
