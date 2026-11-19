import datetime
from decimal import Decimal

from sqlmodel import Field, SQLModel

from app.services.day_calc import DayKind, DayType


class PreviewDay(SQLModel):
    date: datetime.date
    kind: DayKind
    optional_holidays: list[str] = Field(default_factory=list)


class CalendarPreview(SQLModel):
    start_date: datetime.date
    end_date: datetime.date
    day_type: DayType
    employee_id: int
    weekend_days: list[int]
    chargeable_days: Decimal
    days: list[PreviewDay]


class GoogleCalendarDayEvent(SQLModel):
    date: datetime.date
    event_id: str
    title: str
    all_day: bool
    start_time: str | None = None
    description: str | None = None
    html_link: str | None = None


class GoogleCalendarEventsResponse(SQLModel):
    enabled: bool
    calendar_summary: str | None = None
    events: list[GoogleCalendarDayEvent] = Field(default_factory=list)
    error: str | None = None
