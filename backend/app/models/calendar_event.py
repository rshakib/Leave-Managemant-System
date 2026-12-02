import datetime

from sqlalchemy import Column, Text
from sqlmodel import Field, SQLModel


class CalendarEventArchive(SQLModel, table=True):
    __tablename__ = "calendar_event_archives"

    id: int | None = Field(default=None, primary_key=True)
    calendar_id: str = Field(index=True, max_length=255)
    google_event_id: str = Field(unique=True, index=True, max_length=255)
    title: str = Field(max_length=500)
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    start_date: datetime.date = Field(index=True)
    end_date: datetime.date = Field(index=True)
    all_day: bool = Field(default=True)
    start_time: str | None = Field(default=None, max_length=50)
    creator_email: str | None = Field(default=None, max_length=255)
    creator_name: str | None = Field(default=None, max_length=255)
    attendees: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    html_link: str | None = Field(default=None, max_length=1000)
    created_at: datetime.datetime = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )
    updated_at: datetime.datetime = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )


class CalendarEventArchiveRead(SQLModel):
    id: int
    calendar_id: str
    google_event_id: str
    title: str
    description: str | None = None
    start_date: datetime.date
    end_date: datetime.date
    all_day: bool
    start_time: str | None = None
    creator_email: str | None = None
    creator_name: str | None = None
    attendees: str | None = None
    html_link: str | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime
