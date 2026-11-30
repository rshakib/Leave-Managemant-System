"""Service for archiving and synchronizing external Google Calendar events into local database."""

import datetime
import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.calendar_event import CalendarEventArchive
from app.models.department import Department
from app.models.employee import Employee
from app.services.google_calendar import fetch_events_safe

logger = logging.getLogger(__name__)

IGNORED_PARTICIPANT_EMAILS = {
    "meeting@solshare.com",
}


def is_ignored_participant(email: str | None) -> bool:
    if not email:
        return True
    clean = email.strip().lower()
    if clean in IGNORED_PARTICIPANT_EMAILS:
        return True
    if any(tok in clean for tok in ["group.calendar.google.com", "holiday@group.v", "resource.calendar.google.com"]):
        return True
    return False


async def archive_calendar_events(
    session: AsyncSession,
    calendar_id: str,
    days_back: int = 30,
    days_forward: int = 30,
    notify_watchers: bool = True,
) -> dict[str, Any]:
    """Fetch events from a specific calendar across [today - days_back, today + days_forward]

    and store new/updated events in calendar_event_archives.
    """
    today = datetime.date.today()
    start_date = today - datetime.timedelta(days=days_back)
    end_date = today + datetime.timedelta(days=days_forward)

    fetch_res = await fetch_events_safe(start_date, end_date, calendar_id=calendar_id)
    if not fetch_res.enabled or fetch_res.error:
        logger.warning(
            "Calendar archive failed for '%s': %s", calendar_id, fetch_res.error
        )
        return {
            "calendar_id": calendar_id,
            "success": False,
            "error": fetch_res.error or "Calendar integration disabled",
            "scanned_count": 0,
            "inserted_count": 0,
            "updated_count": 0,
            "skipped_count": 0,
        }

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    inserted_count = 0
    updated_count = 0
    skipped_count = 0

    # Build employee lookup and department mapping
    try:
        employees = (await session.scalars(select(Employee))).all()
        departments = (await session.scalars(select(Department))).all()
        dept_map = {d.id: d.name for d in departments}

        email_to_emp = {e.email.lower(): e for e in employees if e.email}
        email_to_name = {e.email.lower(): e.full_name for e in employees if e.email}
        emp_by_id = {e.id: e for e in employees}

        stopwords = {
            "leave", "request", "annual", "sick", "casual", "compensatory", "emergency",
            "wfh", "work", "working", "remotely", "visit", "site", "office", "cleaning",
            "head", "meeting", "reachable", "unreachable", "weekend", "holiday", "national",
            "expo", "solar", "group", "team", "garage", "qa", "company", "and", "with", "for", "at",
            "induction", "project", "client", "field", "inspection", "support", "service", "system",
        }
        alias_map: dict[str, set[int]] = {}
        for emp in employees:
            if not emp.full_name or not emp.email:
                continue
            name_parts = re.findall(r"[a-zA-Z]+", emp.full_name.lower())
            email_parts = re.findall(r"[a-zA-Z]+", emp.email.split("@")[0].lower())
            candidates = set(name_parts + email_parts) - {"md", "mst", "asm", "dr", "pnc", "production", "ops"}
            for c in candidates:
                if len(c) >= 4 and c not in stopwords:
                    alias_map.setdefault(c, set()).add(emp.id)

        clean_alias = {k: emp_by_id[list(v)[0]] for k, v in alias_map.items() if len(v) == 1}
    except Exception:
        email_to_emp = {}
        email_to_name = {}
        clean_alias = {}
        dept_map = {}

    for ev in fetch_res.events:
        event_id = (ev.event_id or "").strip()
        if not event_id:
            continue

        email = ev.creator_email
        # Prioritize matching with employee full_name in LMS database
        name = (email_to_name.get(email.lower()) if email else None) or ev.creator_name
        if not name and email and "@" in email:
            user_part = email.split("@")[0].replace(".", " ").replace("_", " ").title()
            if not any(token in user_part.lower() for token in ["group", "calendar", "en bd", "holiday"]):
                name = user_part

        # Collect all participants (creator + Google Calendar attendees + title coworker mentions)
        participants: list[dict[str, Any]] = []
        seen_emails: set[str] = set()

        def build_participant_dict(emp_obj: Employee | None, fallback_name: str | None, email_str: str, role_label: str) -> dict[str, Any]:
            p_name = (emp_obj.full_name if emp_obj else None) or fallback_name or "Member"
            p_dept = dept_map.get(emp_obj.department_id) if emp_obj and emp_obj.department_id else None
            p_code = emp_obj.employee_code if emp_obj else None
            p_desig = emp_obj.designation if emp_obj else None
            return {
                "name": p_name,
                "email": email_str,
                "role": role_label,
                "employee_code": p_code,
                "department": p_dept,
                "designation": p_desig,
            }

        # 1. Primary creator / organizer
        if email and not is_ignored_participant(email):
            seen_emails.add(email.lower())
            creator_emp = email_to_emp.get(email.lower())
            participants.append(build_participant_dict(creator_emp, name, email, "Organizer"))

        # 2. Attendees from Google Calendar
        for att in getattr(ev, "attendees", ()):
            att_email = (att.get("email") or "").strip()
            if not att_email or is_ignored_participant(att_email) or att_email.lower() in seen_emails:
                continue
            att_emp = email_to_emp.get(att_email.lower())
            att_name = (att_emp.full_name if att_emp else None) or att.get("name")
            if not att_name and "@" in att_email:
                u_part = att_email.split("@")[0].replace(".", " ").replace("_", " ").title()
                if not any(token in u_part.lower() for token in ["group", "calendar", "en bd", "holiday"]):
                    att_name = u_part
            seen_emails.add(att_email.lower())
            participants.append(build_participant_dict(att_emp, att_name, att_email, "Attendee"))

        # 3. Coworkers mentioned in event title
        if clean_alias and ev.title:
            title_words = set(re.findall(r"[a-zA-Z]+", ev.title.lower()))
            for w in title_words:
                if w in clean_alias:
                    matched_emp = clean_alias[w]
                    if matched_emp.email and not is_ignored_participant(matched_emp.email) and matched_emp.email.lower() not in seen_emails:
                        seen_emails.add(matched_emp.email.lower())
                        participants.append(build_participant_dict(matched_emp, matched_emp.full_name, matched_emp.email, "Attendee"))

        attendees_json = json.dumps(participants) if participants else None

        existing = (
            await session.scalars(
                select(CalendarEventArchive).where(
                    CalendarEventArchive.google_event_id == event_id
                )
            )
        ).first()

        if existing is None:
            new_row = CalendarEventArchive(
                calendar_id=calendar_id,
                google_event_id=event_id,
                title=ev.title or "Untitled",
                description=ev.description,
                start_date=ev.start_date,
                end_date=ev.end_date,
                all_day=ev.all_day,
                start_time=ev.start_time,
                creator_email=email,
                creator_name=name,
                attendees=attendees_json,
                html_link=ev.html_link,
                created_at=now_utc,
                updated_at=now_utc,
            )
            session.add(new_row)
            inserted_count += 1

            # Notify configured watchers only on manual sync (never on background daily fetch).
            if notify_watchers and email_to_emp and new_row.end_date >= today:
                from app.services.calendar_archive_report import (
                    calendar_friendly_name,
                    classify_event,
                )
                from app.services.notification_recipients import active_recipient_employees
                from app.services.notifications import enqueue_events

                if classify_event(new_row)[0] == "leave":
                    cal_label = calendar_friendly_name(calendar_id)
                    sched_label = "All Day" if new_row.all_day else (new_row.start_time or "Timed")
                    for p in participants:
                        p_email = (p.get("email") or "").strip().lower()
                        matched_emp = email_to_emp.get(p_email)
                        if not matched_emp:
                            continue
                        watchers = await active_recipient_employees(session, matched_emp.id)
                        if not watchers:
                            continue
                        await enqueue_events(
                            session,
                            "CALENDAR_LEAVE_EVENT",
                            {
                                "google_event_id": new_row.google_event_id,
                                "employee_id": matched_emp.id,
                                "employee_code": matched_emp.employee_code,
                                "employee_name": matched_emp.full_name,
                                "employee_email": matched_emp.email,
                                "event_title": new_row.title,
                                "start_date": new_row.start_date.isoformat(),
                                "end_date": new_row.end_date.isoformat(),
                                "schedule": sched_label,
                                "calendar_name": cal_label,
                                "description": new_row.description or "",
                                "notification_recipient_emails": [
                                    w.email for w in watchers if w.email
                                ],
                            },
                        )
        else:
            # Check if any details changed
            changed = False
            if existing.title != ev.title:
                existing.title = ev.title or "Untitled"
                changed = True
            if existing.description != ev.description:
                existing.description = ev.description
                changed = True
            if existing.start_date != ev.start_date:
                existing.start_date = ev.start_date
                changed = True
            if existing.end_date != ev.end_date:
                existing.end_date = ev.end_date
                changed = True
            if existing.all_day != ev.all_day:
                existing.all_day = ev.all_day
                changed = True
            if existing.start_time != ev.start_time:
                existing.start_time = ev.start_time
                changed = True
            if existing.html_link != ev.html_link:
                existing.html_link = ev.html_link
                changed = True
            if existing.creator_email != email:
                existing.creator_email = email
                changed = True
            if existing.creator_name != name:
                existing.creator_name = name
                changed = True
            if existing.attendees != attendees_json:
                existing.attendees = attendees_json
                changed = True

            if changed:
                existing.updated_at = now_utc
                session.add(existing)
                updated_count += 1
            else:
                skipped_count += 1

    await session.commit()
    logger.info(
        "Archived calendar '%s' [%s to %s]: scanned=%s inserted=%s updated=%s skipped=%s",
        calendar_id,
        start_date,
        end_date,
        len(fetch_res.events),
        inserted_count,
        updated_count,
        skipped_count,
    )
    return {
        "calendar_id": calendar_id,
        "calendar_summary": fetch_res.calendar_summary,
        "success": True,
        "start_date": str(start_date),
        "end_date": str(end_date),
        "scanned_count": len(fetch_res.events),
        "inserted_count": inserted_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
    }


