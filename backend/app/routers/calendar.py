import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, load_roles
from app.db.session import get_session
from app.models.calendar import (
    CalendarPreview,
    GoogleCalendarDayEvent,
    GoogleCalendarEventsResponse,
)
from app.models.employee import Employee, Role
from app.services.calendar import build_preview
from app.services.day_calc import MAX_RANGE_DAYS, DayCalcError, DayType
from app.services.google_calendar import fetch_events_safe
from app.services.google_calendar_rules import expand_events_by_day

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.get("/preview", response_model=CalendarPreview)
async def preview_calendar(
    start_date: datetime.date,
    end_date: datetime.date,
    day_type: DayType = DayType.FULL_DAY,
    employee_id: int | None = None,
    current: Employee = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CalendarPreview:
    if employee_id is not None and employee_id != current.id:
        if Role.ADMIN not in await load_roles(session, current.id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "You can only preview your own calendar.",
            )
        employee = await session.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Employee {employee_id} not found."
            )
    else:
        employee = current

    try:
        return await build_preview(
            session, employee, start_date, end_date, day_type
        )
    except DayCalcError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None


@router.get("/google-events", response_model=GoogleCalendarEventsResponse)
async def google_calendar_events(
    start_date: datetime.date,
    end_date: datetime.date,
    current: Employee = Depends(get_current_user),
) -> GoogleCalendarEventsResponse:
    del current
    if end_date < start_date:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"end_date ({end_date}) must not be before start_date ({start_date}).",
        )
    span = (end_date - start_date).days + 1
    if span > MAX_RANGE_DAYS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"The range is {span} days long; the maximum is {MAX_RANGE_DAYS}.",
        )

    result = await fetch_events_safe(start_date, end_date)
    if not result.enabled or result.error:
        return GoogleCalendarEventsResponse(
            enabled=result.enabled,
            calendar_summary=result.calendar_summary,
            events=[],
            error=result.error,
        )

    expanded = expand_events_by_day(result.events, start_date, end_date)
    return GoogleCalendarEventsResponse(
        enabled=True,
        calendar_summary=result.calendar_summary,
        events=[
            GoogleCalendarDayEvent(
                date=item.date,
                event_id=item.event_id,
                title=item.title,
                all_day=item.all_day,
                start_time=item.start_time,
                description=item.description,
                html_link=item.html_link,
            )
            for item in expanded
        ],
    )
