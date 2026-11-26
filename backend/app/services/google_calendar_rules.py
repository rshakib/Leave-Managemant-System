"""Pure parsing, expansion, and holiday-mapping rules for Google Calendar events."""

import datetime
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

CALENDAR_READONLY_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
DEFAULT_HOLIDAY_CALENDAR_ID = "en.bd#holiday@group.v.calendar.google.com"
MAX_TITLE_LENGTH = 150
MAX_CALENDAR_ID_LENGTH = 255
_NOISY_GOOGLE_HINT = re.compile(
    r"\s*To hide observances, go to Google Calendar Settings[^\n]*",
    re.IGNORECASE,
)


class GoogleCalendarRuleError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedCalendarEvent:
    event_id: str
    title: str
    start_date: datetime.date
    end_date: datetime.date
    all_day: bool
    start_time: str | None = None
    description: str | None = None
    html_link: str | None = None
    creator_email: str | None = None
    creator_name: str | None = None
    attendees: tuple[dict, ...] = ()


@dataclass(frozen=True)
class ExpandedDayEvent:
    date: datetime.date
    event_id: str
    title: str
    all_day: bool
    start_time: str | None = None
    description: str | None = None
    html_link: str | None = None


@dataclass(frozen=True)
class HolidayCandidate:
    date: datetime.date
    title: str
    type: str
    already_exists: bool
    existing_title: str | None = None
    duplicate_in_batch: bool = False
    selected_by_default: bool = True
    description: str | None = None


def validate_calendar_id(calendar_id: str | None) -> str:
    cleaned = (calendar_id or "").strip()
    if not cleaned:
        raise GoogleCalendarRuleError("Calendar ID is required.")
    if len(cleaned) > MAX_CALENDAR_ID_LENGTH:
        raise GoogleCalendarRuleError(
            f"Calendar ID must be at most {MAX_CALENDAR_ID_LENGTH} characters."
        )
    if any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        raise GoogleCalendarRuleError("Calendar ID cannot contain spaces or control characters.")
    return cleaned


def _clean_title(summary: str | None) -> str:
    cleaned = " ".join((summary or "").split()).strip()
    if not cleaned:
        return "Untitled event"
    if len(cleaned) > MAX_TITLE_LENGTH:
        return cleaned[: MAX_TITLE_LENGTH - 1].rstrip() + "…"
    return cleaned


def _clean_description(description: str | None) -> str | None:
    if not description:
        return None
    stripped = _NOISY_GOOGLE_HINT.sub("", description).strip()
    compact = " ".join(stripped.split())
    if not compact:
        return None
    return compact[:240]


def _parse_iso_datetime(value: str, tz_name: str) -> datetime.datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(ZoneInfo(tz_name))


def parse_google_event(raw: dict, tz_name: str = "UTC") -> ParsedCalendarEvent | None:
    """Parse one Google Calendar API event resource into an inclusive local-date record."""
    if not isinstance(raw, dict):
        return None
    if raw.get("status") == "cancelled":
        return None

    start = raw.get("start") or {}
    end = raw.get("end") or {}
    if not isinstance(start, dict) or not isinstance(end, dict):
        return None

    title = _clean_title(raw.get("summary"))
    description = _clean_description(raw.get("description"))
    event_id = str(raw.get("id") or f"{title}:{start}")
    html_link = raw.get("htmlLink") if isinstance(raw.get("htmlLink"), str) else None

    creator_data = raw.get("creator") or {}
    organizer_data = raw.get("organizer") or {}

    creator_email = (
        (creator_data.get("email") or "").strip()
        or (organizer_data.get("email") or "").strip()
        or None
    )
    # Only take creator's actual personal displayName, not the generic calendar organizer name
    creator_name = (creator_data.get("displayName") or "").strip() or None

    attendees_list = []
    for att in (raw.get("attendees") or []):
        if not isinstance(att, dict):
            continue
        att_email = (att.get("email") or "").strip()
        att_name = (att.get("displayName") or "").strip() or None
        if att_email:
            attendees_list.append({"email": att_email, "name": att_name})
    attendees_tuple = tuple(attendees_list)

    if "date" in start and start["date"]:
        start_date = datetime.date.fromisoformat(str(start["date"])[:10])
        if end.get("date"):
            # Google Calendar all-day end dates are exclusive.
            end_date = datetime.date.fromisoformat(str(end["date"])[:10]) - datetime.timedelta(days=1)
        else:
            end_date = start_date
        if end_date < start_date:
            end_date = start_date
        return ParsedCalendarEvent(
            event_id=event_id,
            title=title,
            start_date=start_date,
            end_date=end_date,
            all_day=True,
            start_time=None,
            description=description,
            html_link=html_link,
            creator_email=creator_email,
            creator_name=creator_name,
            attendees=attendees_tuple,
        )

    if "dateTime" in start and start["dateTime"]:
        local_start = _parse_iso_datetime(str(start["dateTime"]), tz_name)
        start_date = local_start.date()
        start_time = local_start.strftime("%H:%M")

        if end.get("dateTime"):
            local_end = _parse_iso_datetime(str(end["dateTime"]), tz_name)
            if local_end > local_start and local_end.time() == datetime.time(0, 0):
                end_date = (local_end - datetime.timedelta(seconds=1)).date()
            else:
                end_date = local_end.date()
        else:
            end_date = start_date
        if end_date < start_date:
            end_date = start_date

        return ParsedCalendarEvent(
            event_id=event_id,
            title=title,
            start_date=start_date,
            end_date=end_date,
            all_day=False,
            start_time=start_time,
            description=description,
            html_link=html_link,
            creator_email=creator_email,
            creator_name=creator_name,
            attendees=attendees_tuple,
        )

    return None


