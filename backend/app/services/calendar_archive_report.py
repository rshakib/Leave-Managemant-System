"""Cleanly organized CSV report generation for archived Google Calendar events."""

import datetime
import json
from collections import defaultdict
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.calendar_event import CalendarEventArchive
from app.services.calendar_archive import is_ignored_participant
from app.services.report_rules import ReportError, csv_safe, org_local_iso
from app.services.reports import csv_chunk

ReportLayout = Literal["events", "employees", "summary"]
VALID_LAYOUTS: tuple[ReportLayout, ...] = ("events", "employees", "summary")


def calendar_name_map() -> dict[str, str]:
    """Return mapping of configured Google Calendar IDs to friendly report labels."""
    company_id = (
        getattr(settings, "google_company_calendar_id", None)
        or "5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com"
    )
    remote_id = (
        getattr(settings, "google_remote_calendar_id", None)
        or "c_cajtgsbnl1evhquj2j39gdq34s@group.calendar.google.com"
    )
    holiday_id = (
        getattr(settings, "google_calendar_holiday_id", None)
        or "en.bd#holiday@group.v.calendar.google.com"
    )
    return {
        company_id: "Vacation & Absence",
        remote_id: "Working Remotely",
        holiday_id: "Holidays in Bangladesh",
        "do071oetei6cqgbj6lm7ru4ffs@group.calendar.google.com": "Pending Management Calendar",
    }


def calendar_friendly_name(calendar_id: str | None) -> str:
    """Return a concise, human-friendly category name for a calendar ID."""
    if not calendar_id:
        return "Calendar"
    mapped = calendar_name_map().get(calendar_id)
    if mapped:
        return mapped
    if "5ugj3n0qta0uhm3tmm6n9on268" in calendar_id:
        return "Vacation & Absence"
    if "c_cajtgsbnl1evhquj2j39gdq34s" in calendar_id:
        return "Working Remotely"
    if "holiday" in calendar_id.lower():
        return "Holidays in Bangladesh"
    return calendar_id


def calendar_bucket(calendar_id: str | None) -> str:
    """Classify a calendar ID into 'remote', 'absence', or 'other' for summary rollups."""
    if not calendar_id:
        return "other"
    remote_id = getattr(settings, "google_remote_calendar_id", None) or "c_cajtgsbnl1evhquj2j39gdq34s"
    company_id = getattr(settings, "google_company_calendar_id", None) or "5ugj3n0qta0uhm3tmm6n9on268"
    if remote_id in calendar_id or "c_cajtgsbnl1evhquj2j39gdq34s" in calendar_id:
        return "remote"
    if company_id in calendar_id or "5ugj3n0qta0uhm3tmm6n9on268" in calendar_id:
        return "absence"
    return "other"


