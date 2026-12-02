import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Badge,
  Button,
  ButtonGroup,
  Card,
  Col,
  Form,
  Modal,
  Pagination,
  Row,
  Spinner,
  Table,
} from 'react-bootstrap'

import api, { errorMessage } from '../api/client'
import { usePopupNotice } from '../hooks/usePopupNotice.js'
import Icon from '../components/Icon'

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

function localIso(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function computePresetRange(preset) {
  const now = new Date()
  if (preset === 'last30') {
    const from = new Date(now)
    from.setDate(from.getDate() - 30)
    return { start: localIso(from), end: localIso(now) }
  }
  if (preset === 'thisMonth') {
    const first = new Date(now.getFullYear(), now.getMonth(), 1)
    const last = new Date(now.getFullYear(), now.getMonth() + 1, 0)
    return { start: localIso(first), end: localIso(last) }
  }
  if (preset === 'rolling60') {
    const from = new Date(now)
    from.setDate(from.getDate() - 30)
    const to = new Date(now)
    to.setDate(to.getDate() + 30)
    return { start: localIso(from), end: localIso(to) }
  }
  return { start: '', end: '' }
}

const REPORT_LAYOUT_OPTIONS = [
  {
    value: 'events',
    title: 'Event-wise Detailed Report',
    desc: 'One row per event sorted by date, with category, participants, departments, and notes.',
  },
  {
    value: 'employees',
    title: 'Employee-wise Activity Breakdown',
    desc: 'One row per team member per event — best for filtering by person or department in Excel.',
  },
  {
    value: 'summary',
    title: 'Employee Summary (Totals & Days)',
    desc: 'One summary row per employee showing total events, remote days, and absence days.',
  },
]

export default function CalendarArchivePage() {
  const [viewMode, setViewMode] = useState('calendar') // 'calendar' is default

  const [summary, setSummary] = useState(null)
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = usePopupNotice()
  const [syncResults, setSyncResults] = useState(null)

  // Filters
  const [calendarId, setCalendarId] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [limit, setLimit] = useState(50)
  const [page, setPage] = useState(1)

  // Calendar View State
  const [todayIso] = useState(() => iso(new Date()))
  const [cursor, setCursor] = useState(() => {
    const now = new Date()
    return { year: now.getFullYear(), month: now.getMonth() + 1 }
  })
  const [calendarEvents, setCalendarEvents] = useState([])
  const [loadingCalendar, setLoadingCalendar] = useState(false)

  // Selected date for the Day Inspector Side Panel
  const [selectedDate, setSelectedDate] = useState(() => iso(new Date()))

  // Modal for deep event detail
  const [selectedEvent, setSelectedEvent] = useState(null)

  // Export Report Modal State
  const [showExportModal, setShowExportModal] = useState(false)
  const [exportFormat, setExportFormat] = useState('xlsx')
  const [exportLayout, setExportLayout] = useState('events')
  const [exportPreset, setExportPreset] = useState('last30')
  const [exportStartDate, setExportStartDate] = useState(() => computePresetRange('last30').start)
  const [exportEndDate, setExportEndDate] = useState(() => computePresetRange('last30').end)
  const [exportCalendarId, setExportCalendarId] = useState('')
  const [exportQuery, setExportQuery] = useState('')
  const [syncBeforeExport, setSyncBeforeExport] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState('')

  // Print / PDF Executive Preview Modal State
  const [showPreviewModal, setShowPreviewModal] = useState(false)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewData, setPreviewData] = useState(null)

  const loadSummary = useCallback(async () => {
    try {
      const { data } = await api.get('/calendar/archive/summary')
      setSummary(data)
    } catch (err) {
      console.warn('Failed to load summary:', err)
    }
  }, [])

  // Load events for Table View
  const loadEvents = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const params = {
        limit,
        offset: (page - 1) * limit,
      }
      if (calendarId) params.calendar_id = calendarId
      if (searchQuery.trim()) params.q = searchQuery.trim()
      if (startDate) params.start_date = startDate
      if (endDate) params.end_date = endDate

      const { data } = await api.get('/calendar/archive/events', { params })
      setItems(data.items || [])
      setTotal(data.total || 0)
    } catch (err) {
      setError(errorMessage(err, 'Failed to load archived events.'))
    } finally {
      setLoading(false)
    }
  }, [calendarId, searchQuery, startDate, endDate, limit, page])

  // Load events for Calendar Month View
  const loadMonthEvents = useCallback(async () => {
    setLoadingCalendar(true)
    try {
      const bounds = monthInfo(cursor.year, cursor.month)
      const params = {
        start_date: bounds.start,
        end_date: bounds.end,
        limit: 500,
      }
      if (calendarId) params.calendar_id = calendarId
      if (searchQuery.trim()) params.q = searchQuery.trim()

      const { data } = await api.get('/calendar/archive/events', { params })
      setCalendarEvents(data.items || [])
    } catch (err) {
      console.warn('Failed to load month events:', err)
    } finally {
      setLoadingCalendar(false)
    }
  }, [cursor, calendarId, searchQuery])

  useEffect(() => {
    loadSummary()
  }, [loadSummary])

  useEffect(() => {
    if (viewMode === 'table') {
      loadEvents()
    } else {
      loadMonthEvents()
    }
  }, [viewMode, loadEvents, loadMonthEvents])

  const handleSyncNow = async () => {
    setSyncing(true)
    setError('')
    setNotice('')
    setSyncResults(null)
    try {
      const { data } = await api.post('/calendar/archive/sync', null, {
        params: { days_back: 30, days_forward: 30 },
      })
      setSyncResults(data)
      const scanned = data.reduce((acc, r) => acc + (r.scanned_count || 0), 0)
      const inserted = data.reduce((acc, r) => acc + (r.inserted_count || 0), 0)
      const updated = data.reduce((acc, r) => acc + (r.updated_count || 0), 0)
      const skipped = data.reduce((acc, r) => acc + (r.skipped_count || 0), 0)

      setNotice(
        `Sync complete! Scanned ${scanned} events: ${inserted} new inserted, ${updated} updated, ${skipped} already up to date.`
      )
      await loadSummary()
      if (viewMode === 'table') {
        await loadEvents()
      } else {
        await loadMonthEvents()
      }
    } catch (err) {
      setError(errorMessage(err, 'Calendar sync failed.'))
    } finally {
      setSyncing(false)
    }
  }

  const handleResetFilters = () => {
    setCalendarId('')
    setSearchQuery('')
    setStartDate('')
    setEndDate('')
    setPage(1)
  }

  const openExportModal = () => {
    setExportError('')
    setExportCalendarId(calendarId)
    setExportQuery(searchQuery)
    if (startDate || endDate) {
      setExportPreset('custom')
      setExportStartDate(startDate)
      setExportEndDate(endDate)
    } else {
      const range = computePresetRange('last30')
      setExportPreset('last30')
      setExportStartDate(range.start)
      setExportEndDate(range.end)
    }
    setShowExportModal(true)
  }

  const handleSelectExportPreset = (preset) => {
    setExportPreset(preset)
    if (preset === 'custom') return
    const range = computePresetRange(preset)
    setExportStartDate(range.start)
    setExportEndDate(range.end)
  }

  const buildExportParams = (includeLayout = true) => {
    const params = {}
    if (includeLayout) {
      params.layout = exportLayout
      params.format = exportFormat
    }
    if (exportCalendarId) params.calendar_id = exportCalendarId
    if (exportStartDate) params.start_date = exportStartDate
    if (exportEndDate) params.end_date = exportEndDate
    if (exportQuery.trim()) params.q = exportQuery.trim()
    return params
  }

  const runOptionalSyncBeforeReport = async () => {
    if (!syncBeforeExport) return
    await api.post('/calendar/archive/sync', null, {
      params: { days_back: 30, days_forward: 30 },
    })
    await loadSummary()
    if (viewMode === 'table') await loadEvents()
    else await loadMonthEvents()
  }

  const handleOpenReportPreview = async () => {
    if (exportStartDate && exportEndDate && exportStartDate > exportEndDate) {
      setExportError('Start date cannot be after end date.')
      return
    }
    setPreviewLoading(true)
    setExportError('')
    try {
      await runOptionalSyncBeforeReport()
      const { data } = await api.get('/calendar/archive/report-preview', {
        params: buildExportParams(false),
      })
      setPreviewData(data)
      setShowExportModal(false)
      setShowPreviewModal(true)
    } catch (err) {
      setExportError(errorMessage(err, 'Could not load report preview.'))
    } finally {
      setPreviewLoading(false)
    }
  }

  const handleExportReport = async (overrideFormat = null) => {
    if (exportStartDate && exportEndDate && exportStartDate > exportEndDate) {
      setExportError('Start date cannot be after end date.')
      return
    }

    const fmt = overrideFormat || exportFormat
    setExporting(true)
    setExportError('')
    try {
      await runOptionalSyncBeforeReport()

      const params = { ...buildExportParams(true), format: fmt }
      const response = await api.get('/calendar/archive/export', {
        params,
        responseType: 'blob',
      })
      const disposition = response.headers['content-disposition'] ?? ''
      const match = /filename="?([^";]+)"?/.exec(disposition)
      const filename = match ? match[1] : `calendar-activity-report.${fmt}`

      const url = window.URL.createObjectURL(response.data)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)

      setShowExportModal(false)
      setNotice(`Exported organized report (${filename}).`)
    } catch (err) {
      let message = errorMessage(err, 'Could not export calendar report.')
      const blob = err.response?.data
      if (blob instanceof Blob) {
        try {
          const parsed = JSON.parse(await blob.text())
          if (parsed?.detail) message = parsed.detail
        } catch {
          // keep fallback message
        }
      }
      setExportError(message)
    } finally {
      setExporting(false)
    }
  }

  const getCalendarMeta = (calId) => {
    if (!calId) return { label: 'Calendar', variant: 'secondary', color: '#64748b' }
    if (calId.includes('5ugj3n0qta0uhm3tmm6n9on268')) {
      return { label: 'Vacation & Absence', variant: 'primary', color: '#2563eb' }
    }
    if (calId.includes('c_cajtgsbnl1evhquj2j39gdq34s')) {
      return { label: 'Working Remotely', variant: 'success', color: '#059669' }
    }
    if (calId.includes('holiday')) {
      return { label: 'BD Holiday', variant: 'warning', color: '#d97706' }
    }
    return { label: 'Other', variant: 'secondary', color: '#475569' }
  }

  const getCalendarBadge = (calId) => {
    const meta = getCalendarMeta(calId)
    return <Badge bg={meta.variant}>{meta.label}</Badge>
  }

  const formatDetailedDate = (dateStr) => {
    if (!dateStr) return '—'
    try {
      const d = new Date(dateStr + 'T00:00:00')
      return d.toLocaleDateString('en-US', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      })
    } catch {
      return dateStr
    }
  }

  const calculateDurationDays = (startDate, endDate) => {
    if (!startDate) return 1
    try {
      const s = new Date(startDate + 'T00:00:00')
      const e = new Date((endDate || startDate) + 'T00:00:00')
      const diff = Math.round((e - s) / (1000 * 60 * 60 * 24)) + 1
      return Math.max(1, diff)
    } catch {
      return 1
    }
  }

  const getInitials = (name) => {
    if (!name) return '?'
    const parts = name.trim().split(/\s+/)
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
  }

  // Group events by day for month view
  const eventsByDay = useMemo(() => {
    const map = {}
    calendarEvents.forEach((ev) => {
      const s = ev.start_date
      const e = ev.end_date || ev.start_date
      if (!s) return

      const cur = new Date(`${s}T00:00:00Z`)
      const last = new Date(`${e}T00:00:00Z`)
      while (cur <= last) {
        const key = iso(cur)
        map[key] = [...(map[key] || []), ev]
        cur.setUTCDate(cur.getUTCDate() + 1)
      }
    })
    return map
  }, [calendarEvents])

  // Calendar cells calculation
  const calendarCells = useMemo(() => {
    const info = monthInfo(cursor.year, cursor.month)
    const list = []
    for (let i = 0; i < info.firstWeekday; i += 1) {
      list.push(null)
    }
    for (let d = 1; d <= info.daysInMonth; d += 1) {
      list.push(d)
    }
    while (list.length % 7 !== 0) {
      list.push(null)
    }
    return list
  }, [cursor])

  // Events for the currently selected date in the Day Inspector
  const selectedDateEvents = useMemo(() => {
    return eventsByDay[selectedDate] || []
  }, [eventsByDay, selectedDate])

  const totalPages = Math.ceil(total / limit) || 1

  const prevMonth = () => {
    setCursor((c) => (c.month === 1 ? { year: c.year - 1, month: 12 } : { year: c.year, month: c.month - 1 }))
  }

  const nextMonth = () => {
    setCursor((c) => (c.month === 12 ? { year: c.year + 1, month: 1 } : { year: c.year, month: c.month + 1 }))
  }

  const goToToday = () => {
    const now = new Date()
    setCursor({ year: now.getFullYear(), month: now.getMonth() + 1 })
    setSelectedDate(iso(now))
  }

  // Active calendars for top KPI badges (exclude empty 0 counts to avoid visual clutter)
  const activeCalendars = useMemo(() => {
    return (summary?.calendars || []).filter((c) => (c.count || 0) > 0)
  }, [summary])

  return (
    <div className="container-fluid py-3 px-3 px-md-4">
      {/* 1. Header Toolbar */}
      <div className="d-flex flex-wrap justify-content-between align-items-center pb-3 mb-3 border-bottom gap-3">
        <div>
          <div className="d-flex align-items-center gap-2">
            <h1 className="h4 mb-0 fw-bold">Google Calendar Archive</h1>
            <Badge bg="dark" className="fw-medium px-2 py-1">Admin</Badge>
          </div>
          <p className="text-muted small mb-0 mt-1">
            Archived company, remote, and holiday events synced from Google Calendar (rolling 30-day window).
          </p>
        </div>

        <div className="d-flex align-items-center gap-2">
          {/* View Toggle */}
          <ButtonGroup size="sm">
            <Button
              variant={viewMode === 'calendar' ? 'primary' : 'outline-secondary'}
              onClick={() => setViewMode('calendar')}
              className="d-flex align-items-center gap-1"
            >
              <Icon name="calendar" size={15} /> Calendar
            </Button>
            <Button
              variant={viewMode === 'table' ? 'primary' : 'outline-secondary'}
              onClick={() => setViewMode('table')}
              className="d-flex align-items-center gap-1"
            >
              <Icon name="list" size={15} /> Table List
            </Button>
          </ButtonGroup>

          <Button
            variant="outline-secondary"
            size="sm"
            onClick={() => {
              loadSummary()
              if (viewMode === 'table') loadEvents()
              else loadMonthEvents()
            }}
            disabled={loading || syncing}
            title="Refresh current view"
          >
            <Icon name="refresh" size={15} />
          </Button>

          <Button
            variant="warning"
            size="sm"
            onClick={handleSyncNow}
            disabled={syncing || exporting}
            className="d-flex align-items-center gap-1 fw-semibold text-dark shadow-sm"
          >
            {syncing ? (
              <>
                <Spinner size="sm" animation="border" /> Syncing...
              </>
            ) : (
              <>
                <Icon name="refresh" size={15} /> Sync Now (30d)
              </>
            )}
          </Button>

          <Button
            variant="primary"
            size="sm"
            onClick={openExportModal}
            disabled={syncing || exporting}
            className="d-flex align-items-center gap-1 fw-semibold shadow-sm"
          >
            <Icon name="download" size={15} /> Export Report
          </Button>
        </div>
      </div>

      {/* 2. Sleek Compact Metrics Bar */}
      {summary && (
        <div className="d-flex flex-wrap align-items-center justify-content-between p-2 px-3 mb-3 bg-white rounded-3 border shadow-sm gap-2">
          <div className="d-flex flex-wrap align-items-center gap-3">
            <div className="d-flex align-items-center gap-2">
              <span className="small text-muted fw-semibold text-uppercase" style={{ fontSize: '0.72rem' }}>
                Total Archived:
              </span>
              <span className="badge bg-primary fs-6 px-2 py-1">{summary.total_count}</span>
            </div>

            <div className="vr d-none d-sm-block text-muted opacity-25" />

            {activeCalendars.map((c) => {
              const meta = getCalendarMeta(c.calendar_id)
              return (
                <div key={c.calendar_id} className="d-flex align-items-center gap-1 small">
                  <span
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: '50%',
                      backgroundColor: meta.color,
                      display: 'inline-block',
                    }}
                  />
                  <span className="text-muted">{meta.label}:</span>
                  <span className="fw-bold">{c.count}</span>
                </div>
              )
            })}
          </div>

          {summary.latest_at && (
            <div className="small text-muted" style={{ fontSize: '0.75rem' }}>
              Last sync: {new Date(summary.latest_at).toLocaleDateString()}
            </div>
          )}
        </div>
      )}

      {/* Alerts */}
      {error && (
        <Alert variant="danger" dismissible onClose={() => setError('')} className="py-2 small">
          {error}
        </Alert>
      )}
      {notice && (
        <Alert variant="success" dismissible onClose={() => setNotice('')} className="py-2 small">
          {notice}
        </Alert>
      )}

      {/* Sync Details Alert if just run */}
      {syncResults && (
        <Alert variant="info" dismissible onClose={() => setSyncResults(null)} className="py-2 small">
          <div className="fw-semibold mb-1">Recent Sync Results:</div>
          <div className="d-flex flex-wrap gap-3">
            {syncResults.map((r) => (
              <span key={r.calendar_id}>
                <strong>{r.calendar_id.split('@')[0]}:</strong>{' '}
                {r.success ? (
                  <span className="text-success">
                    +{r.inserted_count} new, {r.updated_count} updated, {r.skipped_count} unchanged
                  </span>
                ) : (
                  <span className="text-danger">Failed ({r.error})</span>
                )}
              </span>
            ))}
          </div>
        </Alert>
      )}

      {/* 3. Filter Controls */}
      <Card className="border-0 shadow-sm mb-3">
        <Card.Body className="p-3">
          <Row className="g-2 align-items-center">
            <Col md={viewMode === 'table' ? 3 : 5} sm={6}>
              <Form.Control
                size="sm"
                type="text"
                placeholder="Search event title, note, creator..."
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value)
                  setPage(1)
                }}
              />
            </Col>
            <Col md={viewMode === 'table' ? 3 : 5} sm={6}>
              <Form.Select
                size="sm"
                value={calendarId}
                onChange={(e) => {
                  setCalendarId(e.target.value)
                  setPage(1)
                }}
              >
                <option value="">All Calendars ({summary?.total_count || 0})</option>
                {(summary?.calendars || []).map((c) => (
                  <option key={c.calendar_id} value={c.calendar_id}>
                    {c.name} ({c.count})
                  </option>
                ))}
              </Form.Select>
            </Col>

            {viewMode === 'table' && (
              <>
                <Col md={2} sm={6}>
                  <Form.Control
                    size="sm"
                    type="date"
                    value={startDate}
                    onChange={(e) => {
                      setStartDate(e.target.value)
                      setPage(1)
                    }}
                  />
                </Col>
                <Col md={2} sm={6}>
                  <Form.Control
                    size="sm"
                    type="date"
                    value={endDate}
                    onChange={(e) => {
                      setEndDate(e.target.value)
                      setPage(1)
                    }}
                  />
                </Col>
              </>
            )}

            <Col md={2} sm={12} className="text-end">
              <Button
                variant="outline-secondary"
                size="sm"
                className="w-100"
                onClick={handleResetFilters}
              >
                Clear
              </Button>
            </Col>
          </Row>
        </Card.Body>
      </Card>

      {/* 4. VIEW: MONTHLY CALENDAR WITH SIDE-BY-SIDE DAY INSPECTOR */}
      {viewMode === 'calendar' && (
        <Row className="g-3">
          {/* Main Month Grid (8 columns on desktop) */}
          <Col lg={8} xl={8}>
            <Card className="border-0 shadow-sm h-100">
              <Card.Header className="bg-white py-3 border-bottom">
                <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
                  <div className="d-flex align-items-center gap-2">
                    <Button variant="light" size="sm" className="border px-2 py-1" onClick={prevMonth} title="Previous Month">
                      ‹
                    </Button>
                    <h5 className="mb-0 fw-bold px-2 text-dark">
                      {MONTHS[cursor.month - 1]} {cursor.year}
                    </h5>
                    <Button variant="light" size="sm" className="border px-2 py-1" onClick={nextMonth} title="Next Month">
                      ›
                    </Button>
                    <Button variant="outline-primary" size="sm" onClick={goToToday} className="ms-2 px-2 py-1 small">
                      Today
                    </Button>
                  </div>

                  {/* Clean Legend */}
                  <div className="d-flex align-items-center gap-3 small">
                    <div className="d-flex align-items-center gap-1">
                      <span style={{ width: 9, height: 9, borderRadius: 2, background: '#2563eb' }} />
                      <span className="text-muted">Vacation</span>
                    </div>
                    <div className="d-flex align-items-center gap-1">
                      <span style={{ width: 9, height: 9, borderRadius: 2, background: '#16a34a' }} />
                      <span className="text-muted">Remote/WFH</span>
                    </div>
                    <div className="d-flex align-items-center gap-1">
                      <span style={{ width: 9, height: 9, borderRadius: 2, background: '#d97706' }} />
                      <span className="text-muted">Holiday</span>
                    </div>
                  </div>
                </div>
              </Card.Header>

              <Card.Body className="p-2 p-md-3">
                {loadingCalendar ? (
                  <div className="text-center py-5">
                    <Spinner animation="border" variant="primary" />
                    <div className="mt-2 text-muted small">Loading month events...</div>
                  </div>
                ) : (
                  <div className="lms-month">
                    {WEEKDAYS.map((label, idx) => (
                      <div
                        className={`lms-month__dow ${idx === 5 || idx === 6 ? 'is-weekend' : ''}`}
                        key={label}
                        style={{ fontSize: '0.75rem', fontWeight: 600, color: '#64748b' }}
                      >
                        {label}
                      </div>
                    ))}

                    {calendarCells.map((dayNum, cellIdx) => {
                      if (dayNum === null) {
                        return <div className="lms-month__cell is-empty" key={`blank-${cellIdx}`} />
                      }

                      const mStr = String(cursor.month).padStart(2, '0')
                      const dStr = String(dayNum).padStart(2, '0')
                      const dayIso = `${cursor.year}-${mStr}-${dStr}`
                      const dayEvents = eventsByDay[dayIso] || []
                      const isToday = dayIso === todayIso
                      const isSelected = dayIso === selectedDate

                      const holidayEvents = dayEvents.filter((e) =>
                        e.calendar_id?.includes('holiday')
                      )

                      return (
                        <div
                          key={dayIso}
                          className={`lms-month__cell ${isToday ? 'is-today' : ''}`}
                          style={{
                            minHeight: '88px',
                            cursor: 'pointer',
                            position: 'relative',
                            transition: 'all 0.15s ease',
                            backgroundColor: isSelected ? '#fff7ed' : '#ffffff',
                            outline: isSelected ? '2px solid #f79020' : undefined,
                            outlineOffset: '-2px',
                            boxShadow: isSelected
                              ? '0 4px 12px rgba(247, 144, 32, 0.18)'
                              : undefined,
                            borderRadius: '8px',
                            display: 'flex',
                            flexDirection: 'column',
                            justifyContent: 'space-between',
                            padding: '6px 8px',
                          }}
                          onClick={() => setSelectedDate(dayIso)}
                          title={`Click to see all ${dayEvents.length} events on ${dayIso}`}
                        >
                          {/* Cell Header: Day Number + Holiday Badge if any */}
                          <div className="d-flex justify-content-between align-items-center mb-1">
                            <span
                              className={`lms-month__num ${isToday ? 'is-today-badge' : ''}`}
                              style={{
                                fontSize: '0.85rem',
                                fontWeight: isToday || isSelected ? 700 : 500,
                              }}
                            >
                              {dayNum}
                            </span>

                            {holidayEvents.length > 0 && (
                              <span
                                className="badge bg-warning text-dark text-truncate"
                                style={{
                                  fontSize: '0.62rem',
                                  maxWidth: '85px',
                                  padding: '2px 5px',
                                  fontWeight: 600,
                                }}
                                title={holidayEvents[0].title}
                              >
                                ★ {holidayEvents[0].title}
                              </span>
                            )}
                          </div>

                          {/* Cell Body: Clean "X Events - Click to see" Pill */}
                          <div className="my-auto text-center py-1">
                            {dayEvents.length > 0 ? (
                              <div
                                style={{
                                  backgroundColor: isSelected ? '#ffedd5' : '#f8fafc',
                                  border: isSelected ? '1px solid #fdba74' : '1px solid #e2e8f0',
                                  borderRadius: '6px',
                                  padding: '6px 4px',
                                  transition: 'all 0.15s ease',
                                }}
                              >
                                <div
                                  className="fw-bold"
                                  style={{
                                    fontSize: '0.8rem',
                                    color: isSelected ? '#c2410c' : '#1e293b',
                                    lineHeight: 1.2,
                                  }}
                                >
                                  {dayEvents.length} {dayEvents.length === 1 ? 'Event' : 'Events'}
                                </div>
                                <div
                                  style={{
                                    fontSize: '0.64rem',
                                    color: isSelected ? '#ea580c' : '#64748b',
                                    marginTop: '2px',
                                    fontWeight: 500,
                                  }}
                                >
                                  Click to see →
                                </div>
                              </div>
                            ) : (
                              <div
                                style={{
                                  fontSize: '0.72rem',
                                  color: '#cbd5e1',
                                  fontWeight: 400,
                                }}
                              >
                                —
                              </div>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </Card.Body>
            </Card>
          </Col>

          {/* Right Column: Interactive Day Inspector Panel (4 columns on desktop) */}
          <Col lg={4} xl={4}>
            <Card className="border-0 shadow-sm h-100" style={{ minHeight: '480px' }}>
              <Card.Header className="bg-white py-3 border-bottom d-flex justify-content-between align-items-center">
                <div>
                  <div className="small text-muted fw-semibold text-uppercase" style={{ fontSize: '0.7rem' }}>
                    Day Inspector
                  </div>
                  <div className="h6 mb-0 fw-bold text-dark mt-0">
                    {new Date(`${selectedDate}T00:00:00Z`).toLocaleDateString('en-US', {
                      weekday: 'short',
                      month: 'short',
                      day: 'numeric',
                      year: 'numeric',
                    })}
                  </div>
                </div>
                <Badge bg="primary" pill className="px-2 py-1">
                  {selectedDateEvents.length} {selectedDateEvents.length === 1 ? 'Event' : 'Events'}
                </Badge>
              </Card.Header>

              <Card.Body
                className="p-3"
                style={{
                  maxHeight: '620px',
                  overflowY: 'auto',
                }}
              >
                {selectedDateEvents.length === 0 ? (
                  <div className="text-center py-5 text-muted">
                    <Icon name="calendar" size={36} className="opacity-25 mb-2" />
                    <div className="fw-medium">No events on this day</div>
                    <div className="small text-muted mt-1">Select another day on the calendar to inspect events.</div>
                  </div>
                ) : (
                  <div className="d-flex flex-column gap-2">
                    {selectedDateEvents.map((ev) => {
                      const meta = getCalendarMeta(ev.calendar_id)
                      return (
                        <Card
                          key={ev.id}
                          className="border border-1 shadow-sm"
                          style={{
                            borderLeft: `4px solid ${meta.color}`,
                            transition: 'transform 0.1s ease',
                          }}
                        >
                          <Card.Body className="p-3">
                            <div className="d-flex justify-content-between align-items-start mb-1 gap-2">
                              <Badge bg={meta.variant} className="fw-medium" style={{ fontSize: '0.68rem' }}>
                                {meta.label}
                              </Badge>
                              <span className="small text-muted fw-semibold" style={{ fontSize: '0.72rem' }}>
                                {ev.all_day ? 'All Day' : (ev.start_time || 'Timed')}
                              </span>
                            </div>

                            <div className="fw-bold text-dark mb-1" style={{ fontSize: '0.88rem' }}>
                              {ev.title || '(No Title)'}
                            </div>

                            {/* Attendees / Participants (Multiple Names & Emails) */}
                            {(() => {
                              let participants = []
                              try {
                                if (ev.attendees) {
                                  participants = typeof ev.attendees === 'string' ? JSON.parse(ev.attendees) : ev.attendees
                                }
                              } catch {}
                              if (!participants || participants.length === 0) {
                                if (ev.creator_name || ev.creator_email) {
                                  participants = [{ name: ev.creator_name, email: ev.creator_email }]
                                }
                              }

                              participants = (participants || []).filter(
                                (p) => (p?.email || '').trim().toLowerCase() !== 'meeting@solshare.com'
                              )

                              if (!participants || participants.length === 0) return null

                              return (
                                <div
                                  className="p-2 rounded mb-2"
                                  style={{
                                    backgroundColor: '#f8fafc',
                                    border: '1px solid #e2e8f0',
                                  }}
                                >
                                  {participants.length > 1 && (
                                    <div className="text-muted fw-semibold mb-1" style={{ fontSize: '0.68rem', letterSpacing: '0.3px', textTransform: 'uppercase' }}>
                                      👥 Participants ({participants.length})
                                    </div>
                                  )}
                                  {participants.map((p, pIdx) => (
                                    <div
                                      key={pIdx}
                                      className={pIdx > 0 ? "pt-1 mt-1 border-top" : ""}
                                      style={{ borderColor: '#e2e8f0' }}
                                    >
                                      {p.name && (
                                        <div className="d-flex align-items-center gap-1 text-dark fw-semibold" style={{ fontSize: '0.78rem' }}>
                                          <span>👤</span>
                                          <span className="text-truncate">{p.name}</span>
                                        </div>
                                      )}
                                      {p.email && (
                                        <div className="d-flex align-items-center gap-1 text-muted mt-0.5" style={{ fontSize: '0.72rem' }}>
                                          <span>✉️</span>
                                          <span className="text-truncate">{p.email}</span>
                                        </div>
                                      )}
                                    </div>
                                  ))}
                                </div>
                              )
                            })()}

                            {ev.description && (
                              <div
                                className="small text-muted bg-light p-2 rounded mb-2"
                                style={{
                                  fontSize: '0.75rem',
                                  whiteSpace: 'pre-wrap',
                                  maxHeight: '90px',
                                  overflowY: 'auto',
                                }}
                              >
                                {ev.description}
                              </div>
                            )}

                            <div className="d-flex justify-content-between align-items-center mt-2 pt-1 border-top">
                              <span className="small text-muted" style={{ fontSize: '0.7rem' }}>
                                {ev.start_date}
                              </span>
                              <div className="d-flex gap-1">
                                <Button
                                  variant="link"
                                  size="sm"
                                  className="p-0 text-decoration-none small"
                                  style={{ fontSize: '0.75rem' }}
                                  onClick={() => setSelectedEvent(ev)}
                                >
                                  Details
                                </Button>
                              </div>
                            </div>
                          </Card.Body>
                        </Card>
                      )
                    })}
                  </div>
                )}
              </Card.Body>
            </Card>
          </Col>
        </Row>
      )}

      {/* 5. VIEW: TABLE VIEW */}
      {viewMode === 'table' && (
        <Card className="border-0 shadow-sm">
          <Card.Header className="bg-white d-flex justify-content-between align-items-center py-3 border-bottom">
            <div className="fw-semibold">
              Archived Events List ({total} matches)
            </div>
            <div className="d-flex align-items-center gap-2">
              <span className="small text-muted">Rows per page:</span>
              <Form.Select
                size="sm"
                style={{ width: '80px' }}
                value={limit}
                onChange={(e) => {
                  setLimit(Number(e.target.value))
                  setPage(1)
                }}
              >
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
                <option value={200}>200</option>
              </Form.Select>
            </div>
          </Card.Header>

          <Card.Body className="p-0">
            {loading ? (
              <div className="text-center py-5">
                <Spinner animation="border" variant="primary" />
                <div className="mt-2 text-muted small">Loading archived events...</div>
              </div>
            ) : items.length === 0 ? (
              <div className="text-center py-5 text-muted">
                <Icon name="calendar" size={36} className="text-secondary opacity-50 mb-2" />
                <div>No archived events found matching the criteria.</div>
              </div>
            ) : (
              <div className="table-responsive">
                <Table hover className="align-middle mb-0">
                  <thead className="table-light">
                    <tr>
                      <th style={{ width: '50px' }}>#</th>
                      <th style={{ minWidth: '130px' }}>Date</th>
                      <th style={{ minWidth: '160px' }}>Calendar</th>
                      <th>Event Title</th>
                      <th>Creator</th>
                      <th style={{ width: '130px' }} className="text-end">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((ev, idx) => {
                      const rowNum = (page - 1) * limit + idx + 1
                      return (
                        <tr key={ev.id}>
                          <td className="text-muted small">{rowNum}</td>
                          <td>
                            <div className="fw-semibold small">{ev.start_date}</div>
                            {ev.end_date && ev.end_date !== ev.start_date && (
                              <div className="small text-muted" style={{ fontSize: '0.72rem' }}>
                                to {ev.end_date}
                              </div>
                            )}
                            <div>
                              {ev.all_day ? (
                                <Badge bg="light" text="dark" className="border" style={{ fontSize: '0.65rem' }}>
                                  All Day
                                </Badge>
                              ) : (
                                <Badge bg="light" text="dark" className="border" style={{ fontSize: '0.65rem' }}>
                                  {ev.start_time || 'Time range'}
                                </Badge>
                              )}
                            </div>
                          </td>
                          <td>{getCalendarBadge(ev.calendar_id)}</td>
                          <td>
                            <div className="fw-semibold small">{ev.title || '(No Title)'}</div>
                            {ev.description && (
                              <div className="small text-muted text-truncate" style={{ maxWidth: '350px', fontSize: '0.75rem' }}>
                                {ev.description}
                              </div>
                            )}
                          </td>
                          <td>
                            {(() => {
                              let participants = []
                              try {
                                if (ev.attendees) {
                                  participants = typeof ev.attendees === 'string' ? JSON.parse(ev.attendees) : ev.attendees
                                }
                              } catch {}
                              if (!participants || participants.length === 0) {
                                if (ev.creator_name || ev.creator_email) {
                                  participants = [{ name: ev.creator_name, email: ev.creator_email }]
                                }
                              }

                              participants = (participants || []).filter(
                                (p) => (p?.email || '').trim().toLowerCase() !== 'meeting@solshare.com'
                              )

                              if (!participants || participants.length === 0) return <span className="text-muted">—</span>

                              return (
                                <div className="d-flex flex-column gap-1">
                                  {participants.map((p, idx) => (
                                    <div key={idx} className={idx > 0 ? "pt-1 border-top" : ""}>
                                      {p.name && (
                                        <div className="fw-semibold text-dark small" style={{ fontSize: '0.78rem' }}>
                                          {p.name}
                                        </div>
                                      )}
                                      <div className="small text-muted" style={{ fontSize: '0.72rem' }}>
                                        {p.email || '—'}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              )
                            })()}
                          </td>
                          <td className="text-end">
                            <Button
                              variant="outline-secondary"
                              size="sm"
                              className="py-0 px-2"
                              style={{ fontSize: '0.75rem' }}
                              onClick={() => setSelectedEvent(ev)}
                            >
                              Details
                            </Button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </Table>
              </div>
            )}
          </Card.Body>

          {/* Pagination Footer */}
          {totalPages > 1 && (
            <Card.Footer className="bg-white d-flex justify-content-between align-items-center py-2 border-top">
              <div className="small text-muted">
                Showing {(page - 1) * limit + 1} to {Math.min(page * limit, total)} of {total} events
              </div>
              <Pagination size="sm" className="mb-0">
                <Pagination.Prev
                  disabled={page === 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                />
                <Pagination.Item active>{page}</Pagination.Item>
                <Pagination.Next
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                />
              </Pagination>
            </Card.Footer>
          )}
        </Card>
      )}

      {/* 6. Event Details Modal */}
      <Modal show={Boolean(selectedEvent)} onHide={() => setSelectedEvent(null)} centered size="lg">
        <Modal.Header closeButton className="border-bottom pb-2">
          <Modal.Title className="h6 fw-bold d-flex align-items-center gap-2 mb-0">
            <span>📅</span>
            <span>Calendar Event Details</span>
          </Modal.Title>
        </Modal.Header>
        <Modal.Body className="pt-3 pb-3">
          {selectedEvent && (() => {
            const meta = getCalendarMeta(selectedEvent.calendar_id)
            const duration = calculateDurationDays(selectedEvent.start_date, selectedEvent.end_date)
            let modalParticipants = []
            try {
              if (selectedEvent.attendees) {
                modalParticipants = typeof selectedEvent.attendees === 'string'
                  ? JSON.parse(selectedEvent.attendees)
                  : selectedEvent.attendees
              }
            } catch {}
            if (!modalParticipants || modalParticipants.length === 0) {
              if (selectedEvent.creator_name || selectedEvent.creator_email) {
                modalParticipants = [{
                  name: selectedEvent.creator_name,
                  email: selectedEvent.creator_email,
                  role: 'Organizer',
                }]
              }
            }
            modalParticipants = (modalParticipants || []).filter(
              (p) => (p?.email || '').trim().toLowerCase() !== 'meeting@solshare.com'
            )

            return (
              <div className="d-flex flex-column gap-3">
                {/* 1. Header Hero Card */}
                <div
                  className="p-3 rounded border"
                  style={{ backgroundColor: '#f8fafc', borderColor: '#e2e8f0' }}
                >
                  <div className="d-flex justify-content-between align-items-start gap-2 flex-wrap mb-2">
                    <h5 className="fw-bold text-dark mb-0">{selectedEvent.title}</h5>
                    <div className="d-flex gap-1 flex-wrap">
                      <Badge bg={meta.variant}>{meta.label}</Badge>
                      <Badge bg="light" text="dark" className="border">
                        {duration === 1 ? '1 Day' : `${duration} Days`}
                      </Badge>
                      <Badge bg="success-subtle" text="success" className="border border-success-subtle">
                        Archived
                      </Badge>
                    </div>
                  </div>
                  <div className="small text-muted d-flex align-items-center gap-2">
                    <span>Source:</span>
                    <span className="fw-medium text-dark">{meta.label} Calendar</span>
                  </div>
                </div>

                {/* 2. Schedule & Timeline Details */}
                <div className="p-3 rounded border bg-white" style={{ borderColor: '#e2e8f0' }}>
                  <div className="text-uppercase fw-bold text-muted mb-2" style={{ fontSize: '0.72rem', letterSpacing: '0.5px' }}>
                    🗓️ Schedule & Timeline
                  </div>
                  <Row className="g-3">
                    <Col sm={6} md={3}>
                      <div className="small text-muted">Start Date</div>
                      <div className="fw-semibold text-dark">{formatDetailedDate(selectedEvent.start_date)}</div>
                    </Col>
                    <Col sm={6} md={3}>
                      <div className="small text-muted">End Date</div>
                      <div className="fw-semibold text-dark">
                        {formatDetailedDate(selectedEvent.end_date || selectedEvent.start_date)}
                      </div>
                    </Col>
                    <Col sm={6} md={3}>
                      <div className="small text-muted">Schedule Type</div>
                      <div className="fw-semibold text-dark">
                        {selectedEvent.all_day ? 'Full Day (All-day)' : (selectedEvent.start_time || 'Timed Schedule')}
                      </div>
                    </Col>
                    <Col sm={6} md={3}>
                      <div className="small text-muted">Duration</div>
                      <div className="fw-semibold text-dark">
                        {duration} {duration === 1 ? 'day' : 'days'}
                      </div>
                    </Col>
                  </Row>
                </div>

                {/* 3. Description & Notes */}
                <div className="p-3 rounded border bg-white" style={{ borderColor: '#e2e8f0' }}>
                  <div className="text-uppercase fw-bold text-muted mb-2" style={{ fontSize: '0.72rem', letterSpacing: '0.5px' }}>
                    📝 Event Description & Notes
                  </div>
                  {selectedEvent.description ? (
                    <div
                      className="p-2 rounded bg-light small text-dark"
                      style={{ whiteSpace: 'pre-wrap', lineHeight: '1.5' }}
                    >
                      {selectedEvent.description}
                    </div>
                  ) : (
                    <div className="small text-muted fst-italic">
                      No additional description was provided for this event.
                    </div>
                  )}
                </div>

                {/* 4. Participants & Team Members */}
                <div className="p-3 rounded border bg-white" style={{ borderColor: '#e2e8f0' }}>
                  <div className="text-uppercase fw-bold text-muted mb-2" style={{ fontSize: '0.72rem', letterSpacing: '0.5px' }}>
                    👥 Team Members & Participants ({modalParticipants.length})
                  </div>

                  {modalParticipants.length > 0 ? (
                    <div className="d-flex flex-column gap-2">
                      {modalParticipants.map((p, idx) => (
                        <div
                          key={idx}
                          className="p-2 rounded border d-flex justify-content-between align-items-center flex-wrap gap-2"
                          style={{ backgroundColor: '#fcfcfd', borderColor: '#edf2f7' }}
                        >
                          <div className="d-flex align-items-center gap-2">
                            <div
                              className="rounded-circle d-flex align-items-center justify-content-center text-white fw-bold shadow-sm flex-shrink-0"
                              style={{
                                width: '38px',
                                height: '38px',
                                fontSize: '0.8rem',
                                background: p.role === 'Organizer'
                                  ? 'linear-gradient(135deg, #0d6efd, #0b5ed7)'
                                  : 'linear-gradient(135deg, #6c757d, #495057)',
                              }}
                            >
                              {getInitials(p.name)}
                            </div>
                            <div>
                              <div className="d-flex align-items-center gap-2 flex-wrap">
                                <span className="fw-bold text-dark" style={{ fontSize: '0.85rem' }}>
                                  {p.name || 'Member'}
                                </span>
                                {p.role && (
                                  <Badge
                                    bg={p.role === 'Organizer' ? 'primary' : 'secondary'}
                                    style={{ fontSize: '0.65rem' }}
                                  >
                                    {p.role}
                                  </Badge>
                                )}
                                {p.department && (
                                  <Badge bg="light" text="dark" className="border" style={{ fontSize: '0.65rem' }}>
                                    {p.department}
                                  </Badge>
                                )}
                              </div>
                              <div className="d-flex align-items-center gap-2 mt-0.5 flex-wrap" style={{ fontSize: '0.75rem' }}>
                                {p.employee_code && (
                                  <span className="text-muted">
                                    ID: <span className="text-dark fw-medium">{p.employee_code}</span> ·
                                  </span>
                                )}
                                <a
                                  href={`mailto:${p.email}`}
                                  className="text-decoration-none text-muted d-flex align-items-center gap-1"
                                >
                                  <span>✉️</span>
                                  <span>{p.email}</span>
                                </a>
                              </div>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="small text-muted fst-italic">No participant data recorded.</div>
                  )}
                </div>

                {/* 5. Technical & Audit Metadata */}
                <div
                  className="p-3 rounded border"
                  style={{ backgroundColor: '#f8fafc', borderColor: '#e2e8f0', fontSize: '0.75rem' }}
                >
                  <div className="text-uppercase fw-bold text-muted mb-2" style={{ fontSize: '0.68rem', letterSpacing: '0.5px' }}>
                    ⚙️ Technical & Archive Metadata
                  </div>
                  <Row className="g-2 text-muted">
                    <Col sm={6}>
                      <div>
                        Database Record: <span className="fw-semibold text-dark">#{selectedEvent.id}</span>
                      </div>
                      <div className="mt-1">
                        Calendar ID: <span className="text-dark text-break">{selectedEvent.calendar_id}</span>
                      </div>
                    </Col>
                    <Col sm={6}>
                      <div>Google Event ID:</div>
                      <div className="mt-1">
                        <code className="p-1 bg-white border rounded text-break d-inline-block" style={{ fontSize: '0.7rem' }}>
                          {selectedEvent.google_event_id}
                        </code>
                      </div>
                    </Col>
                  </Row>
                </div>
              </div>
            )
          })()}
        </Modal.Body>
        <Modal.Footer className="border-top pt-2 pb-2">
          <Button variant="secondary" size="sm" onClick={() => setSelectedEvent(null)}>
            Close
          </Button>
        </Modal.Footer>
      </Modal>

      {/* 7. Export Organized Report Modal */}
      <Modal
        show={showExportModal}
        onHide={() => !exporting && !previewLoading && setShowExportModal(false)}
        centered
        size="lg"
      >
        <Modal.Header closeButton={!exporting && !previewLoading} className="border-bottom pb-2">
          <Modal.Title className="h6 fw-bold d-flex align-items-center gap-2 mb-0">
            <Icon name="download" size={17} />
            <span>Export Organized Calendar Report</span>
          </Modal.Title>
        </Modal.Header>
        <Modal.Body className="pt-3 pb-3">
          {exportError && (
            <Alert variant="danger" dismissible onClose={() => setExportError('')} className="py-2 small">
              {exportError}
            </Alert>
          )}

          <div className="d-flex flex-column gap-3">
            {/* File Format Selector */}
            <div>
              <Form.Label className="small fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.72rem' }}>
                1. File Format
              </Form.Label>
              <Row className="g-2">
                <Col sm={6}>
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => setExportFormat('xlsx')}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        setExportFormat('xlsx')
                      }
                    }}
                    className={`p-2 px-3 rounded border h-100 ${
                      exportFormat === 'xlsx' ? 'border-primary bg-primary bg-opacity-10' : 'bg-white'
                    }`}
                    style={{ cursor: 'pointer' }}
                  >
                    <Form.Check
                      type="radio"
                      name="exportFormat"
                      id="export-format-xlsx"
                      checked={exportFormat === 'xlsx'}
                      onChange={() => setExportFormat('xlsx')}
                      label={
                        <span className="fw-semibold text-dark small">
                          Excel Workbook (.xlsx){' '}
                          <Badge bg="success" className="ms-1" style={{ fontSize: '0.65rem' }}>
                            Recommended
                          </Badge>
                        </span>
                      }
                    />
                    <div className="small text-muted ms-4 mt-1" style={{ fontSize: '0.75rem' }}>
                      Multi-sheet formatted report: Executive Summary, Department Rollup, Employee Summary, Activity Log &amp; Holidays.
                    </div>
                  </div>
                </Col>
                <Col sm={6}>
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => setExportFormat('csv')}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        setExportFormat('csv')
                      }
                    }}
                    className={`p-2 px-3 rounded border h-100 ${
                      exportFormat === 'csv' ? 'border-primary bg-primary bg-opacity-10' : 'bg-white'
                    }`}
                    style={{ cursor: 'pointer' }}
                  >
                    <Form.Check
                      type="radio"
                      name="exportFormat"
                      id="export-format-csv"
                      checked={exportFormat === 'csv'}
                      onChange={() => setExportFormat('csv')}
                      label={<span className="fw-semibold text-dark small">CSV Spreadsheet (.csv)</span>}
                    />
                    <div className="small text-muted ms-4 mt-1" style={{ fontSize: '0.75rem' }}>
                      Single plain-text UTF-8 table using the chosen sheet layout below.
                    </div>
                  </div>
                </Col>
              </Row>
            </div>

            {/* Report Layout Selector */}
            <div>
              <Form.Label className="small fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.72rem' }}>
                2. {exportFormat === 'xlsx' ? 'Primary Sheet Focus' : 'Choose CSV Layout'}
              </Form.Label>
              <div className="d-flex flex-column gap-2">
                {REPORT_LAYOUT_OPTIONS.map((opt) => {
                  const selected = exportLayout === opt.value
                  return (
                    <div
                      key={opt.value}
                      role="button"
                      tabIndex={0}
                      onClick={() => setExportLayout(opt.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          setExportLayout(opt.value)
                        }
                      }}
                      className={`p-2 px-3 rounded border ${
                        selected ? 'border-primary bg-primary bg-opacity-10' : 'bg-white'
                      }`}
                      style={{ cursor: 'pointer' }}
                    >
                      <Form.Check
                        type="radio"
                        name="exportLayout"
                        id={`export-layout-${opt.value}`}
                        checked={selected}
                        onChange={() => setExportLayout(opt.value)}
                        label={<span className="fw-semibold text-dark small">{opt.title}</span>}
                      />
                      <div className="small text-muted ms-4" style={{ fontSize: '0.76rem' }}>
                        {opt.desc}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Date Range Presets + Custom */}
            <div>
              <Form.Label className="small fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.72rem' }}>
                3. Date Range
              </Form.Label>
              <div className="d-flex flex-wrap gap-1 mb-2">
                {[
                  { id: 'last30', label: 'Last 30 Days' },
                  { id: 'thisMonth', label: 'This Month' },
                  { id: 'rolling60', label: 'Last & Next 30 Days (±30d)' },
                  { id: 'all', label: 'All Archived Events' },
                ].map((p) => (
                  <Button
                    key={p.id}
                    size="sm"
                    variant={exportPreset === p.id ? 'primary' : 'outline-secondary'}
                    onClick={() => handleSelectExportPreset(p.id)}
                    style={{ fontSize: '0.78rem' }}
                  >
                    {p.label}
                  </Button>
                ))}
              </div>
              <Row className="g-2">
                <Col sm={6}>
                  <Form.Label className="small text-muted mb-1">From Date</Form.Label>
                  <Form.Control
                    size="sm"
                    type="date"
                    value={exportStartDate}
                    onChange={(e) => {
                      setExportPreset('custom')
                      setExportStartDate(e.target.value)
                    }}
                  />
                </Col>
                <Col sm={6}>
                  <Form.Label className="small text-muted mb-1">To Date</Form.Label>
                  <Form.Control
                    size="sm"
                    type="date"
                    value={exportEndDate}
                    onChange={(e) => {
                      setExportPreset('custom')
                      setExportEndDate(e.target.value)
                    }}
                  />
                </Col>
              </Row>
            </div>

            {/* Scope Filters */}
            <div>
              <Form.Label className="small fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.72rem' }}>
                4. Filter (Optional)
              </Form.Label>
              <Row className="g-2">
                <Col sm={6}>
                  <Form.Select
                    size="sm"
                    value={exportCalendarId}
                    onChange={(e) => setExportCalendarId(e.target.value)}
                  >
                    <option value="">All Calendars ({summary?.total_count || 0})</option>
                    {(summary?.calendars || []).map((c) => (
                      <option key={c.calendar_id} value={c.calendar_id}>
                        {c.name} ({c.count})
                      </option>
                    ))}
                  </Form.Select>
                </Col>
                <Col sm={6}>
                  <Form.Control
                    size="sm"
                    type="text"
                    placeholder="Employee, title, or keyword..."
                    value={exportQuery}
                    onChange={(e) => setExportQuery(e.target.value)}
                  />
                </Col>
              </Row>
            </div>

            {/* Fresh Sync Option */}
            <div className="p-2 px-3 rounded border bg-light">
              <Form.Check
                type="checkbox"
                id="sync-before-export"
                checked={syncBeforeExport}
                onChange={(e) => setSyncBeforeExport(e.target.checked)}
                label={
                  <span className="small fw-medium text-dark">
                    Sync latest 30-day events from Google Calendar into DB before exporting
                  </span>
                }
              />
            </div>
          </div>
        </Modal.Body>
        <Modal.Footer className="border-top pt-2 pb-2 d-flex justify-content-between flex-wrap gap-2">
          <Button
            variant="outline-dark"
            size="sm"
            onClick={handleOpenReportPreview}
            disabled={exporting || previewLoading}
            className="d-flex align-items-center gap-1"
          >
            {previewLoading ? (
              <>
                <Spinner size="sm" animation="border" /> Loading Preview...
              </>
            ) : (
              <>
                <Icon name="chart" size={14} /> Preview &amp; Print / PDF
              </>
            )}
          </Button>
          <div className="d-flex gap-2">
            <Button
              variant="outline-secondary"
              size="sm"
              onClick={() => setShowExportModal(false)}
              disabled={exporting || previewLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => handleExportReport()}
              disabled={exporting || previewLoading}
              className="d-flex align-items-center gap-1 fw-semibold"
            >
              {exporting ? (
                <>
                  <Spinner size="sm" animation="border" /> Preparing...
                </>
              ) : (
                <>
                  <Icon name="download" size={14} /> Download {exportFormat === 'xlsx' ? 'Excel (.xlsx)' : 'CSV'}
                </>
              )}
            </Button>
          </div>
        </Modal.Footer>
      </Modal>

      {/* 8. Visual Executive Report Preview Modal (Print / PDF Ready) */}
      <Modal
        show={showPreviewModal}
        onHide={() => setShowPreviewModal(false)}
        centered
        size="xl"
        scrollable
        className="lms-report-preview-modal"
      >
        <Modal.Header closeButton className="border-bottom pb-2 d-print-none">
          <Modal.Title className="h6 fw-bold d-flex align-items-center gap-2 mb-0">
            <Icon name="chart" size={17} />
            <span>Executive Calendar Report Preview</span>
          </Modal.Title>
        </Modal.Header>
        <Modal.Body className="p-4 bg-white">
          {previewData && (
            <div className="lms-printable-report d-flex flex-column gap-4">
              {/* Branded Header */}
              <div className="p-3 rounded-3 text-white" style={{ backgroundColor: '#0f172a' }}>
                <div className="d-flex justify-content-between align-items-start flex-wrap gap-2">
                  <div>
                    <div className="text-uppercase small fw-bold" style={{ color: '#f59e0b', letterSpacing: '1px' }}>
                      {previewData.meta?.organization || 'SOLshare'}
                    </div>
                    <h4 className="mb-1 fw-bold">{previewData.meta?.title}</h4>
                  </div>
                  <Badge bg="light" text="dark" className="px-2 py-1">
                    {previewData.meta?.calendar_label}
                  </Badge>
                </div>
                <div className="small opacity-75 mt-1">{previewData.meta?.period}</div>
              </div>

              {/* KPI Strip */}
              <Row className="g-2">
                {[
                  { label: 'Total Events', val: previewData.kpis?.total_events ?? 0, tone: 'dark' },
                  { label: 'Active Employees', val: previewData.kpis?.active_employees ?? 0, tone: 'primary' },
                  { label: 'Leave / Time Off', val: previewData.kpis?.leave_events ?? 0, tone: 'warning' },
                  { label: 'Working Remotely', val: previewData.kpis?.remote_events ?? 0, tone: 'success' },
                  { label: 'Meetings / Ext.', val: previewData.kpis?.meeting_events ?? 0, tone: 'info' },
                  { label: 'Holidays / Wknd', val: previewData.kpis?.holiday_events ?? 0, tone: 'secondary' },
                ].map((k) => (
                  <Col key={k.label} xs={6} md={2}>
                    <div className="p-2 rounded border text-center bg-light">
                      <div className="text-muted text-uppercase fw-semibold" style={{ fontSize: '0.66rem' }}>
                        {k.label}
                      </div>
                      <div className={`fs-4 fw-bold text-${k.tone}`}>{k.val}</div>
                    </div>
                  </Col>
                ))}
              </Row>

              {/* Department Rollup */}
              <div>
                <h6 className="fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.78rem' }}>
                  Department Activity Breakdown
                </h6>
                <Table bordered size="sm" responsive className="mb-0 align-middle small">
                  <thead className="table-dark">
                    <tr>
                      <th>Department</th>
                      <th className="text-end">Employees</th>
                      <th className="text-end">Leave Events</th>
                      <th className="text-end">Leave Days</th>
                      <th className="text-end">Remote Events</th>
                      <th className="text-end">Remote Days</th>
                      <th className="text-end">Meetings / Ext.</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(previewData.departments || []).map((d) => (
                      <tr key={d.department}>
                        <td className="fw-semibold">{d.department}</td>
                        <td className="text-end">{d.employee_count}</td>
                        <td className="text-end">{d.leave_events}</td>
                        <td className="text-end">{d.leave_days}</td>
                        <td className="text-end">{d.remote_events}</td>
                        <td className="text-end">{d.remote_days}</td>
                        <td className="text-end">{d.meeting_events}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>

              {/* Employee Summary */}
              <div>
                <h6 className="fw-bold text-uppercase text-muted mb-2" style={{ fontSize: '0.78rem' }}>
                  Employee Summary ({(previewData.employee_summary || []).length} Team Members)
                </h6>
                <Table striped bordered size="sm" responsive className="mb-0 align-middle small">
                  <thead className="table-dark">
                    <tr>
                      <th>ID</th>
                      <th>Name</th>
                      <th>Department</th>
                      <th className="text-end">Leave (Ev / Days)</th>
                      <th className="text-end">Remote (Ev / Days)</th>
                      <th className="text-end">Meetings</th>
                      <th className="text-end">Total Events</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(previewData.employee_summary || []).map((emp) => (
                      <tr key={emp.email || emp.name}>
                        <td className="font-monospace text-muted">{emp.employee_code || '—'}</td>
                        <td className="fw-semibold">{emp.name}</td>
                        <td>{emp.department}</td>
                        <td className="text-end">
                          {emp.leave_events} ({emp.leave_days}d)
                        </td>
                        <td className="text-end">
                          {emp.remote_events} ({emp.remote_days}d)
                        </td>
                        <td className="text-end">{emp.meeting_events}</td>
                        <td className="text-end fw-bold">{emp.total_events}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </div>
          )}
        </Modal.Body>
        <Modal.Footer className="border-top pt-2 pb-2 d-print-none d-flex justify-content-between">
          <Button variant="outline-secondary" size="sm" onClick={() => setShowPreviewModal(false)}>
            Close
          </Button>
          <div className="d-flex gap-2">
            <Button
              variant="outline-primary"
              size="sm"
              onClick={() => handleExportReport('xlsx')}
              disabled={exporting}
              className="d-flex align-items-center gap-1"
            >
              <Icon name="download" size={14} /> Download Excel (.xlsx)
            </Button>
            <Button
              variant="dark"
              size="sm"
              onClick={() => window.print()}
              className="d-flex align-items-center gap-1 fw-semibold"
            >
              Print / Save as PDF
            </Button>
          </div>
        </Modal.Footer>
      </Modal>
    </div>
  )
}
