import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, load_roles, require_roles
from app.db.session import get_session
from app.models.calendar import (
    CalendarPreview,
    GoogleCalendarDayEvent,
    GoogleCalendarEventsResponse,
)
from app.models.employee import Employee, Role
from app.services.audit import record
from app.services.calendar import build_preview
from app.services.day_calc import MAX_RANGE_DAYS, DayCalcError, DayType
from app.services.google_calendar import fetch_events_safe
from app.services.google_calendar_rules import expand_events_by_day
from app.services.report_rules import ReportError, validate_filters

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


@router.post("/archive/sync")
async def trigger_calendar_archive_sync(
    calendar_id: str | None = None,
    days_back: int = 30,
    days_forward: int = 30,
    current: Employee = Depends(require_roles(Role.ADMIN)),
    session: AsyncSession = Depends(get_session),
):
    """Trigger archiving of Google Calendar events into database (Admin only)."""
    del current
    from app.services.calendar_archive import (
        archive_all_configured_calendars,
        archive_calendar_events,
    )

    if calendar_id:
        return [
            await archive_calendar_events(
                session=session,
                calendar_id=calendar_id,
                days_back=days_back,
                days_forward=days_forward,
                notify_watchers=True,
            )
        ]
    return await archive_all_configured_calendars(
        session=session,
        days_back=days_back,
        days_forward=days_forward,
        notify_watchers=True,
    )


@router.get("/archive/summary")
async def get_calendar_archive_summary(
    current: Employee = Depends(require_roles(Role.ADMIN)),
    session: AsyncSession = Depends(get_session),
):
    """Return count summary per calendar and total archived events (Admin only)."""
    del current
    from sqlalchemy import func, select
    from app.models.calendar_event import CalendarEventArchive
    from app.services.calendar_archive_report import calendar_name_map

    total_count = (
        await session.execute(select(func.count(CalendarEventArchive.id)))
    ).scalar_one()

    # Per calendar counts
    cal_counts = (
        await session.execute(
            select(CalendarEventArchive.calendar_id, func.count(CalendarEventArchive.id))
            .group_by(CalendarEventArchive.calendar_id)
        )
    ).all()

    # Latest sync timestamp (updated_at captures both new inserts and updates)
    latest_at = (
        await session.execute(select(func.max(CalendarEventArchive.updated_at)))
    ).scalar_one()

    name_map = calendar_name_map()

    calendars_info = []
    found_cids = set()
    for cid, count in cal_counts:
        found_cids.add(cid)
        calendars_info.append({
            "calendar_id": cid,
            "name": name_map.get(cid, cid),
            "count": count,
        })

    # Include known configured calendars even if count is 0
    for known_id, friendly_name in name_map.items():
        if known_id and known_id not in found_cids:
            calendars_info.append({
                "calendar_id": known_id,
                "name": friendly_name,
                "count": 0,
            })

    return {
        "total_count": total_count,
        "calendars": calendars_info,
        "latest_at": latest_at,
    }


@router.get("/archive/events")
async def list_archived_calendar_events(
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    current: Employee = Depends(require_roles(Role.ADMIN)),
    session: AsyncSession = Depends(get_session),
):
    """List archived calendar events from local database with filtering and pagination (Admin only)."""
    del current
    from sqlalchemy import func, select
    from app.models.calendar_event import CalendarEventArchive
    from app.services.calendar_archive_report import build_archive_conditions

    conditions = build_archive_conditions(calendar_id, start_date, end_date, q)
    stmt = select(CalendarEventArchive)
    count_stmt = select(func.count(CalendarEventArchive.id))
    for cond in conditions:
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total_filtered = (await session.execute(count_stmt)).scalar_one()

    stmt = (
        stmt.order_by(CalendarEventArchive.start_date.desc(), CalendarEventArchive.id.desc())
        .offset(offset)
        .limit(min(max(limit, 1), 500))
    )
    rows = (await session.scalars(stmt)).all()

    return {
        "total": total_filtered,
        "items": rows,
        "limit": limit,
        "offset": offset,
    }


@router.get("/archive/report-preview")
async def preview_archived_calendar_report(
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
    current: Employee = Depends(require_roles(Role.ADMIN)),
    session: AsyncSession = Depends(get_session),
):
    """Return structured KPIs, department rollup, and tables for report preview / printing (Admin only)."""
    del current
    from app.services.calendar_archive_report import generate_calendar_archive_report_data

    validate_filters(date_from=start_date, date_to=end_date)
    return await generate_calendar_archive_report_data(
        session=session,
        calendar_id=calendar_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
    )


@router.get("/archive/export")
async def export_archived_calendar_events(
    layout: str = "events",
    format: str = "xlsx",
    calendar_id: str | None = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    q: str | None = None,
    current: Employee = Depends(require_roles(Role.ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Export filtered archived calendar events as a styled XLSX workbook or CSV (Admin only)."""
    from app.services.calendar_archive_report import (
        VALID_FORMATS,
        calendar_report_filename,
        count_filtered_archive_events,
        generate_calendar_archive_csv,
        generate_calendar_archive_xlsx,
    )

    validate_filters(date_from=start_date, date_to=end_date)
    fmt = (format or "xlsx").strip().lower()
    if fmt not in VALID_FORMATS:
        raise ReportError(
            f"Unsupported export format '{format}'. Choose 'xlsx' or 'csv'.",
            400,
        )

    event_total = await count_filtered_archive_events(
        session=session,
        calendar_id=calendar_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
    )
    if event_total > settings.export_max_rows:
        raise ReportError(
            f"This report covers {event_total} events, exceeding the "
            f"{settings.export_max_rows}-row export limit. Please narrow the filters.",
            400,
        )

    if fmt == "xlsx":
        payload, row_count = await generate_calendar_archive_xlsx(
            session=session,
            layout=layout,
            calendar_id=calendar_id,
            start_date=start_date,
            end_date=end_date,
            q=q,
        )
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        payload, row_count = await generate_calendar_archive_csv(
            session=session,
            layout=layout,
            calendar_id=calendar_id,
            start_date=start_date,
            end_date=end_date,
            q=q,
        )
        media_type = "text/csv; charset=utf-8"

    if row_count > settings.export_max_rows:
        raise ReportError(
            f"This report expands to {row_count} rows, exceeding the "
            f"{settings.export_max_rows}-row export limit. Please narrow the filters.",
            400,
        )

    await record(
        session,
        current.id,
        "report",
        None,
        "REPORT_EXPORT",
        new={
            "report": f"calendar_archive_{layout}_{fmt}",
            "filters": {
                "calendar_id": calendar_id,
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
                "q": q,
            },
            "row_count": row_count,
            "source": f"{fmt.upper()} export of archived calendar events report",
        },
    )
    await session.commit()

    filename = calendar_report_filename(layout, start_date, end_date, datetime.date.today(), fmt=fmt)
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
