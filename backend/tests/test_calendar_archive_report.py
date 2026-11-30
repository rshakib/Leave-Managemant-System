"""Unit tests for organized CSV report export of archived Google Calendar events."""

import csv
import datetime
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.calendar_event import CalendarEventArchive
from app.services.calendar_archive_report import (
    calendar_report_filename,
    generate_calendar_archive_csv,
    generate_calendar_archive_report_data,
    generate_calendar_archive_xlsx,
)
from app.services.report_rules import ReportError


def _parse_csv(payload: bytes) -> list[list[str]]:
    assert payload.startswith(b"\xef\xbb\xbf")
    text = payload.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))


def _sample_events() -> list[CalendarEventArchive]:
    now = datetime.datetime(2026, 11, 26, 9, 0, tzinfo=datetime.timezone.utc)
    return [
        CalendarEventArchive(
            id=1,
            calendar_id="c_cajtgsbnl1evhquj2j39gdq34s@group.calendar.google.com",
            google_event_id="evt_remote_1",
            title="=Sulayman & Rasel at HKL for Cleaning",
            description="Field cleaning",
            start_date=datetime.date(2026, 11, 23),
            end_date=datetime.date(2026, 11, 24),
            all_day=True,
            start_time=None,
            creator_email="sulayman@solshare.com",
            creator_name="Md. Sulayman Sulayman",
            attendees=json.dumps([
                {
                    "name": "Md. Sulayman Sulayman",
                    "email": "sulayman@solshare.com",
                    "role": "Organizer",
                    "employee_code": "SOL-BAN-22013",
                    "department": "Operations",
                },
                {
                    "name": "Rasel Khan Zarif",
                    "email": "rasel.zarif@solshare.com",
                    "role": "Attendee",
                    "employee_code": "SOL-BAN-25010",
                    "department": "Operations",
                },
                {
                    "name": "Meeting",
                    "email": "meeting@solshare.com",
                    "role": "Attendee",
                    "employee_code": None,
                    "department": None,
                },
            ]),
            created_at=now,
            updated_at=now,
        ),
        CalendarEventArchive(
            id=2,
            calendar_id="5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com",
            google_event_id="evt_absence_1",
            title="Rasel | Sick Leave",
            description=None,
            start_date=datetime.date(2026, 11, 25),
            end_date=datetime.date(2026, 11, 27),
            all_day=True,
            start_time=None,
            creator_email="rasel.zarif@solshare.com",
            creator_name="Rasel Khan Zarif",
            attendees=json.dumps([
                {
                    "name": "Rasel Khan Zarif",
                    "email": "rasel.zarif@solshare.com",
                    "role": "Organizer",
                    "employee_code": "SOL-BAN-25010",
                    "department": "Operations",
                },
            ]),
            created_at=now,
            updated_at=now,
        ),
        CalendarEventArchive(
            id=3,
            calendar_id="en.bd#holiday@group.v.calendar.google.com",
            google_event_id="evt_holiday_1",
            title="Victory Day",
            description="Public holiday",
            start_date=datetime.date(2026, 12, 16),
            end_date=datetime.date(2026, 12, 16),
            all_day=True,
            start_time=None,
            creator_email="en.bd#holiday@group.v.calendar.google.com",
            creator_name="Holidays in Bangladesh",
            attendees=None,
            created_at=now,
            updated_at=now,
        ),
    ]


def _mock_session_with(events: list[CalendarEventArchive]) -> AsyncMock:
    session = AsyncMock()
    scalars_res = MagicMock()
    scalars_res.all.return_value = events
    session.scalars.return_value = scalars_res
    return session


@pytest.mark.anyio
async def test_export_events_layout_formats_and_escapes():
    session = _mock_session_with(_sample_events())
    payload, row_count = await generate_calendar_archive_csv(session, layout="events")

    assert row_count == 3
    rows = _parse_csv(payload)
    assert rows[0][0] == "Sl."
    assert len(rows) == 4

    first = rows[1]
    assert first[1] == "2026-11-23"
    assert first[2] == "2026-11-24"
    assert first[4] == "2"  # Duration
    assert first[6] == "Working Remotely / Field"
    assert first[7] == "Working Remotely"
    # Formula injection guard prefixes '=' with "'"
    assert first[8] == "'=Sulayman & Rasel at HKL for Cleaning"
    assert first[10] == "Md. Sulayman Sulayman; Rasel Khan Zarif"
    assert "meeting@solshare.com" not in first[13]
    assert first[15] == "2"