def build_archive_conditions(
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> list:
    """Build shared SQLAlchemy WHERE clauses for archive listing and CSV export."""
    conditions = []
    if calendar_id:
        conditions.append(CalendarEventArchive.calendar_id == calendar_id)
    if start_date:
        conditions.append(CalendarEventArchive.end_date >= start_date)
    if end_date:
        conditions.append(CalendarEventArchive.start_date <= end_date)
    if q and q.strip():
        term = f"%{q.strip()}%"
        conditions.append(
            or_(
                CalendarEventArchive.title.ilike(term),
                CalendarEventArchive.description.ilike(term),
                CalendarEventArchive.creator_email.ilike(term),
                CalendarEventArchive.creator_name.ilike(term),
                CalendarEventArchive.attendees.ilike(term),
            )
        )
    return conditions


def parse_participants(event: CalendarEventArchive) -> list[dict[str, Any]]:
    """Extract clean, deduplicated employee participants from an archived event."""
    raw_list: list[dict[str, Any]] = []
    if event.attendees:
        try:
            loaded = json.loads(event.attendees) if isinstance(event.attendees, str) else event.attendees
            if isinstance(loaded, list):
                raw_list = loaded
        except (ValueError, TypeError):
            raw_list = []

    if not raw_list and (event.creator_name or event.creator_email):
        if event.creator_email and not is_ignored_participant(event.creator_email):
            raw_list = [
                {
                    "name": event.creator_name or "Organizer",
                    "email": event.creator_email,
                    "role": "Organizer",
                    "employee_code": None,
                    "department": None,
                    "designation": None,
                }
            ]

    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in raw_list:
        if not isinstance(p, dict):
            continue
        email = (p.get("email") or "").strip()
        if email and is_ignored_participant(email):
            continue
        key = email.lower() if email else (p.get("name") or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(
            {
                "name": (p.get("name") or "").strip() or "Member",
                "email": email,
                "role": (p.get("role") or "Attendee").strip(),
                "employee_code": (p.get("employee_code") or "").strip(),
                "department": (p.get("department") or "").strip(),
                "designation": (p.get("designation") or "").strip(),
            }
        )
    return cleaned


def _duration_days(
    start_date: datetime.date,
    end_date: datetime.date | None,
    clamp_start: datetime.date | None = None,
    clamp_end: datetime.date | None = None,
) -> int:
    effective_start = max(start_date, clamp_start) if clamp_start else start_date
    raw_end = end_date or start_date
    effective_end = min(raw_end, clamp_end) if clamp_end else raw_end
    if effective_end < effective_start:
        return 0
    return (effective_end - effective_start).days + 1


def _weekday_label(start_date: datetime.date, end_date: datetime.date | None) -> str:
    end = end_date or start_date
    if start_date == end:
        return start_date.strftime("%a")
    return f"{start_date.strftime('%a')} - {end.strftime('%a')}"


def _schedule_label(event: CalendarEventArchive) -> str:
    if event.all_day:
        return "All Day"
    return event.start_time or "Timed"


def _unique_nonempty(values: list[str]) -> str:
    seen: set[str] = set()
    ordered: list[str] = []
    for val in values:
        cleaned = (val or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return "; ".join(ordered)


EVENTS_REPORT_HEADER = [
    "Sl.",
    "Start Date",
    "End Date",
    "Day",
    "Duration (Days)",
    "Schedule",
    "Calendar Category",
    "Event Title",
    "Participants",
    "Employee Codes",
    "Departments",
    "Participant Emails",
    "Organizer",
    "Participant Count",
    "Description",
    "Synced At",
]

EMPLOYEES_REPORT_HEADER = [
    "Sl.",
    "Employee Code",
    "Employee Name",
    "Department",
    "Email",
    "Role",
    "Start Date",
    "End Date",
    "Duration (Days)",
    "Schedule",
    "Calendar Category",
    "Event Title",
    "Co-Participants",
    "Description",
]

SUMMARY_REPORT_HEADER = [
    "Sl.",
    "Employee Code",
    "Employee Name",
    "Department",
    "Email",
    "Total Events",
    "Working Remotely (Events)",
    "Working Remotely (Days)",
    "Vacation & Absence (Events)",
    "Vacation & Absence (Days)",
    "Other Calendar (Events)",
    "As Organizer",
    "As Attendee",
    "Events List",
]


def _build_events_rows(events: list[CalendarEventArchive], tz_name: str) -> list[list]:
    sorted_events = sorted(
        events,
        key=lambda e: (
            e.start_date,
            0 if e.all_day else 1,
            e.start_time or "",
            calendar_friendly_name(e.calendar_id),
            (e.title or "").lower(),
        ),
    )
    rows: list[list] = []
    for idx, ev in enumerate(sorted_events, start=1):
        participants = parse_participants(ev)
        organizer = next(
            (p for p in participants if p["role"].lower() == "organizer"),
            participants[0] if participants else None,
        )
        if organizer:
            organizer_str = (
                f"{organizer['name']} ({organizer['email']})"
                if organizer["email"]
                else organizer["name"]
            )
        elif ev.creator_name or ev.creator_email:
            organizer_str = ev.creator_name or ev.creator_email or ""
        else:
            organizer_str = ""

        rows.append(
            [
                idx,
                ev.start_date.isoformat(),
                (ev.end_date or ev.start_date).isoformat(),
                _weekday_label(ev.start_date, ev.end_date),
                _duration_days(ev.start_date, ev.end_date),
                _schedule_label(ev),
                csv_safe(calendar_friendly_name(ev.calendar_id)),
                csv_safe(ev.title),
                csv_safe("; ".join(p["name"] for p in participants)),
                csv_safe(_unique_nonempty([p["employee_code"] for p in participants])),
                csv_safe(_unique_nonempty([p["department"] for p in participants])),
                csv_safe("; ".join(p["email"] for p in participants if p["email"])),
                csv_safe(organizer_str),
                len(participants),
                csv_safe(ev.description or ""),
                org_local_iso(ev.updated_at or ev.created_at, tz_name),
            ]
        )
    return rows


def _build_employees_rows(events: list[CalendarEventArchive]) -> list[list]:
    entries: list[tuple[tuple, list]] = []
    for ev in events:
        participants = parse_participants(ev)
        category = calendar_friendly_name(ev.calendar_id)
        duration = _duration_days(ev.start_date, ev.end_date)
        schedule = _schedule_label(ev)
        end_iso = (ev.end_date or ev.start_date).isoformat()

        if not participants:
            sort_key = ("zzz", "(company / holiday)", ev.start_date, (ev.title or "").lower())
            entries.append(
                (
                    sort_key,
                    [
                        "",
                        "(Company / Holiday)",
                        "Company-wide",
                        "",
                        "General",
                        ev.start_date.isoformat(),
                        end_iso,
                        duration,
                        schedule,
                        csv_safe(category),
                        csv_safe(ev.title),
                        "",
                        csv_safe(ev.description or ""),
                    ],
                )
            )
            continue

        for p in participants:
            others = "; ".join(
                other["name"]
                for other in participants
                if other["email"].lower() != p["email"].lower() or other["name"] != p["name"]
            )
            sort_key = (
                (p["department"] or "zzz").lower(),
                p["name"].lower(),
                ev.start_date,
                (ev.title or "").lower(),
            )
            entries.append(
                (
                    sort_key,
                    [
                        csv_safe(p["employee_code"]),
                        csv_safe(p["name"]),
                        csv_safe(p["department"]),
                        csv_safe(p["email"]),
                        csv_safe(p["role"]),
                        ev.start_date.isoformat(),
                        end_iso,
                        duration,
                        schedule,
                        csv_safe(category),
                        csv_safe(ev.title),
                        csv_safe(others),
                        csv_safe(ev.description or ""),
                    ],
                )
            )

    entries.sort(key=lambda item: item[0])
    return [[idx, *row] for idx, (_, row) in enumerate(entries, start=1)]


def _build_summary_rows(
    events: list[CalendarEventArchive],
    range_start: datetime.date | None,
    range_end: datetime.date | None,
) -> list[list]:
    stats: dict[str, dict[str, Any]] = {}
    for ev in sorted(events, key=lambda e: (e.start_date, (e.title or "").lower())):
        participants = parse_participants(ev)
        if not participants:
            continue
        bucket = calendar_bucket(ev.calendar_id)
        days = _duration_days(ev.start_date, ev.end_date, range_start, range_end)
        if days <= 0:
            days = _duration_days(ev.start_date, ev.end_date)

        for p in participants:
            key = p["email"].lower() if p["email"] else p["name"].lower()
            rec = stats.get(key)
            if rec is None:
                rec = {
                    "employee_code": p["employee_code"],
                    "name": p["name"],
                    "department": p["department"],
                    "email": p["email"],
                    "total_events": 0,
                    "remote_events": 0,
                    "remote_days": 0,
                    "absence_events": 0,
                    "absence_days": 0,
                    "other_events": 0,
                    "organizer_count": 0,
                    "attendee_count": 0,
                    "titles": [],
                }
                stats[key] = rec

            rec["total_events"] += 1
            if bucket == "remote":
                rec["remote_events"] += 1
                rec["remote_days"] += days
            elif bucket == "absence":
                rec["absence_events"] += 1
                rec["absence_days"] += days
            else:
                rec["other_events"] += 1

            if p["role"].lower() == "organizer":
                rec["organizer_count"] += 1
            else:
                rec["attendee_count"] += 1

            rec["titles"].append(f"{ev.start_date.isoformat()}: {ev.title}")

    ordered = sorted(
        stats.values(),
        key=lambda r: ((r["department"] or "zzz").lower(), r["name"].lower()),
    )
    rows: list[list] = []
    for idx, rec in enumerate(ordered, start=1):
        rows.append(
            [
                idx,
                csv_safe(rec["employee_code"]),
                csv_safe(rec["name"]),
                csv_safe(rec["department"]),
                csv_safe(rec["email"]),
                rec["total_events"],
                rec["remote_events"],
                rec["remote_days"],
                rec["absence_events"],
                rec["absence_days"],
                rec["other_events"],
                rec["organizer_count"],
                rec["attendee_count"],
                csv_safe("; ".join(rec["titles"])),
            ]
        )
    return rows


def calendar_report_filename(
    layout: ReportLayout,
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    today: datetime.date,
) -> str:
    """Build a safe, descriptive CSV filename for calendar archive reports."""
    if layout not in VALID_LAYOUTS:
        raise ReportError(f"Unsupported report layout '{layout}'.", 400)
    if start_date and end_date:
        span = f"{start_date.isoformat()}-to-{end_date.isoformat()}"
    elif start_date:
        span = f"from-{start_date.isoformat()}"
    elif end_date:
        span = f"until-{end_date.isoformat()}"
    else:
        span = today.isoformat()
    return f"calendar-{layout}-report-{span}.csv"


async def count_filtered_archive_events(
    session: AsyncSession,
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> int:
    conditions = build_archive_conditions(calendar_id, start_date, end_date, q)
    stmt = select(func.count(CalendarEventArchive.id))
    for cond in conditions:
        stmt = stmt.where(cond)
    return int((await session.execute(stmt)).scalar_one())


async def generate_calendar_archive_csv(
    session: AsyncSession,
    layout: ReportLayout = "events",
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> tuple[bytes, int]:
    """Build a UTF-8 BOM CSV report for filtered archived events and return (bytes, row_count)."""
    if layout not in VALID_LAYOUTS:
        raise ReportError(
            f"Unsupported report layout '{layout}'. Choose from {', '.join(VALID_LAYOUTS)}.",
            400,
        )

    conditions = build_archive_conditions(calendar_id, start_date, end_date, q)
    stmt = select(CalendarEventArchive)
    for cond in conditions:
        stmt = stmt.where(cond)
    stmt = stmt.order_by(CalendarEventArchive.start_date.asc(), CalendarEventArchive.id.asc())

    events = list((await session.scalars(stmt)).all())
    tz_name = settings.org_timezone

    if layout == "events":
        header = EVENTS_REPORT_HEADER
        rows = _build_events_rows(events, tz_name)
    elif layout == "employees":
        header = EMPLOYEES_REPORT_HEADER
        rows = _build_employees_rows(events)
    else:
        header = SUMMARY_REPORT_HEADER
        rows = _build_summary_rows(events, start_date, end_date)

    payload = b"\xef\xbb\xbf" + csv_chunk(header, rows)
    return payload, len(rows)
