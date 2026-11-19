"""Read-only Google Calendar service-account client with TTL caching."""

import asyncio
import datetime
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import jwt

from app.core.config import settings
from app.services.google_calendar_rules import (
    CALENDAR_READONLY_SCOPE,
    GoogleCalendarRuleError,
    ParsedCalendarEvent,
    parse_google_events,
    validate_calendar_id,
)

logger = logging.getLogger(__name__)

_DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
_TOKEN_LIFETIME_SECONDS = 3000
_EVENTS_BASE_URL = "https://www.googleapis.com/calendar/v3/calendars"
_MAX_PAGES = 5

_lock = threading.Lock()
_token_cache: dict[tuple[str, str], tuple[str, float]] = {}
_events_cache: dict[tuple[str, str, str, str], tuple[str | None, list[ParsedCalendarEvent], float]] = {}


class GoogleCalendarError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class CalendarFetchResult:
    enabled: bool
    calendar_id: str | None
    calendar_summary: str | None
    events: list[ParsedCalendarEvent]
    error: str | None = None


def clear_caches() -> None:
    with _lock:
        _token_cache.clear()
        _events_cache.clear()


def _load_service_account_info() -> dict | None:
    raw_json = (settings.google_calendar_credentials_json or "").strip()
    if raw_json:
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise GoogleCalendarError(f"Invalid GOOGLE_CALENDAR_CREDENTIALS_JSON: {exc}", 500) from None
        if data.get("type") != "service_account" or not data.get("client_email") or not data.get("private_key"):
            raise GoogleCalendarError("Google credentials JSON is missing service account fields.", 500)
        return data

    path: Path | None = settings.google_calendar_credentials_path
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GoogleCalendarError(f"Failed to read Google Calendar credentials file: {exc}", 500) from None

    if data.get("type") != "service_account" or not data.get("client_email") or not data.get("private_key"):
        raise GoogleCalendarError("Credentials file is not a valid Google service account JSON.", 500)
    return data


def get_status() -> dict:
    """Return non-sensitive Google Calendar configuration metadata."""
    try:
        info = _load_service_account_info()
    except GoogleCalendarError as exc:
        return {
            "configured": False,
            "service_account_email": None,
            "default_calendar_id": (settings.google_calendar_id or "").strip() or None,
            "default_holiday_calendar_id": settings.google_calendar_holiday_id,
            "error": exc.message,
        }

    if info is None:
        return {
            "configured": False,
            "service_account_email": None,
            "default_calendar_id": (settings.google_calendar_id or "").strip() or None,
            "default_holiday_calendar_id": settings.google_calendar_holiday_id,
            "error": None,
        }

    return {
        "configured": True,
        "service_account_email": info["client_email"],
        "default_calendar_id": (settings.google_calendar_id or "").strip() or None,
        "default_holiday_calendar_id": settings.google_calendar_holiday_id,
        "error": None,
    }