@pytest.mark.anyio
async def test_export_employees_layout_expands_multi_person_events():
    session = _mock_session_with(_sample_events())
    payload, row_count = await generate_calendar_archive_csv(session, layout="employees")

    # 2 people from evt_1 + 1 from evt_2 + 1 company holiday row = 4
    assert row_count == 4
    rows = _parse_csv(payload)
    names = [r[2] for r in rows[1:]]
    assert "Md. Sulayman Sulayman" in names
    assert "Rasel Khan Zarif" in names
    assert "(Company / Holiday)" in names
    assert "Meeting" not in names


@pytest.mark.anyio
async def test_export_summary_layout_clamps_overlap_days_and_skips_company_holiday():
    events = _sample_events()[:2] + [
        CalendarEventArchive(
            id=4,
            calendar_id="5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com",
            google_event_id="evt_sys_holiday",
            title="Company Holiday",
            start_date=datetime.date(2026, 11, 12),
            end_date=datetime.date(2026, 11, 12),
            all_day=True,
            creator_email="enamul.hassan@solshare.com",
            creator_name="A S M Enamul Hassan",
            attendees=json.dumps([
                {"name": "A S M Enamul Hassan", "email": "enamul.hassan@solshare.com", "role": "Organizer", "employee_code": "SOL-BAN-22008", "department": "General Management"}
            ]),
        )
    ]
    session = _mock_session_with(events)
    payload, row_count = await generate_calendar_archive_csv(
        session,
        layout="summary",
        start_date=datetime.date(2026, 10, 27),
        end_date=datetime.date(2026, 11, 26),
    )

    # Enamul creating "Company Holiday" must not pollute employee leave summary
    assert row_count == 2
    rows = _parse_csv(payload)
    by_name = {r[2]: r for r in rows[1:]}
    assert "A S M Enamul Hassan" not in by_name

    sulayman = by_name["Md. Sulayman Sulayman"]
    assert sulayman[5] == "1"  # Total events
    assert sulayman[6] == "0"  # Leave events
    assert sulayman[8] == "1"  # Remote events
    assert sulayman[9] == "2"  # Remote days (Nov 23-24)
    assert sulayman[11] == "1"  # As Organizer

    rasel = by_name["Rasel Khan Zarif"]
    assert rasel[5] == "2"  # Total events
    assert rasel[6] == "1"  # Leave events
    assert rasel[7] == "2"  # Leave days clamped (Nov 25-26 within Oct 27..Nov 26)
    assert rasel[8] == "1"  # Remote events
    assert rasel[9] == "2"  # Remote days
    assert rasel[11] == "1"  # Organizer once
    assert rasel[12] == "1"  # Attendee once


@pytest.mark.anyio
async def test_export_xlsx_builds_valid_multisheet_workbook():
    session = _mock_session_with(_sample_events())
    xlsx_bytes, primary_count = await generate_calendar_archive_xlsx(
        session,
        layout="events",
        start_date=datetime.date(2026, 10, 27),
        end_date=datetime.date(2026, 12, 20),
    )

    assert primary_count == 3
    assert xlsx_bytes[:2] == b"PK"

    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
        names = set(zf.namelist())
        assert "xl/workbook.xml" in names
        assert "xl/styles.xml" in names
        assert "xl/sharedStrings.xml" in names
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_names = [
            el.attrib["name"]
            for el in wb_root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet")
        ]
        assert sheet_names == [
            "Executive Summary",
            "All Events",
            "Employee Summary",
            "Employee Activity",
            "Holidays & Weekends",
        ]
        # Verify every XML part parses cleanly
        for member in names:
            if member.endswith(".xml") or member.endswith(".rels"):
                ET.fromstring(zf.read(member))


@pytest.mark.anyio
async def test_report_preview_data_structure():
    session = _mock_session_with(_sample_events())
    data = await generate_calendar_archive_report_data(session)
    assert data["kpis"]["total_events"] == 3
    assert data["kpis"]["leave_events"] == 1
    assert data["kpis"]["remote_events"] == 1
    assert data["kpis"]["holiday_events"] == 1
    assert len(data["departments"]) == 1
    assert data["departments"][0]["department"] == "Operations"
    assert len(data["holidays"]) == 1


@pytest.mark.anyio
async def test_export_rejects_invalid_layout():
    session = _mock_session_with([])
    with pytest.raises(ReportError):
        await generate_calendar_archive_csv(session, layout="unknown")  # type: ignore[arg-type]


def test_calendar_report_filename():
    assert calendar_report_filename(
        "events",
        datetime.date(2026, 10, 27),
        datetime.date(2026, 11, 26),
        datetime.date(2026, 11, 26),
        fmt="xlsx",
    ) == "calendar-activity-report-2026-10-27-to-2026-11-26.xlsx"
    assert calendar_report_filename(
        "events",
        datetime.date(2026, 10, 27),
        datetime.date(2026, 11, 26),
        datetime.date(2026, 11, 26),
        fmt="csv",
    ) == "calendar-events-report-2026-10-27-to-2026-11-26.csv"
