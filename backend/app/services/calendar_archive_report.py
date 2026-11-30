"""Cleanly organized multi-format (XLSX, CSV, JSON preview) report generation for archived Google Calendar events."""

import datetime
import json
import re
from collections import defaultdict
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.calendar_event import CalendarEventArchive
from app.services.calendar_archive import is_ignored_participant
from app.services.report_rules import ReportError, csv_safe, org_local_iso
from app.services.reports import csv_chunk
from app.services.xlsx_writer import (
    STYLE_BADGE_HOLIDAY,
    STYLE_BADGE_LEAVE,
    STYLE_BADGE_MEETING,
    STYLE_BADGE_REMOTE,
    STYLE_CENTER,
    STYLE_CENTER_ALT,
    STYLE_HEADER,
    STYLE_HEADER_CENTER,
    STYLE_INT,
    STYLE_INT_ALT,
    STYLE_KPI_LABEL,
    STYLE_KPI_VALUE,
    STYLE_SECTION,
    STYLE_SUBTITLE,
    STYLE_TEXT,
    STYLE_TEXT_ALT,
    STYLE_TITLE,
    STYLE_TOTAL_LABEL,
    STYLE_TOTAL_NUM,
    CellSpec,
    SheetSpec,
    XlsxWorkbookBuilder,
)

ReportLayout = Literal["events", "employees", "summary"]
ReportFormat = Literal["xlsx", "csv"]
VALID_LAYOUTS: tuple[ReportLayout, ...] = ("events", "employees", "summary")
VALID_FORMATS: tuple[ReportFormat, ...] = ("xlsx", "csv")

_COMPANY_HOLIDAY_RE = re.compile(
    r"^\s*(company holiday|weekend(\s*\[.*\])?|holiday\s*\||government holiday\s*\|)\s*",
    re.IGNORECASE,
)
_LEAVE_RE = re.compile(
    r"(\bleave\b|\bout of office\b|\b(cl|sl|el|al|lwp)\b|\|\s*weekend\b)",
    re.IGNORECASE,
)
_REMOTE_RE = re.compile(
    r"(\bwfh\b|working remotely|\bvisit(ing)?\b|\bgarage\b|\bsite\b)",
    re.IGNORECASE,
)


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
    """Classify a calendar ID into 'remote', 'absence', 'holiday', or 'other'."""
    if not calendar_id:
        return "other"
    remote_id = getattr(settings, "google_remote_calendar_id", None) or "c_cajtgsbnl1evhquj2j39gdq34s"
    company_id = getattr(settings, "google_company_calendar_id", None) or "5ugj3n0qta0uhm3tmm6n9on268"
    holiday_id = getattr(settings, "google_calendar_holiday_id", None) or "en.bd#holiday@group.v.calendar.google.com"
    if remote_id in calendar_id or "c_cajtgsbnl1evhquj2j39gdq34s" in calendar_id:
        return "remote"
    if company_id in calendar_id or "5ugj3n0qta0uhm3tmm6n9on268" in calendar_id:
        return "absence"
    if holiday_id in calendar_id or "holiday" in calendar_id.lower():
        return "holiday"
    return "other"


def classify_event(event: CalendarEventArchive) -> tuple[str, str]:
    """Classify event into (code, human_label): holiday | leave | remote | meeting."""
    bucket = calendar_bucket(event.calendar_id)
    title = (event.title or "").strip()

    if bucket == "holiday" or _COMPANY_HOLIDAY_RE.match(title):
        return ("holiday", "Holiday / Weekend")
    if bucket == "remote":
        return ("remote", "Working Remotely / Field")
    if _LEAVE_RE.search(title):
        return ("leave", "Leave / Time Off")
    if _REMOTE_RE.search(title):
        return ("remote", "Working Remotely / Field")
    return ("meeting", "Meeting / External")


def extract_availability(title: str | None) -> str:
    """Extract Reachable / Unreachable tag from event title if present."""
    if not title:
        return ""
    if re.search(r"\bunreachable\b", title, re.IGNORECASE):
        return "Unreachable"
    if re.search(r"\breachable\b", title, re.IGNORECASE):
        return "Reachable"
    return ""