async def archive_all_configured_calendars(
    session: AsyncSession,
    days_back: int = 30,
    days_forward: int = 30,
    notify_watchers: bool = True,
) -> list[dict[str, Any]]:
    """Scan and archive all configured company and remote calendars."""
    calendar_ids = []
    
    # Company absence calendar
    company_id = getattr(settings, "google_company_calendar_id", None) or "5ugj3n0qta0uhm3tmm6n9on268@group.calendar.google.com"
    if company_id:
        calendar_ids.append(company_id)

    # Remote working calendar
    remote_id = getattr(settings, "google_remote_calendar_id", None) or "c_cajtgsbnl1evhquj2j39gdq34s@group.calendar.google.com"
    if remote_id and remote_id not in calendar_ids:
        calendar_ids.append(remote_id)

    # Public holidays calendar
    holiday_id = getattr(settings, "google_calendar_holiday_id", None) or "en.bd#holiday@group.v.calendar.google.com"
    if holiday_id and holiday_id not in calendar_ids:
        calendar_ids.append(holiday_id)

    results = []
    for cid in calendar_ids:
        res = await archive_calendar_events(
            session=session,
            calendar_id=cid,
            days_back=days_back,
            days_forward=days_forward,
            notify_watchers=notify_watchers,
        )
        results.append(res)
    return results
