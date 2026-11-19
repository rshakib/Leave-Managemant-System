import datetime
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app.core.config import settings
from app.models.holiday import (
    GoogleHolidayImportItem,
    GoogleHolidayImportRequest,
    Holiday,
    HolidayType,
)
from app.models.leave_year import LeaveYear
from app.routers.calendar import google_calendar_events
from app.routers.holidays import import_google_holidays, preview_google_holidays
from app.services import google_calendar
from app.services.google_calendar_rules import (
    CALENDAR_READONLY_SCOPE,
    GoogleCalendarRuleError,
    build_holiday_candidates,
    expand_events_by_day,
    parse_google_event,
    suggest_holiday_type,
    validate_calendar_id,
)


def _generate_test_sa_json(client_email: str = "bot@example.iam.gserviceaccount.com") -> dict:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return {
        "type": "service_account",
        "project_id": "test-project",
        "private_key_id": "key-1",
        "private_key": pem,
        "client_email": client_email,
        "client_id": "1234567890",
        "token_uri": "https://oauth2.googleapis.com/token",
    }


def test_parse_all_day_single_and_multiday():
    single = parse_google_event(
        {
            "id": "ev-1",
            "summary": "Language Martyrs' Day",
            "start": {"date": "2026-02-21"},
            "end": {"date": "2026-02-22"},
            "description": "Public holiday",
        }
    )
    assert single is not None
    assert single.start_date == datetime.date(2026, 2, 21)
    assert single.end_date == datetime.date(2026, 2, 21)
    assert single.all_day is True
    assert single.start_time is None

    multi = parse_google_event(
        {
            "id": "ev-2",
            "summary": "Eid Break",
            "start": {"date": "2026-03-20"},
            "end": {"date": "2026-03-23"},
        }
    )
    assert multi is not None
    assert multi.start_date == datetime.date(2026, 3, 20)
    assert multi.end_date == datetime.date(2026, 3, 22)


def test_parse_timed_event_respects_org_timezone():
    ev = parse_google_event(
        {
            "id": "ev-tz",
            "summary": "Late Deployment",
            "start": {"dateTime": "2026-05-01T20:00:00Z"},
            "end": {"dateTime": "2026-05-01T21:30:00Z"},
        },
        tz_name="Asia/Dhaka",
    )
    assert ev is not None
    assert ev.all_day is False
    assert ev.start_date == datetime.date(2026, 5, 2)
    assert ev.end_date == datetime.date(2026, 5, 2)
    assert ev.start_time == "02:00"


def test_parse_skips_cancelled_and_cleans_description():
    assert parse_google_event({"id": "x", "status": "cancelled"}) is None
    ev = parse_google_event(
        {
            "id": "ev-obs",
            "summary": "  Maghi   Purnima  ",
            "start": {"date": "2026-02-01"},
            "end": {"date": "2026-02-02"},
            "description": "Observance\nTo hide observances, go to Google Calendar Settings > Holidays",
        }
    )
    assert ev is not None
    assert ev.title == "Maghi Purnima"
    assert ev.description == "Observance"


def test_expand_and_build_holiday_candidates():
    events = [
        parse_google_event(
            {
                "id": "pub-1",
                "summary": "Victory Day",
                "start": {"date": "2026-12-16"},
                "end": {"date": "2026-12-17"},
                "description": "Public holiday",
            }
        ),
        parse_google_event(
            {
                "id": "obs-1",
                "summary": "Observance Event",
                "start": {"date": "2026-02-14"},
                "end": {"date": "2026-02-15"},
                "description": "Observance",
            }
        ),
        parse_google_event(
            {
                "id": "dup-1",
                "summary": "Already Exists",
                "start": {"date": "2026-02-21"},
                "end": {"date": "2026-02-22"},
                "description": "Public holiday",
            }
        ),
        parse_google_event(
            {
                "id": "same-a",
                "summary": "Eid-ul-Fitr",
                "start": {"date": "2026-03-20"},
                "end": {"date": "2026-03-21"},
                "description": "Public holiday",
            }
        ),
        parse_google_event(
            {
                "id": "same-b",
                "summary": "Spring Festival",
                "start": {"date": "2026-03-20"},
                "end": {"date": "2026-03-21"},
                "description": "Public holiday",
            }
        ),
    ]
    assert suggest_holiday_type("X", "Public holiday") == "PUBLIC"
    assert suggest_holiday_type("Y", "Observance") == "OPTIONAL"

    expanded = expand_events_by_day(
        events, datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)
    )
    assert len(expanded) == 5

    candidates = build_holiday_candidates(
        events,
        existing_by_date={datetime.date(2026, 2, 21): "Language Day"},
        year_start=datetime.date(2026, 1, 1),
        year_end=datetime.date(2026, 12, 31),
    )
    by_title = {c.title: c for c in candidates}
    assert by_title["Victory Day"].selected_by_default is True
    assert by_title["Observance Event"].type == "OPTIONAL"
    assert by_title["Observance Event"].selected_by_default is False
    assert by_title["Already Exists"].already_exists is True
    assert by_title["Already Exists"].selected_by_default is False
    assert by_title["Eid-ul-Fitr"].duplicate_in_batch is False
    assert by_title["Eid-ul-Fitr"].selected_by_default is True
    assert by_title["Spring Festival"].duplicate_in_batch is True
    assert by_title["Spring Festival"].selected_by_default is False