def _exchange_token(info: dict, subject: str | None = None) -> str:
    client_email = info["client_email"]
    sub = (subject or settings.google_calendar_impersonate_email or "").strip()
    cache_key = (client_email, sub)
    now_mono = time.monotonic()

    with _lock:
        cached = _token_cache.get(cache_key)
        if cached and cached[1] > now_mono:
            return cached[0]

    now = int(time.time())
    token_uri = info.get("token_uri") or _DEFAULT_TOKEN_URI
    claims = {
        "iss": client_email,
        "scope": CALENDAR_READONLY_SCOPE,
        "aud": token_uri,
        "iat": now,
        "exp": now + _TOKEN_LIFETIME_SECONDS,
    }
    if sub:
        claims["sub"] = sub

    assertion = jwt.encode(claims, info["private_key"], algorithm="RS256")
    payload = urllib.parse.urlencode(
        {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        token_uri,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise GoogleCalendarError(
            f"Google OAuth token exchange failed ({exc.code}): {detail[:200]}",
            502,
        ) from None
    except urllib.error.URLError as exc:
        raise GoogleCalendarError(f"Could not reach Google OAuth endpoint: {exc.reason}", 502) from None

    access_token = body.get("access_token")
    if not access_token:
        raise GoogleCalendarError("Google OAuth response did not include an access_token.", 502)

    expires_in = int(body.get("expires_in") or 3600)
    with _lock:
        _token_cache[cache_key] = (access_token, now_mono + max(60, expires_in - 120))
    return access_token


def _time_bounds_rfc3339(
    start_date: datetime.date, end_date: datetime.date, tz_name: str
) -> tuple[str, str]:
    zone = ZoneInfo(tz_name)
    start_dt = datetime.datetime.combine(start_date, datetime.time.min, tzinfo=zone)
    end_dt = datetime.datetime.combine(
        end_date + datetime.timedelta(days=1), datetime.time.min, tzinfo=zone
    )
    return start_dt.isoformat(), end_dt.isoformat()


def _fetch_events_sync(
    calendar_id: str,
    start_date: datetime.date,
    end_date: datetime.date,
    tz_name: str,
) -> tuple[str | None, list[ParsedCalendarEvent]]:
    try:
        clean_id = validate_calendar_id(calendar_id)
    except GoogleCalendarRuleError as exc:
        raise GoogleCalendarError(str(exc), 400) from None

    info = _load_service_account_info()
    if info is None:
        raise GoogleCalendarError(
            "Google Calendar credentials are not configured on the backend.",
            400,
        )

    sub = (settings.google_calendar_impersonate_email or "").strip()
    cache_key = (clean_id, start_date.isoformat(), end_date.isoformat(), sub)
    ttl = max(0, int(settings.google_calendar_cache_ttl_seconds or 0))
    now_mono = time.monotonic()

    if ttl > 0:
        with _lock:
            cached = _events_cache.get(cache_key)
            if cached and cached[2] > now_mono:
                return cached[0], cached[1]

    token = _exchange_token(info, subject=sub or None)
    time_min, time_max = _time_bounds_rfc3339(start_date, end_date, tz_name)
    encoded_id = urllib.parse.quote(clean_id, safe="")

    summary: str | None = None
    raw_items: list[dict] = []
    page_token: str | None = None

    for _ in range(_MAX_PAGES):
        params = {
            "timeMin": time_min,
            "timeMax": time_max,
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "250",
        }
        if page_token:
            params["pageToken"] = page_token
        url = f"{_EVENTS_BASE_URL}/{encoded_id}/events?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")
            if exc.code == 404:
                raise GoogleCalendarError(
                    f"Google Calendar '{clean_id}' was not found or has not been shared with {info['client_email']}.",
                    404,
                ) from None
            if exc.code == 403:
                raise GoogleCalendarError(
                    f"Access denied to Google Calendar '{clean_id}'. Share it read-only with {info['client_email']}.",
                    403,
                ) from None
            raise GoogleCalendarError(
                f"Google Calendar API error ({exc.code}): {err_text[:200]}",
                502,
            ) from None
        except urllib.error.URLError as exc:
            raise GoogleCalendarError(
                f"Could not reach Google Calendar API: {exc.reason}",
                502,
            ) from None

        if summary is None:
            summary = data.get("summary")
        raw_items.extend(data.get("items") or [])
        page_token = data.get("nextPageToken")
        if not page_token:
            break

    parsed = parse_google_events(raw_items, tz_name=tz_name)
    if ttl > 0:
        with _lock:
            _events_cache[cache_key] = (summary, parsed, now_mono + ttl)
    return summary, parsed


async def fetch_events_strict(
    calendar_id: str,
    start_date: datetime.date,
    end_date: datetime.date,
) -> tuple[str | None, list[ParsedCalendarEvent]]:
    """Fetch read-only Google Calendar events and raise GoogleCalendarError on failure."""
    return await asyncio.to_thread(
        _fetch_events_sync,
        calendar_id,
        start_date,
        end_date,
        settings.org_timezone,
    )


async def fetch_events_safe(
    start_date: datetime.date,
    end_date: datetime.date,
    calendar_id: str | None = None,
) -> CalendarFetchResult:
    """Fetch read-only Google Calendar events for UI overlays, failing open on errors."""
    target_id = (calendar_id if calendar_id is not None else settings.google_calendar_id or "").strip()
    if not target_id:
        return CalendarFetchResult(
            enabled=False,
            calendar_id=None,
            calendar_summary=None,
            events=[],
        )

    try:
        info = _load_service_account_info()
    except GoogleCalendarError as exc:
        logger.warning("Google Calendar credentials error: %s", exc.message)
        return CalendarFetchResult(
            enabled=False,
            calendar_id=target_id,
            calendar_summary=None,
            events=[],
            error=exc.message,
        )

    if info is None:
        return CalendarFetchResult(
            enabled=False,
            calendar_id=target_id,
            calendar_summary=None,
            events=[],
        )

    try:
        summary, events = await fetch_events_strict(target_id, start_date, end_date)
    except GoogleCalendarError as exc:
        logger.warning("Google Calendar read failed for '%s': %s", target_id, exc.message)
        return CalendarFetchResult(
            enabled=True,
            calendar_id=target_id,
            calendar_summary=None,
            events=[],
            error=exc.message,
        )

    return CalendarFetchResult(
        enabled=True,
        calendar_id=target_id,
        calendar_summary=summary,
        events=events,
    )