def build_archive_conditions(
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> list:
    """Build shared SQLAlchemy WHERE clauses for archive listing and report export."""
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


def parse_participants(
    event: CalendarEventArchive,
    *,
    exclude_for_system_holiday: bool = False,
) -> list[dict[str, Any]]:
    """Extract clean, deduplicated employee participants from an archived event."""
    if exclude_for_system_holiday and classify_event(event)[0] == "holiday":
        return []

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


def _compute_analytics(
    events: list[CalendarEventArchive],
    range_start: datetime.date | None,
    range_end: datetime.date | None,
    tz_name: str,
) -> dict[str, Any]:
    """Build normalized structured datasets used identically by XLSX, JSON preview, and CSV."""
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

    event_rows: list[dict[str, Any]] = []
    employee_activity: list[dict[str, Any]] = []
    holiday_rows: list[dict[str, Any]] = []
    emp_stats: dict[str, dict[str, Any]] = {}
    dept_stats: dict[str, dict[str, Any]] = {}
    calendar_counts: dict[str, int] = defaultdict(int)
    type_counts: dict[str, int] = defaultdict(int)

    for ev in sorted_events:
        act_code, act_label = classify_event(ev)
        category = calendar_friendly_name(ev.calendar_id)
        availability = extract_availability(ev.title)
        full_days = _duration_days(ev.start_date, ev.end_date)
        in_range_days = _duration_days(ev.start_date, ev.end_date, range_start, range_end)
        if in_range_days <= 0:
            in_range_days = full_days
        schedule = _schedule_label(ev)
        weekday = _weekday_label(ev.start_date, ev.end_date)
        end_date = ev.end_date or ev.start_date
        synced_str = org_local_iso(ev.updated_at or ev.created_at, tz_name)

        calendar_counts[category] += 1
        type_counts[act_code] += 1

        participants = parse_participants(ev, exclude_for_system_holiday=True)
        organizer = next(
            (p for p in participants if p["role"].lower() == "organizer"),
            participants[0] if participants else None,
        )
        organizer_str = (
            (f"{organizer['name']} ({organizer['email']})" if organizer["email"] else organizer["name"])
            if organizer
            else ""
        )

        event_record = {
            "id": ev.id,
            "start_date": ev.start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "weekday": weekday,
            "days": full_days,
            "in_range_days": in_range_days,
            "schedule": schedule,
            "activity_code": act_code,
            "activity_type": act_label,
            "category": category,
            "title": ev.title,
            "availability": availability,
            "participants": "; ".join(p["name"] for p in participants),
            "employee_codes": _unique_nonempty([p["employee_code"] for p in participants]),
            "departments": _unique_nonempty([p["department"] for p in participants]),
            "emails": "; ".join(p["email"] for p in participants if p["email"]),
            "organizer": organizer_str,
            "participant_count": len(participants),
            "description": ev.description or "",
            "synced_at": synced_str,
        }
        event_rows.append(event_record)

        if act_code == "holiday":
            holiday_rows.append(event_record)
            continue

        depts_seen_in_event: set[str] = set()
        for p in participants:
            dept = p["department"] or "Unassigned"
            others = "; ".join(
                other["name"]
                for other in participants
                if other["email"].lower() != p["email"].lower() or other["name"] != p["name"]
            )
            employee_activity.append(
                {
                    "employee_code": p["employee_code"],
                    "name": p["name"],
                    "department": dept,
                    "email": p["email"],
                    "role": p["role"],
                    "start_date": ev.start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "days": full_days,
                    "schedule": schedule,
                    "activity_code": act_code,
                    "activity_type": act_label,
                    "availability": availability,
                    "category": category,
                    "title": ev.title,
                    "co_participants": others,
                    "description": ev.description or "",
                }
            )

            emp_key = p["email"].lower() if p["email"] else p["name"].lower()
            rec = emp_stats.get(emp_key)
            if rec is None:
                rec = {
                    "employee_code": p["employee_code"],
                    "name": p["name"],
                    "department": dept,
                    "email": p["email"],
                    "total_events": 0,
                    "leave_events": 0,
                    "leave_days": 0,
                    "remote_events": 0,
                    "remote_days": 0,
                    "meeting_events": 0,
                    "organizer_count": 0,
                    "attendee_count": 0,
                    "titles": [],
                }
                emp_stats[emp_key] = rec

            rec["total_events"] += 1
            if act_code == "leave":
                rec["leave_events"] += 1
                rec["leave_days"] += in_range_days
            elif act_code == "remote":
                rec["remote_events"] += 1
                rec["remote_days"] += in_range_days
            else:
                rec["meeting_events"] += 1

            if p["role"].lower() == "organizer":
                rec["organizer_count"] += 1
            else:
                rec["attendee_count"] += 1
            rec["titles"].append(f"{ev.start_date.isoformat()}: {ev.title}")

            # Department rollup
            drec = dept_stats.get(dept)
            if drec is None:
                drec = {
                    "department": dept,
                    "employees": set(),
                    "participant_entries": 0,
                    "leave_events": 0,
                    "leave_days": 0,
                    "remote_events": 0,
                    "remote_days": 0,
                    "meeting_events": 0,
                }
                dept_stats[dept] = drec
            drec["employees"].add(emp_key)
            drec["participant_entries"] += 1
            if act_code == "leave":
                drec["leave_events"] += 1
                drec["leave_days"] += in_range_days
            elif act_code == "remote":
                drec["remote_events"] += 1
                drec["remote_days"] += in_range_days
            else:
                drec["meeting_events"] += 1
            depts_seen_in_event.add(dept)

    employee_activity.sort(
        key=lambda r: (
            (r["department"] or "zzz").lower(),
            r["name"].lower(),
            r["start_date"],
            r["title"].lower(),
        )
    )
    employee_summary = sorted(
        emp_stats.values(),
        key=lambda r: ((r["department"] or "zzz").lower(), r["name"].lower()),
    )
    department_summary = sorted(
        (
            {
                "department": d["department"],
                "employee_count": len(d["employees"]),
                "total_entries": d["participant_entries"],
                "leave_events": d["leave_events"],
                "leave_days": d["leave_days"],
                "remote_events": d["remote_events"],
                "remote_days": d["remote_days"],
                "meeting_events": d["meeting_events"],
            }
            for d in dept_stats.values()
        ),
        key=lambda r: r["department"].lower(),
    )

    return {
        "kpis": {
            "total_events": len(event_rows),
            "active_employees": len(employee_summary),
            "leave_events": type_counts["leave"],
            "remote_events": type_counts["remote"],
            "meeting_events": type_counts["meeting"],
            "holiday_events": type_counts["holiday"],
        },
        "calendar_breakdown": [
            {"category": cat, "count": cnt}
            for cat, cnt in sorted(calendar_counts.items(), key=lambda item: -item[1])
        ],
        "departments": department_summary,
        "employee_summary": employee_summary,
        "employee_activity": employee_activity,
        "events": event_rows,
        "holidays": holiday_rows,
    }


def _badge_style(activity_code: str) -> int:
    if activity_code == "leave":
        return STYLE_BADGE_LEAVE
    if activity_code == "remote":
        return STYLE_BADGE_REMOTE
    if activity_code == "holiday":
        return STYLE_BADGE_HOLIDAY
    return STYLE_BADGE_MEETING


def _banner_rows(
    title: str,
    subtitle: str,
    col_count: int,
) -> tuple[list[list[CellSpec]], list[tuple[int, int, int, int]], dict[int, float]]:
    row0 = [CellSpec(title, STYLE_TITLE)] + [CellSpec("", STYLE_TITLE)] * (col_count - 1)
    row1 = [CellSpec(subtitle, STYLE_SUBTITLE)] + [CellSpec("", STYLE_SUBTITLE)] * (col_count - 1)
    row2 = [CellSpec("", 0)] * col_count
    merges = [
        (0, 0, 0, col_count - 1),
        (1, 0, 1, col_count - 1),
    ]
    heights = {0: 28.0, 1: 22.0, 2: 8.0}
    return [row0, row1, row2], merges, heights


def _period_label(
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    calendar_id: str | None,
    q: str | None,
    tz_name: str,
) -> str:
    if start_date and end_date:
        span = f"{start_date.isoformat()} to {end_date.isoformat()}"
    elif start_date:
        span = f"From {start_date.isoformat()}"
    elif end_date:
        span = f"Until {end_date.isoformat()}"
    else:
        span = "All Archived Events"
    cal_lbl = calendar_friendly_name(calendar_id) if calendar_id else "All Calendars"
    now_local = org_local_iso(datetime.datetime.now(datetime.timezone.utc), tz_name)
    parts = [f"Period: {span}", f"Source: {cal_lbl}"]
    if q and q.strip():
        parts.append(f"Filter: \"{q.strip()}\"")
    parts.append(f"Generated: {now_local} ({tz_name})")
    return "   |   ".join(parts)


async def _fetch_filtered_events(
    session: AsyncSession,
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> list[CalendarEventArchive]:
    conditions = build_archive_conditions(calendar_id, start_date, end_date, q)
    stmt = select(CalendarEventArchive)
    for cond in conditions:
        stmt = stmt.where(cond)
    stmt = stmt.order_by(CalendarEventArchive.start_date.asc(), CalendarEventArchive.id.asc())
    return list((await session.scalars(stmt)).all())


async def generate_calendar_archive_report_data(
    session: AsyncSession,
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """Return structured analytics & tables for in-app printable/PDF report view."""
    events = await _fetch_filtered_events(session, calendar_id, start_date, end_date, q)
    tz_name = settings.org_timezone
    data = _compute_analytics(events, start_date, end_date, tz_name)
    # Remove internal set fields if any & return clean JSON-serializable summary
    return {
        "meta": {
            "organization": "SOLshare",
            "title": "Google Calendar Activity & Attendance Report",
            "period": _period_label(start_date, end_date, calendar_id, q, tz_name),
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "calendar_label": calendar_friendly_name(calendar_id) if calendar_id else "All Calendars",
            "query": q or "",
        },
        **data,
    }


async def generate_calendar_archive_xlsx(
    session: AsyncSession,
    layout: ReportLayout = "events",
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
) -> tuple[bytes, int]:
    """Generate a professionally styled, multi-sheet Excel (.xlsx) management report."""
    if layout not in VALID_LAYOUTS:
        raise ReportError(
            f"Unsupported report layout '{layout}'. Choose from {', '.join(VALID_LAYOUTS)}.",
            400,
        )

    events = await _fetch_filtered_events(session, calendar_id, start_date, end_date, q)
    tz_name = settings.org_timezone
    data = _compute_analytics(events, start_date, end_date, tz_name)
    subtitle = _period_label(start_date, end_date, calendar_id, q, tz_name)
    kpis = data["kpis"]

    wb = XlsxWorkbookBuilder()

    # ------------------------------------------------------------------
    # Sheet 1: Executive Summary (KPIs + Department Rollup + Calendar Mix)
    # ------------------------------------------------------------------
    exec_rows, exec_merges, exec_heights = _banner_rows(
        "SOLshare — Google Calendar Activity & Leave Report (Executive Summary)",
        subtitle,
        9,
    )
    exec_rows.append([CellSpec("KEY METRICS OVERVIEW", STYLE_SECTION)] + [CellSpec("", STYLE_SECTION)] * 8)
    exec_merges.append((3, 0, 3, 8))
    exec_heights[3] = 22.0

    kpi_pairs = [
        ("Total Events", kpis["total_events"]),
        ("Active Employees", kpis["active_employees"]),
        ("Leave & Time Off", kpis["leave_events"]),
        ("Working Remotely", kpis["remote_events"]),
        ("Meetings / External", kpis["meeting_events"]),
        ("Holidays / Weekends", kpis["holiday_events"]),
    ]
    exec_rows.append(
        [CellSpec(lbl, STYLE_KPI_LABEL) for lbl, _ in kpi_pairs] + [CellSpec("", 0)] * 3
    )
    exec_rows.append(
        [CellSpec(val, STYLE_KPI_VALUE) for _, val in kpi_pairs] + [CellSpec("", 0)] * 3
    )
    exec_heights[4] = 22.0
    exec_heights[5] = 26.0
    exec_rows.append([CellSpec("", 0)] * 9)

    # Department breakdown table
    dept_sec_row = len(exec_rows)
    exec_rows.append([CellSpec("DEPARTMENT ACTIVITY BREAKDOWN", STYLE_SECTION)] + [CellSpec("", STYLE_SECTION)] * 8)
    exec_merges.append((dept_sec_row, 0, dept_sec_row, 8))
    exec_heights[dept_sec_row] = 22.0

    dept_headers = [
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Department", STYLE_HEADER),
        CellSpec("Unique Employees", STYLE_HEADER_CENTER),
        CellSpec("Total Entries", STYLE_HEADER_CENTER),
        CellSpec("Leave Events", STYLE_HEADER_CENTER),
        CellSpec("Leave Days", STYLE_HEADER_CENTER),
        CellSpec("Remote / Field Events", STYLE_HEADER_CENTER),
        CellSpec("Remote / Field Days", STYLE_HEADER_CENTER),
        CellSpec("Meetings / External", STYLE_HEADER_CENTER),
    ]
    exec_heights[len(exec_rows)] = 26.0
    exec_rows.append(dept_headers)

    for idx, d in enumerate(data["departments"], start=1):
        alt = idx % 2 == 0
        c_st = STYLE_CENTER_ALT if alt else STYLE_CENTER
        t_st = STYLE_TEXT_ALT if alt else STYLE_TEXT
        n_st = STYLE_INT_ALT if alt else STYLE_INT
        exec_rows.append([
            CellSpec(idx, c_st),
            CellSpec(d["department"], t_st),
            CellSpec(d["employee_count"], n_st),
            CellSpec(d["total_entries"], n_st),
            CellSpec(d["leave_events"], n_st),
            CellSpec(d["leave_days"], n_st),
            CellSpec(d["remote_events"], n_st),
            CellSpec(d["remote_days"], n_st),
            CellSpec(d["meeting_events"], n_st),
        ])

    exec_rows.append([
        CellSpec("", STYLE_TOTAL_LABEL),
        CellSpec("TOTAL", STYLE_TOTAL_LABEL),
        CellSpec(kpis["active_employees"], STYLE_TOTAL_NUM),
        CellSpec(sum(d["total_entries"] for d in data["departments"]), STYLE_TOTAL_NUM),
        CellSpec(sum(d["leave_events"] for d in data["departments"]), STYLE_TOTAL_NUM),
        CellSpec(sum(d["leave_days"] for d in data["departments"]), STYLE_TOTAL_NUM),
        CellSpec(sum(d["remote_events"] for d in data["departments"]), STYLE_TOTAL_NUM),
        CellSpec(sum(d["remote_days"] for d in data["departments"]), STYLE_TOTAL_NUM),
        CellSpec(sum(d["meeting_events"] for d in data["departments"]), STYLE_TOTAL_NUM),
    ])

    exec_rows.append([CellSpec("", 0)] * 9)
    cal_sec_row = len(exec_rows)
    exec_rows.append([CellSpec("CALENDAR SOURCE SUMMARY", STYLE_SECTION)] + [CellSpec("", STYLE_SECTION)] * 8)
    exec_merges.append((cal_sec_row, 0, cal_sec_row, 8))
    exec_heights[cal_sec_row] = 22.0
    exec_rows.append([
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Calendar Source", STYLE_HEADER),
        CellSpec("Archived Events", STYLE_HEADER_CENTER),
    ])
    for idx, c in enumerate(data["calendar_breakdown"], start=1):
        alt = idx % 2 == 0
        exec_rows.append([
            CellSpec(idx, STYLE_CENTER_ALT if alt else STYLE_CENTER),
            CellSpec(c["category"], STYLE_TEXT_ALT if alt else STYLE_TEXT),
            CellSpec(c["count"], STYLE_INT_ALT if alt else STYLE_INT),
        ])

    exec_sheet = SheetSpec(
        title="Executive Summary",
        rows=exec_rows,
        col_widths={0: 8.0, 1: 28.0, 2: 18.0, 3: 16.0, 4: 15.0, 5: 14.0, 6: 20.0, 7: 19.0, 8: 19.0},
        row_heights=exec_heights,
        merges=exec_merges,
    )

    # ------------------------------------------------------------------
    # Sheet 2: Employee Summary (Per-employee rollup with Totals footer)
    # ------------------------------------------------------------------
    sum_cols = 14
    sum_rows, sum_merges, sum_heights = _banner_rows(
        "SOLshare — Employee Activity Summary Report",
        subtitle,
        sum_cols,
    )
    sum_headers = [
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Employee ID", STYLE_HEADER_CENTER),
        CellSpec("Employee Name", STYLE_HEADER),
        CellSpec("Department", STYLE_HEADER),
        CellSpec("Email", STYLE_HEADER),
        CellSpec("Total Events", STYLE_HEADER_CENTER),
        CellSpec("Leave Events", STYLE_HEADER_CENTER),
        CellSpec("Leave Days", STYLE_HEADER_CENTER),
        CellSpec("Remote Events", STYLE_HEADER_CENTER),
        CellSpec("Remote Days", STYLE_HEADER_CENTER),
        CellSpec("Meetings / Ext.", STYLE_HEADER_CENTER),
        CellSpec("Organizer", STYLE_HEADER_CENTER),
        CellSpec("Attendee", STYLE_HEADER_CENTER),
        CellSpec("Activity Log Summary", STYLE_HEADER),
    ]
    sum_header_row = len(sum_rows) + 1
    sum_heights[len(sum_rows)] = 28.0
    sum_rows.append(sum_headers)

    for idx, rec in enumerate(data["employee_summary"], start=1):
        alt = idx % 2 == 0
        c_st = STYLE_CENTER_ALT if alt else STYLE_CENTER
        t_st = STYLE_TEXT_ALT if alt else STYLE_TEXT
        n_st = STYLE_INT_ALT if alt else STYLE_INT
        sum_rows.append([
            CellSpec(idx, c_st),
            CellSpec(rec["employee_code"], c_st),
            CellSpec(rec["name"], t_st),
            CellSpec(rec["department"], t_st),
            CellSpec(rec["email"], t_st),
            CellSpec(rec["total_events"], n_st),
            CellSpec(rec["leave_events"], n_st),
            CellSpec(rec["leave_days"], n_st),
            CellSpec(rec["remote_events"], n_st),
            CellSpec(rec["remote_days"], n_st),
            CellSpec(rec["meeting_events"], n_st),
            CellSpec(rec["organizer_count"], n_st),
            CellSpec(rec["attendee_count"], n_st),
            CellSpec("; ".join(rec["titles"]), t_st),
        ])

    sum_rows.append([
        CellSpec("", STYLE_TOTAL_LABEL),
        CellSpec("", STYLE_TOTAL_LABEL),
        CellSpec(f"TOTAL ({len(data['employee_summary'])} Employees)", STYLE_TOTAL_LABEL),
        CellSpec("", STYLE_TOTAL_LABEL),
        CellSpec("", STYLE_TOTAL_LABEL),
        CellSpec(sum(r["total_events"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["leave_events"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["leave_days"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["remote_events"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["remote_days"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["meeting_events"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["organizer_count"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec(sum(r["attendee_count"] for r in data["employee_summary"]), STYLE_TOTAL_NUM),
        CellSpec("", STYLE_TOTAL_LABEL),
    ])

    sum_sheet = SheetSpec(
        title="Employee Summary",
        rows=sum_rows,
        col_widths={
            0: 6.0, 1: 16.0, 2: 26.0, 3: 20.0, 4: 28.0,
            5: 12.0, 6: 12.0, 7: 11.0, 8: 13.0, 9: 12.0, 10: 14.0, 11: 10.0, 12: 10.0, 13: 48.0,
        },
        row_heights=sum_heights,
        merges=sum_merges,
        freeze_row=sum_header_row,
        auto_filter_ref=f"A{sum_header_row}:N{sum_header_row + len(data['employee_summary'])}",
    )

    # ------------------------------------------------------------------
    # Sheet 3: Employee Activity Log (1 row per person per event)
    # ------------------------------------------------------------------
    act_cols = 15
    act_rows, act_merges, act_heights = _banner_rows(
        "SOLshare — Employee-wise Activity Breakdown",
        subtitle,
        act_cols,
    )
    act_headers = [
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Employee ID", STYLE_HEADER_CENTER),
        CellSpec("Employee Name", STYLE_HEADER),
        CellSpec("Department", STYLE_HEADER),
        CellSpec("Role", STYLE_HEADER_CENTER),
        CellSpec("Start Date", STYLE_HEADER_CENTER),
        CellSpec("End Date", STYLE_HEADER_CENTER),
        CellSpec("Days", STYLE_HEADER_CENTER),
        CellSpec("Schedule", STYLE_HEADER_CENTER),
        CellSpec("Activity Type", STYLE_HEADER_CENTER),
        CellSpec("Availability", STYLE_HEADER_CENTER),
        CellSpec("Calendar Source", STYLE_HEADER),
        CellSpec("Event Title", STYLE_HEADER),
        CellSpec("Co-Participants", STYLE_HEADER),
        CellSpec("Notes / Description", STYLE_HEADER),
    ]
    act_header_row = len(act_rows) + 1
    act_heights[len(act_rows)] = 28.0
    act_rows.append(act_headers)

    for idx, row in enumerate(data["employee_activity"], start=1):
        alt = idx % 2 == 0
        c_st = STYLE_CENTER_ALT if alt else STYLE_CENTER
        t_st = STYLE_TEXT_ALT if alt else STYLE_TEXT
        n_st = STYLE_INT_ALT if alt else STYLE_INT
        act_rows.append([
            CellSpec(idx, c_st),
            CellSpec(row["employee_code"], c_st),
            CellSpec(row["name"], t_st),
            CellSpec(row["department"], t_st),
            CellSpec(row["role"], c_st),
            CellSpec(row["start_date"], c_st),
            CellSpec(row["end_date"], c_st),
            CellSpec(row["days"], n_st),
            CellSpec(row["schedule"], c_st),
            CellSpec(row["activity_type"], _badge_style(row["activity_code"])),
            CellSpec(row["availability"], c_st),
            CellSpec(row["category"], t_st),
            CellSpec(row["title"], t_st),
            CellSpec(row["co_participants"], t_st),
            CellSpec(row["description"], t_st),
        ])

    emp_sheet = SheetSpec(
        title="Employee Activity",
        rows=act_rows,
        col_widths={
            0: 6.0, 1: 16.0, 2: 25.0, 3: 20.0, 4: 12.0, 5: 13.0, 6: 13.0,
            7: 8.0, 8: 11.0, 9: 24.0, 10: 14.0, 11: 20.0, 12: 36.0, 13: 28.0, 14: 34.0,
        },
        row_heights=act_heights,
        merges=act_merges,
        freeze_row=act_header_row,
        auto_filter_ref=f"A{act_header_row}:O{act_header_row + len(data['employee_activity'])}",
    )

    # ------------------------------------------------------------------
    # Sheet 4: All Events (Chronological Master Log)
    # ------------------------------------------------------------------
    ev_cols = 17
    ev_rows, ev_merges, ev_heights = _banner_rows(
        "SOLshare — Master Calendar Events Log (Chronological)",
        subtitle,
        ev_cols,
    )
    ev_headers = [
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Start Date", STYLE_HEADER_CENTER),
        CellSpec("End Date", STYLE_HEADER_CENTER),
        CellSpec("Day", STYLE_HEADER_CENTER),
        CellSpec("Days", STYLE_HEADER_CENTER),
        CellSpec("Schedule", STYLE_HEADER_CENTER),
        CellSpec("Activity Type", STYLE_HEADER_CENTER),
        CellSpec("Calendar Source", STYLE_HEADER),
        CellSpec("Event Title", STYLE_HEADER),
        CellSpec("Availability", STYLE_HEADER_CENTER),
        CellSpec("Participants", STYLE_HEADER),
        CellSpec("Employee IDs", STYLE_HEADER),
        CellSpec("Departments", STYLE_HEADER),
        CellSpec("Organizer", STYLE_HEADER),
        CellSpec("People", STYLE_HEADER_CENTER),
        CellSpec("Description", STYLE_HEADER),
        CellSpec("Synced At", STYLE_HEADER_CENTER),
    ]
    ev_header_row = len(ev_rows) + 1
    ev_heights[len(ev_rows)] = 28.0
    ev_rows.append(ev_headers)

    for idx, row in enumerate(data["events"], start=1):
        alt = idx % 2 == 0
        c_st = STYLE_CENTER_ALT if alt else STYLE_CENTER
        t_st = STYLE_TEXT_ALT if alt else STYLE_TEXT
        n_st = STYLE_INT_ALT if alt else STYLE_INT
        ev_rows.append([
            CellSpec(idx, c_st),
            CellSpec(row["start_date"], c_st),
            CellSpec(row["end_date"], c_st),
            CellSpec(row["weekday"], c_st),
            CellSpec(row["days"], n_st),
            CellSpec(row["schedule"], c_st),
            CellSpec(row["activity_type"], _badge_style(row["activity_code"])),
            CellSpec(row["category"], t_st),
            CellSpec(row["title"], t_st),
            CellSpec(row["availability"], c_st),
            CellSpec(row["participants"], t_st),
            CellSpec(row["employee_codes"], t_st),
            CellSpec(row["departments"], t_st),
            CellSpec(row["organizer"], t_st),
            CellSpec(row["participant_count"], n_st),
            CellSpec(row["description"], t_st),
            CellSpec(row["synced_at"], c_st),
        ])

    events_sheet = SheetSpec(
        title="All Events",
        rows=ev_rows,
        col_widths={
            0: 6.0, 1: 13.0, 2: 13.0, 3: 12.0, 4: 8.0, 5: 11.0,
            6: 24.0, 7: 20.0, 8: 38.0, 9: 14.0, 10: 32.0, 11: 20.0,
            12: 22.0, 13: 30.0, 14: 9.0, 15: 34.0, 16: 20.0,
        },
        row_heights=ev_heights,
        merges=ev_merges,
        freeze_row=ev_header_row,
        auto_filter_ref=f"A{ev_header_row}:Q{ev_header_row + len(data['events'])}",
    )

    # ------------------------------------------------------------------
    # Sheet 5: Holidays & Weekends (Cleanly separated)
    # ------------------------------------------------------------------
    hol_cols = 7
    hol_rows, hol_merges, hol_heights = _banner_rows(
        "SOLshare — Company Holidays, Weekends & Public Holidays",
        subtitle,
        hol_cols,
    )
    hol_headers = [
        CellSpec("Sl.", STYLE_HEADER_CENTER),
        CellSpec("Start Date", STYLE_HEADER_CENTER),
        CellSpec("End Date", STYLE_HEADER_CENTER),
        CellSpec("Day", STYLE_HEADER_CENTER),
        CellSpec("Days", STYLE_HEADER_CENTER),
        CellSpec("Calendar Source", STYLE_HEADER),
        CellSpec("Holiday / Weekend Title", STYLE_HEADER),
    ]
    hol_header_row = len(hol_rows) + 1
    hol_heights[len(hol_rows)] = 26.0
    hol_rows.append(hol_headers)

    for idx, row in enumerate(data["holidays"], start=1):
        alt = idx % 2 == 0
        c_st = STYLE_CENTER_ALT if alt else STYLE_CENTER
        t_st = STYLE_TEXT_ALT if alt else STYLE_TEXT
        n_st = STYLE_INT_ALT if alt else STYLE_INT
        hol_rows.append([
            CellSpec(idx, c_st),
            CellSpec(row["start_date"], c_st),
            CellSpec(row["end_date"], c_st),
            CellSpec(row["weekday"], c_st),
            CellSpec(row["days"], n_st),
            CellSpec(row["category"], t_st),
            CellSpec(row["title"], t_st),
        ])

    hol_sheet = SheetSpec(
        title="Holidays & Weekends",
        rows=hol_rows,
        col_widths={0: 6.0, 1: 14.0, 2: 14.0, 3: 12.0, 4: 9.0, 5: 26.0, 6: 44.0},
        row_heights=hol_heights,
        merges=hol_merges,
        freeze_row=hol_header_row,
        auto_filter_ref=f"A{hol_header_row}:G{hol_header_row + len(data['holidays'])}",
    )

    # Order sheets cleanly, prioritizing Executive Summary first
    if layout == "employees":
        ordered_sheets = [exec_sheet, emp_sheet, sum_sheet, events_sheet, hol_sheet]
        primary_count = len(data["employee_activity"])
    elif layout == "summary":
        ordered_sheets = [exec_sheet, sum_sheet, emp_sheet, events_sheet, hol_sheet]
        primary_count = len(data["employee_summary"])
    else:
        ordered_sheets = [exec_sheet, events_sheet, sum_sheet, emp_sheet, hol_sheet]
        primary_count = len(data["events"])

    for sheet in ordered_sheets:
        wb.add_sheet(sheet)

    return wb.build_bytes(), primary_count


# ------------------------------------------------------------------
# CSV Support (Clean flat spreadsheets with formula-injection protection)
# ------------------------------------------------------------------
EVENTS_REPORT_HEADER = [
    "Sl.",
    "Start Date",
    "End Date",
    "Day",
    "Duration (Days)",
    "Schedule",
    "Activity Type",
    "Calendar Category",
    "Event Title",
    "Availability",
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
    "Activity Type",
    "Availability",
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
    "Leave Events",
    "Leave Days",
    "Working Remotely Events",
    "Working Remotely Days",
    "Meetings / External Events",
    "As Organizer",
    "As Attendee",
    "Events List",
]


def calendar_report_filename(
    layout: ReportLayout,
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    today: datetime.date,
    fmt: ReportFormat = "xlsx",
) -> str:
    """Build a safe, descriptive report filename for XLSX or CSV downloads."""
    if layout not in VALID_LAYOUTS:
        raise ReportError(f"Unsupported report layout '{layout}'.", 400)
    if fmt not in VALID_FORMATS:
        raise ReportError(f"Unsupported export format '{fmt}'.", 400)
    if start_date and end_date:
        span = f"{start_date.isoformat()}-to-{end_date.isoformat()}"
    elif start_date:
        span = f"from-{start_date.isoformat()}"
    elif end_date:
        span = f"until-{end_date.isoformat()}"
    else:
        span = today.isoformat()
    prefix = "calendar-activity-report" if fmt == "xlsx" else f"calendar-{layout}-report"
    return f"{prefix}-{span}.{fmt}"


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

    events = await _fetch_filtered_events(session, calendar_id, start_date, end_date, q)
    data = _compute_analytics(events, start_date, end_date, settings.org_timezone)

    if layout == "events":
        header = EVENTS_REPORT_HEADER
        rows = [
            [
                idx,
                r["start_date"],
                r["end_date"],
                r["weekday"],
                r["days"],
                r["schedule"],
                csv_safe(r["activity_type"]),
                csv_safe(r["category"]),
                csv_safe(r["title"]),
                csv_safe(r["availability"]),
                csv_safe(r["participants"]),
                csv_safe(r["employee_codes"]),
                csv_safe(r["departments"]),
                csv_safe(r["emails"]),
                csv_safe(r["organizer"]),
                r["participant_count"],
                csv_safe(r["description"]),
                r["synced_at"],
            ]
            for idx, r in enumerate(data["events"], start=1)
        ]
    elif layout == "employees":
        header = EMPLOYEES_REPORT_HEADER
        rows = [
            [
                idx,
                csv_safe(r["employee_code"]),
                csv_safe(r["name"]),
                csv_safe(r["department"]),
                csv_safe(r["email"]),
                csv_safe(r["role"]),
                r["start_date"],
                r["end_date"],
                r["days"],
                r["schedule"],
                csv_safe(r["activity_type"]),
                csv_safe(r["availability"]),
                csv_safe(r["category"]),
                csv_safe(r["title"]),
                csv_safe(r["co_participants"]),
                csv_safe(r["description"]),
            ]
            for idx, r in enumerate(data["employee_activity"], start=1)
        ]
        # Append company holidays neatly at the bottom so CSV employees view remains complete
        next_idx = len(rows) + 1
        for hol in data["holidays"]:
            rows.append([
                next_idx,
                "",
                "(Company / Holiday)",
                "Company-wide",
                "",
                "General",
                hol["start_date"],
                hol["end_date"],
                hol["days"],
                hol["schedule"],
                csv_safe(hol["activity_type"]),
                "",
                csv_safe(hol["category"]),
                csv_safe(hol["title"]),
                "",
                csv_safe(hol["description"]),
            ])
            next_idx += 1
    else:
        header = SUMMARY_REPORT_HEADER
        rows = [
            [
                idx,
                csv_safe(r["employee_code"]),
                csv_safe(r["name"]),
                csv_safe(r["department"]),
                csv_safe(r["email"]),
                r["total_events"],
                r["leave_events"],
                r["leave_days"],
                r["remote_events"],
                r["remote_days"],
                r["meeting_events"],
                r["organizer_count"],
                r["attendee_count"],
                csv_safe("; ".join(r["titles"])),
            ]
            for idx, r in enumerate(data["employee_summary"], start=1)
        ]

    payload = b"\xef\xbb\xbf" + csv_chunk(header, rows)
    return payload, len(rows)
