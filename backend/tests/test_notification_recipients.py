"""Offline unit tests for employee notification recipients (app requests + Google Calendar leave events)."""

import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.employee import Employee
from app.services.calendar_archive import archive_calendar_events
from app.services.email_rules import (
    CALENDAR_LEAVE_EVENT,
    SUBMITTED,
    SUBMITTED_WATCHER,
    plan_emails,
)
from app.services.email_templates import render_email
from app.services.google_calendar import CalendarFetchResult, ParsedCalendarEvent


def test_submitted_plans_both_approver_and_watcher_emails():
    facts = {
        "request_id": 101,
        "employee_code": "SOL-BAN-25010",
        "employee_name": "Rasel Khan Zarif",
        "employee_email": "rasel.zarif@solshare.com",
        "leave_type_code": "SL",
        "leave_type_name": "Sick Leave",
        "start_date": "2026-11-27",
        "end_date": "2026-11-27",
        "day_type": "FULL_DAY",
        "chargeable_days": "1.00",
        "reason": "Fever",
        "approvers": [
            {"id": 10, "name": "Faruq Hossain", "email": "faruk.hossan@solshare.com", "is_active": True, "token": "tok1"}
        ],
        "notification_recipient_emails": [
            "faruk.hossan@solshare.com",  # already an approver -> deduped out of watcher FYI
            "anisha.hassan@solshare.com",
            "jamil.ahmed@solshare.com",
            "rasel.zarif@solshare.com",  # self -> ignored
            "raton.hosen@solshare.com",
        ],
    }

    specs = plan_emails(SUBMITTED, facts)
    by_type = {s.event_type: s for s in specs}

    assert SUBMITTED in by_type
    assert by_type[SUBMITTED].to_emails == ("faruk.hossan@solshare.com",)

    assert SUBMITTED_WATCHER in by_type
    assert by_type[SUBMITTED_WATCHER].to_emails == (
        "anisha.hassan@solshare.com",
        "jamil.ahmed@solshare.com",
        "raton.hosen@solshare.com",
    )
    assert by_type[SUBMITTED_WATCHER].dedupe_key == "submitted_watcher:101"

    subj, text, html = render_email(
        SUBMITTED_WATCHER, by_type[SUBMITTED_WATCHER].payload, "http://localhost:5173"
    )
    assert "Rasel Khan Zarif" in subj
    assert "Sick Leave" in text
    assert "Open in Application" in html


def test_calendar_leave_event_plans_and_renders_cleanly():
    facts = {
        "google_event_id": "gcal_evt_999",
        "employee_id": 44,
        "employee_code": "SOL-BAN-25010",
        "employee_name": "Rasel Khan Zarif",
        "employee_email": "rasel.zarif@solshare.com",
        "event_title": "Zarif | Sick Leave",
        "start_date": "2026-11-27",
        "end_date": "2026-11-27",
        "schedule": "All Day",
        "calendar_name": "Vacation & Absence",
        "description": "Not feeling well",
        "notification_recipient_emails": [
            "anisha.hassan@solshare.com",
            "jamil.ahmed@solshare.com",
            "raton.hosen@solshare.com",
        ],
    }

    specs = plan_emails(CALENDAR_LEAVE_EVENT, facts)
    assert len(specs) == 1
    spec = specs[0]
    assert spec.event_type == CALENDAR_LEAVE_EVENT
    assert spec.to_emails == (
        "anisha.hassan@solshare.com",
        "jamil.ahmed@solshare.com",
        "raton.hosen@solshare.com",
    )
    assert spec.dedupe_key == "gcal_leave:gcal_evt_999:44"

    subj, text, html = render_email(
        CALENDAR_LEAVE_EVENT, spec.payload, "http://localhost:5173"
    )
    assert "Rasel Khan Zarif" in subj
    assert "Zarif | Sick Leave" in text
    assert "View Calendar Archive" in html


@pytest.mark.anyio
async def test_archive_notifies_watchers_on_new_upcoming_calendar_leave():
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    mock_events = [
        ParsedCalendarEvent(
            event_id="evt_leave_new",
            title="Rasel | Sick Leave",
            start_date=tomorrow,
            end_date=tomorrow,
            all_day=True,
            creator_email="rasel.zarif@solshare.com",
            creator_name="Rasel Khan Zarif",
        ),
    ]
    mock_result = CalendarFetchResult(
        enabled=True,
        calendar_id="5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com",
        calendar_summary="Vacation & Absence",
        events=mock_events,
    )

    emp = Employee(id=44, employee_code="SOL-BAN-25010", full_name="Rasel Khan Zarif", email="rasel.zarif@solshare.com")
    watcher = Employee(id=33, employee_code="SOL-BAN-25003", full_name="Anisha Hassan", email="anisha.hassan@solshare.com")

    mock_session = AsyncMock()
    mock_session.add = MagicMock()

    emp_scalars = MagicMock()
    emp_scalars.all.return_value = [emp, watcher]
    dept_scalars = MagicMock()
    dept_scalars.all.return_value = []
    event_scalars = MagicMock()
    event_scalars.first.return_value = None
    mock_session.scalars.side_effect = [emp_scalars, dept_scalars, event_scalars]

    with (
        patch("app.services.calendar_archive.fetch_events_safe", new_callable=AsyncMock, return_value=mock_result),
        patch("app.services.notification_recipients.active_recipient_employees", new_callable=AsyncMock, return_value=[watcher]),
        patch("app.services.notifications.enqueue_events", new_callable=AsyncMock, return_value=1) as mock_enqueue,
    ):
        res = await archive_calendar_events(
            session=mock_session,
            calendar_id="5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com",
        )

    assert res["inserted_count"] == 1
    mock_enqueue.assert_awaited_once()
    call_args = mock_enqueue.call_args[0]
    assert call_args[1] == "CALENDAR_LEAVE_EVENT"
    assert call_args[2]["notification_recipient_emails"] == ["anisha.hassan@solshare.com"]