def test_validate_calendar_id():
    assert validate_calendar_id(" en.bd#holiday@group.v.calendar.google.com ") == "en.bd#holiday@group.v.calendar.google.com"
    with pytest.raises(GoogleCalendarRuleError):
        validate_calendar_id("")
    with pytest.raises(GoogleCalendarRuleError):
        validate_calendar_id("bad calendar id")


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.mark.anyio
async def test_google_calendar_client_strictly_readonly_and_fail_open(tmp_path, monkeypatch):
    sa_file = tmp_path / "sa.json"
    sa = _generate_test_sa_json()
    sa_file.write_text(json.dumps(sa), encoding="utf-8")

    google_calendar.clear_caches()
    monkeypatch.setattr(settings, "google_calendar_credentials_json", "")
    monkeypatch.setattr(settings, "google_calendar_credentials_file", str(sa_file))
    monkeypatch.setattr(settings, "google_calendar_id", "team@example.com")
    monkeypatch.setattr(settings, "google_calendar_impersonate_email", "")

    status_info = google_calendar.get_status()
    assert status_info["configured"] is True
    assert status_info["service_account_email"] == sa["client_email"]
    assert "private_key" not in status_info

    seen_scopes: list[str] = []

    def fake_urlopen(req, timeout=15):
        if req.full_url == sa["token_uri"]:
            params = parse_qs(req.data.decode("utf-8"))
            claims = jwt.decode(
                params["assertion"][0],
                options={"verify_signature": False},
            )
            seen_scopes.append(claims["scope"])
            return _FakeHTTPResponse({"access_token": "tok-1", "expires_in": 3600})
        assert req.get_method() == "GET"
        assert req.headers["Authorization"] == "Bearer tok-1"
        return _FakeHTTPResponse(
            {
                "summary": "SOLshare Team",
                "items": [
                    {
                        "id": "e1",
                        "summary": "All Hands",
                        "start": {"dateTime": "2026-11-12T04:00:00Z"},
                        "end": {"dateTime": "2026-11-12T05:00:00Z"},
                    }
                ],
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    res = await google_calendar.fetch_events_safe(
        datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)
    )
    assert res.enabled is True
    assert res.calendar_summary == "SOLshare Team"
    assert len(res.events) == 1
    assert res.events[0].title == "All Hands"
    assert seen_scopes == [CALENDAR_READONLY_SCOPE]

    # When calendar ID is unset, fetch_events_safe fails closed-to-empty gracefully.
    monkeypatch.setattr(settings, "google_calendar_id", "")
    empty_res = await google_calendar.fetch_events_safe(
        datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)
    )
    assert empty_res.enabled is False
    assert empty_res.events == []


@pytest.mark.anyio
async def test_google_calendar_events_router_validates_and_expands(monkeypatch):
    user = SimpleNamespace(id=1)
    with pytest.raises(HTTPException) as exc:
        await google_calendar_events(
            start_date=datetime.date(2026, 11, 10),
            end_date=datetime.date(2026, 11, 1),
            current=user,
        )
    assert exc.value.status_code == 400

    parsed = parse_google_event(
        {
            "id": "ev-router-1",
            "summary": "Retreat",
            "start": {"date": "2026-11-10"},
            "end": {"date": "2026-11-12"},
        }
    )

    async def fake_safe(start_date, end_date, calendar_id=None):
        return google_calendar.CalendarFetchResult(
            enabled=True,
            calendar_id="team@example.com",
            calendar_summary="SOLshare Events",
            events=[parsed],
        )

    monkeypatch.setattr("app.routers.calendar.fetch_events_safe", fake_safe)
    resp = await google_calendar_events(
        start_date=datetime.date(2026, 11, 1),
        end_date=datetime.date(2026, 11, 30),
        current=user,
    )
    assert resp.enabled is True
    assert resp.calendar_summary == "SOLshare Events"
    assert [ev.date for ev in resp.events] == [
        datetime.date(2026, 11, 10),
        datetime.date(2026, 11, 11),
    ]


