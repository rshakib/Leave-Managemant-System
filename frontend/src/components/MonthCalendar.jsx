import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Form, Spinner } from 'react-bootstrap'

import api, { errorMessage } from '../api/client'
import Icon from './Icon.jsx'
import { useAutoRefresh } from '../hooks/useAutoRefresh.js'

// A full month at a glance: weekends, holidays and the chargeable days, for the
// signed-in employee. Sunday = 0 … Saturday = 6, matching the API.

const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
]
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function iso(date) {
  return date.toISOString().slice(0, 10)
}

function monthInfo(year, month) {
  const first = new Date(Date.UTC(year, month - 1, 1))
  const last = new Date(Date.UTC(year, month, 0))
  return {
    start: iso(first),
    end: iso(last),
    firstWeekday: first.getUTCDay(),
    daysInMonth: last.getUTCDate(),
  }
}

export default function MonthCalendar() {
  const [todayIso] = useState(() => iso(new Date()))
  const [cursor, setCursor] = useState(() => {
    const now = new Date()
    return { year: now.getFullYear(), month: now.getMonth() + 1 }
  })
  const [month, setMonth] = useState(null)
  const [byDate, setByDate] = useState({})
  const [holidayTitles, setHolidayTitles] = useState({})
  const [myLeave, setMyLeave] = useState({})
  const [gcal, setGcal] = useState({ enabled: false, calendarSummary: '', events: [] })
  const [gcalByDate, setGcalByDate] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  useAutoRefresh(() => setReloadKey((key) => key + 1))

  const load = useCallback(async () => {
    const bounds = monthInfo(cursor.year, cursor.month)
    try {
      const [preview, holidays, mine, googleRes] = await Promise.all([
        api.get('/calendar/preview', {
          params: {
            start_date: bounds.start,
            end_date: bounds.end,
            day_type: 'FULL_DAY',
          },
        }),
        api.get('/holidays', { params: { leave_year_id: undefined } }),
        api.get('/leave-requests/me', { params: { limit: 100 } }),
        api
          .get('/calendar/google-events', {
            params: { start_date: bounds.start, end_date: bounds.end },
          })
          .catch(() => ({ data: { enabled: false, calendar_summary: null, events: [] } })),
      ])

      const index = {}
      preview.data.days.forEach((day) => {
        index[day.date] = day
      })

      const titles = {}
      holidays.data.forEach((row) => {
        titles[row.date] = [...(titles[row.date] ?? []), row]
      })

      const gcalData = googleRes?.data ?? { enabled: false, events: [] }
      const gcalIndex = {}
      ;(gcalData.events ?? []).forEach((ev) => {
        gcalIndex[ev.date] = [...(gcalIndex[ev.date] ?? []), ev]
      })

      const leaveIndex = {}
      mine.data.forEach((row) => {
        if (row.status !== 'PENDING' && row.status !== 'APPROVED') return
        if (row.end_date < bounds.start || row.start_date > bounds.end) return
        const cursor = new Date(`${row.start_date}T00:00:00Z`)
        const last = new Date(`${row.end_date}T00:00:00Z`)
        while (cursor <= last) {
          const key = iso(cursor)
          if (index[key]?.kind === 'WORKING') {
            leaveIndex[key] = {
              status: row.status,
              label: row.leave_type_name ?? row.leave_type_code ?? 'Leave',
            }
          }
          cursor.setUTCDate(cursor.getUTCDate() + 1)
        }
      })

      setMonth({ ...bounds, summary: preview.data })
      setMyLeave(leaveIndex)
      setByDate(index)
      setHolidayTitles(titles)
      setGcal({
        enabled: Boolean(gcalData.enabled),
        calendarSummary: gcalData.calendar_summary || '',
        events: gcalData.events ?? [],
      })
      setGcalByDate(gcalIndex)
      setError('')
    } catch (err) {
      setError(errorMessage(err, 'Could not load the calendar.'))
    } finally {
      setLoading(false)
    }
  }, [cursor.year, cursor.month])

  useEffect(() => {
    load()
  }, [load, reloadKey])

  const shift = (delta) => {
    setCursor((current) => {
      const next = new Date(Date.UTC(current.year, current.month - 1 + delta, 1))
      return { year: next.getUTCFullYear(), month: next.getUTCMonth() + 1 }
    })
  }

  const thisYear = cursor.year
  const years = [thisYear - 1, thisYear, thisYear + 1, thisYear + 2]

  const cells = []
  if (month) {
    for (let blank = 0; blank < month.firstWeekday; blank += 1) {
      cells.push(null)
    }
    for (let day = 1; day <= month.daysInMonth; day += 1) {
      cells.push(day)
    }
    while (cells.length % 7 !== 0) {
      cells.push(null)
    }
  }

  const [currentYear, currentMonth] = todayIso.split('-').map(Number)
  const isCurrentMonth =
    cursor.year === currentYear && cursor.month === currentMonth

  const isoForDay = (day) =>
    month ? iso(new Date(Date.UTC(cursor.year, cursor.month - 1, day))) : ''

  const weekendSet = new Set(month?.summary?.weekend_days ?? [])

  const myLeaveCounts = Object.values(myLeave).reduce(
    (acc, row) => ({ ...acc, [row.status]: (acc[row.status] ?? 0) + 1 }),
    { APPROVED: 0, PENDING: 0 },
  )

  const counts = { WORKING: 0, WEEKEND: 0, HOLIDAY: 0 }
  Object.values(byDate).forEach((entry) => {
    counts[entry.kind] = (counts[entry.kind] ?? 0) + 1
  })

  return (
    <Card className="h-100 border-0 shadow-sm">
      <Card.Header className="bg-white py-3 d-flex flex-wrap justify-content-between align-items-center gap-2 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <span
            className="rounded-2 d-inline-flex align-items-center justify-content-center"
            style={{ width: 28, height: 28, backgroundColor: '#fff7ed', color: '#f79020' }}
          >
            <Icon name="calendar" size={16} />
          </span>
          <span className="fw-bold text-dark">Calendar</span>
        </div>
        <div className="d-flex align-items-center gap-1 flex-wrap">
          {!isCurrentMonth && (
            <Button
              size="sm"
              variant="outline-primary"
              className="me-1 fw-medium"
              onClick={() => setCursor({ year: currentYear, month: currentMonth })}
            >
              Today
            </Button>
          )}
          <Button
            size="sm"
            variant="outline-secondary"
            onClick={() => shift(-1)}
            aria-label="Previous month"
          >
            ‹
          </Button>
          <Form.Select
            size="sm"
            aria-label="Month"
            style={{ width: 130 }}
            value={cursor.month}
            onChange={(event) =>
              setCursor({ ...cursor, month: Number(event.target.value) })
            }
          >
            {MONTHS.map((label, index) => (
              <option key={label} value={index + 1}>
                {label}
              </option>
            ))}
          </Form.Select>
          <Form.Select
            size="sm"
            aria-label="Year"
            style={{ width: 96 }}
            value={cursor.year}
            onChange={(event) =>
              setCursor({ ...cursor, year: Number(event.target.value) })
            }
          >
            {years.map((year) => (
              <option key={year} value={year}>
                {year}
              </option>
            ))}
          </Form.Select>
          <Button
            size="sm"
            variant="outline-secondary"
            onClick={() => shift(1)}
            aria-label="Next month"
          >
            ›
          </Button>
        </div>
      </Card.Header>

      <Card.Body>
        {error && <Alert variant="danger">{error}</Alert>}

        {loading && !month ? (
          <div className="text-center py-4">
            <Spinner animation="border" role="status" />
          </div>
        ) : (
          <>
            <div className="lms-month__legend mb-2">
              <span>
                <span className="lms-month__dot is-working" />
                Working {counts.WORKING}
              </span>
              <span>
                <span className="lms-month__dot is-weekend" />
                Weekend {counts.WEEKEND}
              </span>
              <span>
                <span className="lms-month__dot is-holiday" />
                Holiday {counts.HOLIDAY}
              </span>
              <span>
                <span className="lms-month__dot is-approved" />
                My leave {myLeaveCounts.APPROVED}
              </span>
              <span>
                <span className="lms-month__dot is-pending" />
                Pending {myLeaveCounts.PENDING}
              </span>
              {gcal.enabled && (
                <span>
                  <span className="lms-month__dot is-gcal" />
                  Google event {gcal.events.length}
                </span>
              )}
              <span className="ms-auto lms-month__charge">
                Chargeable this month:{' '}
                <strong>{Number(month?.summary?.chargeable_days ?? 0).toFixed(2)}</strong>
              </span>
            </div>

            <div className="lms-month">
              {WEEKDAYS.map((label, index) => (
                <div
                  className={`lms-month__dow${weekendSet.has(index) ? ' is-weekend' : ''}`}
                  key={label}
                >
                  {label}
                </div>
              ))}

              {cells.map((day, index) => {
                if (day === null) {
                  return <div className="lms-month__cell is-empty" key={`blank-${index}`} />
                }
                const dayIso = isoForDay(day)
                const entry = byDate[dayIso]
                const kind = entry?.kind ?? 'WORKING'
                const titles = holidayTitles[dayIso] ?? []
                const holidayTitleSet = new Set(
                  titles.map((row) => (row.title || '').trim().toLowerCase()),
                )
                const dayEvents = (gcalByDate[dayIso] ?? []).filter(
                  (ev) => !holidayTitleSet.has((ev.title || '').trim().toLowerCase()),
                )
                const leave = myLeave[dayIso]
                const isToday = dayIso === todayIso
                const shownHolidays = titles.slice(0, 2)
                const remainingSlots = Math.max(0, 2 - shownHolidays.length)
                const shownEvents = dayEvents.slice(0, remainingSlots)
                const isHoliday = kind === 'HOLIDAY' || shownHolidays.length > 0
                const isGcalEvent = shownEvents.length > 0 && !isHoliday
                return (
                  <div
                    key={dayIso}
                    className={[
                      'lms-month__cell',
                      kind === 'WEEKEND' ? 'is-weekend' : '',
                      isHoliday ? 'is-holiday' : '',
                      isGcalEvent ? 'is-gcal-day' : '',
                      leave?.status === 'APPROVED' ? 'is-leave-approved' : '',
                      leave?.status === 'PENDING' ? 'is-leave-pending' : '',
                      isToday ? 'is-today' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    title={
                      [
                        titles.map((row) => row.title).join(', '),
                        dayEvents
                          .map((ev) => (ev.start_time ? `${ev.start_time} ${ev.title}` : ev.title))
                          .join(', '),
                        leave
                          ? `${leave.status === 'APPROVED' ? 'Leave' : 'Pending leave'}: ${leave.label}`
                          : '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || undefined
                    }
                  >
                    <div className="lms-month__cell-header">
                      <span
                        className={[
                          'lms-month__num',
                          kind === 'WEEKEND' ? 'is-weekend' : '',
                          isHoliday ? 'is-holiday' : '',
                          isGcalEvent ? 'is-gcal' : '',
                          isToday ? 'is-today-badge' : '',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                      >
                        {day}
                      </span>
                    </div>
                    <div className="lms-month__tags">
                      {leave && (
                        <div
                          className={`lms-month__tag is-leave ${
                            leave.status === 'APPROVED' ? 'is-approved' : 'is-pending'
                          }`}
                          title={`${leave.status === 'APPROVED' ? 'Leave' : 'Pending leave'}: ${leave.label}`}
                        >
                          <span className="lms-month__tag-text">{leave.label}</span>
                        </div>
                      )}
                      {shownHolidays.map((row) => (
                        <div
                          key={row.id}
                          className={`lms-month__tag ${row.type === 'OPTIONAL' ? 'is-optional' : 'is-holiday'}`}
                          title={row.title}
                        >
                          <span className="lms-month__tag-text">{row.title}</span>
                        </div>
                      ))}
                      {shownEvents.map((ev, evIdx) => (
                        <div
                          key={`${ev.event_id}-${evIdx}`}
                          className="lms-month__tag is-gcal"
                          title={ev.title}
                        >
                          <span className="lms-month__tag-text">
                            {ev.start_time ? `${ev.start_time} ` : ''}
                            {ev.title}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )
              })}
            </div>

            {gcal.enabled && gcal.events.length > 0 && (
              <div className="lms-gcal-list">
                <div className="d-flex justify-content-between align-items-center mb-2">
                  <span className="small fw-semibold text-dark d-inline-flex align-items-center gap-2">
                    <span className="lms-month__dot is-gcal" />
                    Google Calendar{gcal.calendarSummary ? ` · ${gcal.calendarSummary}` : ''}
                  </span>
                  <span className="badge bg-light text-secondary border fw-normal">
                    {gcal.events.length} event{gcal.events.length === 1 ? '' : 's'} this month
                  </span>
                </div>
                <div className="lms-gcal-list__items">
                  {gcal.events.map((ev, idx) => (
                    <div className="lms-gcal-list__row" key={`${ev.date}-${ev.event_id}-${idx}`}>
                      <span className="lms-gcal-list__date">{ev.date}</span>
                      {ev.start_time && (
                        <span className="badge bg-light text-dark border">{ev.start_time}</span>
                      )}
                      <span className="fw-medium text-dark">{ev.title}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </Card.Body>
    </Card>
  )
}