def parse_google_events(items: list[dict], tz_name: str = "UTC") -> list[ParsedCalendarEvent]:
    parsed: list[ParsedCalendarEvent] = []
    for raw in items:
        item = parse_google_event(raw, tz_name=tz_name)
        if item is not None:
            parsed.append(item)
    return parsed


def expand_events_by_day(
    events: list[ParsedCalendarEvent],
    window_start: datetime.date,
    window_end: datetime.date,
) -> list[ExpandedDayEvent]:
    """Expand multi-day events into daily occurrences clipped to [window_start, window_end]."""
    out: list[ExpandedDayEvent] = []
    seen: set[tuple[datetime.date, str, str]] = set()
    for event in events:
        cur = max(event.start_date, window_start)
        last = min(event.end_date, window_end)
        while cur <= last:
            dedupe = (cur, event.event_id, event.title)
            if dedupe not in seen:
                seen.add(dedupe)
                out.append(
                    ExpandedDayEvent(
                        date=cur,
                        event_id=event.event_id,
                        title=event.title,
                        all_day=event.all_day,
                        start_time=event.start_time if cur == event.start_date else None,
                        description=event.description,
                        html_link=event.html_link,
                    )
                )
            cur += datetime.timedelta(days=1)

    out.sort(key=lambda item: (item.date, not item.all_day, item.start_time or "", item.title))
    return out


def suggest_holiday_type(
    title: str,
    description: str | None,
    default_type: str = "PUBLIC",
) -> str:
    """Classify Google Calendar holiday events into PUBLIC, COMPANY, or OPTIONAL."""
    desc = (description or "").lower()
    lowered_title = title.lower()
    if "public holiday" in desc:
        return "PUBLIC"
    if "observance" in desc or "optional" in desc or "restricted" in desc or "(optional)" in lowered_title:
        return "OPTIONAL"
    return default_type


def build_holiday_candidates(
    events: list[ParsedCalendarEvent],
    existing_by_date: dict[datetime.date, str],
    year_start: datetime.date,
    year_end: datetime.date,
    default_type: str = "PUBLIC",
) -> list[HolidayCandidate]:
    """Convert parsed Google Calendar events into reviewable holiday import candidates."""
    expanded = expand_events_by_day(events, year_start, year_end)
    seen_new_dates: set[datetime.date] = set()
    candidates: list[HolidayCandidate] = []

    for item in expanded:
        holiday_type = suggest_holiday_type(item.title, item.description, default_type=default_type)
        existing_title = existing_by_date.get(item.date)
        already_exists = existing_title is not None
        duplicate_in_batch = not already_exists and item.date in seen_new_dates
        if not already_exists and not duplicate_in_batch:
            seen_new_dates.add(item.date)

        selected_by_default = (
            not already_exists
            and not duplicate_in_batch
            and holiday_type != "OPTIONAL"
        )
        candidates.append(
            HolidayCandidate(
                date=item.date,
                title=item.title,
                type=holiday_type,
                already_exists=already_exists,
                existing_title=existing_title,
                duplicate_in_batch=duplicate_in_batch,
                selected_by_default=selected_by_default,
                description=item.description,
            )
        )

    return candidates