@pytest.mark.anyio
async def test_google_holiday_preview_and_import_routers(monkeypatch):
    year = LeaveYear(
        id=2,
        name="2026",
        start_date=datetime.date(2026, 1, 1),
        end_date=datetime.date(2026, 12, 31),
        is_active=True,
        is_closed=False,
    )
    existing_row = Holiday(
        id=10,
        leave_year_id=2,
        date=datetime.date(2026, 2, 21),
        title="Language Day",
        type=HolidayType.PUBLIC,
    )

    class _ScalarsResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSession:
        def __init__(self, scalar_rows):
            self._scalar_rows = scalar_rows
            self.added = []
            self.committed = False

        async def get(self, model, pk):
            if model is LeaveYear and pk == 2:
                return year
            return None

        async def scalars(self, stmt):
            return _ScalarsResult(self._scalar_rows)

        def add_all(self, rows):
            for idx, r in enumerate(rows, start=100):
                if r.id is None:
                    r.id = idx
            self.added.extend(rows)

        async def flush(self):
            return None

        async def commit(self):
            self.committed = True

    async def fake_strict(calendar_id, start_date, end_date):
        return (
            "Holidays in Bangladesh",
            [
                parse_google_event(
                    {
                        "id": "h1",
                        "summary": "Language Martyrs' Day",
                        "start": {"date": "2026-02-21"},
                        "end": {"date": "2026-02-22"},
                        "description": "Public holiday",
                    }
                ),
                parse_google_event(
                    {
                        "id": "h2",
                        "summary": "Victory Day",
                        "start": {"date": "2026-12-16"},
                        "end": {"date": "2026-12-17"},
                        "description": "Public holiday",
                    }
                ),
            ],
        )

    monkeypatch.setattr("app.routers.holidays.fetch_events_strict", fake_strict)
    monkeypatch.setattr(
        "app.routers.holidays.get_status",
        lambda: {
            "configured": True,
            "service_account_email": "bot@example.iam.gserviceaccount.com",
            "default_holiday_calendar_id": "en.bd#holiday@group.v.calendar.google.com",
            "error": None,
        },
    )

    preview = await preview_google_holidays(
        leave_year_id=2,
        calendar_id="en.bd#holiday@group.v.calendar.google.com",
        session=FakeSession([existing_row]),
    )
    assert preview.calendar_summary == "Holidays in Bangladesh"
    assert preview.items[0].already_exists is True
    assert preview.items[1].already_exists is False
    assert preview.items[1].selected_by_default is True

    recorded_audits = []

    async def fake_record(session, actor_id, entity_type, entity_id, action, **kwargs):
        recorded_audits.append((actor_id, entity_type, action, kwargs))

    monkeypatch.setattr("app.routers.holidays.record", fake_record)
    import_session = FakeSession([datetime.date(2026, 2, 21)])
    actor = SimpleNamespace(id=99)

    result = await import_google_holidays(
        payload=GoogleHolidayImportRequest(
            leave_year_id=2,
            calendar_id="en.bd#holiday@group.v.calendar.google.com",
            items=[
                GoogleHolidayImportItem(
                    date=datetime.date(2026, 2, 21),
                    title="Language Martyrs' Day",
                    type=HolidayType.PUBLIC,
                ),
                GoogleHolidayImportItem(
                    date=datetime.date(2026, 12, 16),
                    title="Victory Day",
                    type=HolidayType.PUBLIC,
                ),
                GoogleHolidayImportItem(
                    date=datetime.date(2026, 12, 16),
                    title="Duplicate Same Date",
                    type=HolidayType.COMPANY,
                ),
            ],
        ),
        session=import_session,
        actor=actor,
    )
    assert result.created == 1
    assert result.skipped == 2
    assert import_session.committed is True
    assert len(import_session.added) == 1
    assert import_session.added[0].title == "Victory Day"
    assert recorded_audits[0][:3] == (99, "holiday", "IMPORT")

