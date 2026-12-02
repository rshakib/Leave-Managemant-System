import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Form,
  Row,
  Spinner,
  Table,
} from 'react-bootstrap'

import api, { errorMessage } from '../api/client'
import { usePopupNotice } from '../hooks/usePopupNotice.js'

const HOLIDAY_TYPES = ['PUBLIC', 'COMPANY', 'OPTIONAL']

export default function GoogleHolidaySyncCard({ yearId, onImported }) {
  const [statusInfo, setStatusInfo] = useState(null)
  const [calendarId, setCalendarId] = useState('')
  const [defaultType, setDefaultType] = useState('PUBLIC')
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [importing, setImporting] = useState(false)
  const [preview, setPreview] = useState(null)
  const [rows, setRows] = useState([])
  const [syncError, setSyncError] = useState('')
  const [syncNotice, setSyncNotice] = usePopupNotice()

  const loadStatus = useCallback(async () => {
    try {
      const { data } = await api.get('/holidays/google-sync/status')
      setStatusInfo(data)
      setCalendarId((cur) => cur || data.default_holiday_calendar_id || '')
    } catch {
      setStatusInfo(null)
    }
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  useEffect(() => {
    setPreview(null)
    setRows([])
    setSyncNotice('')
    setSyncError('')
  }, [yearId, setSyncNotice])

  const handlePreview = async (event) => {
    event.preventDefault()
    if (!yearId) return
    setLoadingPreview(true)
    setSyncError('')
    setSyncNotice('')
    try {
      const { data } = await api.get('/holidays/google-sync/preview', {
        params: {
          leave_year_id: yearId,
          calendar_id: calendarId.trim() || undefined,
          default_type: defaultType,
        },
      })
      setPreview(data)
      setRows(
        data.items.map((item, idx) => ({
          ...item,
          key: `${item.date}-${idx}`,
          checked: Boolean(item.selected_by_default),
        })),
      )
    } catch (err) {
      setSyncError(errorMessage(err, 'Could not fetch events from Google Calendar.'))
      setPreview(null)
      setRows([])
    } finally {
      setLoadingPreview(false)
    }
  }

  const updateRow = (key, patch) => {
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    )
  }

  const selectPreset = (mode) => {
    setRows((current) => {
      const seenDates = new Set()
      return current.map((row) => {
        if (row.already_exists) return { ...row, checked: false }
        if (mode === 'none') return { ...row, checked: false }
        const want = mode === 'all' ? true : row.type !== 'OPTIONAL'
        if (!want || seenDates.has(row.date)) {
          return { ...row, checked: false }
        }
        seenDates.add(row.date)
        return { ...row, checked: true }
      })
    })
  }

  const selectedRows = rows.filter((row) => row.checked && !row.already_exists)

  const handleImport = async () => {
    if (!selectedRows.length || !yearId) return
    setImporting(true)
    setSyncError('')
    setSyncNotice('')
    try {
      const { data } = await api.post('/holidays/google-sync/import', {
        leave_year_id: Number(yearId),
        calendar_id: preview?.calendar_id || calendarId.trim(),
        items: selectedRows.map((row) => ({
          date: row.date,
          title: row.title,
          type: row.type,
        })),
      })
      setSyncNotice(
        `Imported ${data.created} holiday(s) from Google Calendar${
          data.skipped ? ` (${data.skipped} skipped)` : ''
        }.`,
      )
      await onImported?.()
      const refreshed = await api.get('/holidays/google-sync/preview', {
        params: {
          leave_year_id: yearId,
          calendar_id: preview?.calendar_id || calendarId.trim() || undefined,
          default_type: defaultType,
        },
      })
      setPreview(refreshed.data)
      setRows(
        refreshed.data.items.map((item, idx) => ({
          ...item,
          key: `${item.date}-${idx}`,
          checked: Boolean(item.selected_by_default),
        })),
      )
    } catch (err) {
      setSyncError(errorMessage(err, 'Could not import selected holidays.'))
    } finally {
      setImporting(false)
    }
  }

  if (!statusInfo) return null

  return (
    <Card className="mt-4">
      <Card.Header className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <span className="fw-semibold">Sync from Google Calendar (read-only)</span>
        <Badge bg={statusInfo.configured ? 'success' : 'secondary'}>
          {statusInfo.configured ? 'Service account ready' : 'Not configured'}
        </Badge>
      </Card.Header>
      <Card.Body>
        {!statusInfo.configured ? (
          <Alert variant="secondary" className="mb-0">
            Mount a Google service-account JSON and set{' '}
            <code>GOOGLE_CALENDAR_CREDENTIALS_FILE</code> to preview and import holidays
            from Google Calendar.
          </Alert>
        ) : (
          <>
            <p className="text-muted small mb-3">
              Reads events with <code>calendar.readonly</code>. For a private or company
              calendar, share it (&ldquo;See all event details&rdquo;) with{' '}
              <code>{statusInfo.service_account_email}</code>.
            </p>

            {syncError && (
              <Alert variant="danger" dismissible onClose={() => setSyncError('')}>
                {syncError}
              </Alert>
            )}
            {syncNotice && (
              <Alert variant="success" dismissible onClose={() => setSyncNotice('')}>
                {syncNotice}
              </Alert>
            )}

            <Form onSubmit={handlePreview} className="mb-3">
              <Row className="g-2 align-items-end">
                <Col md={6}>
                  <Form.Group controlId="gcalHolidayCalendarId">
                    <Form.Label className="small mb-1">Google Calendar ID</Form.Label>
                    <Form.Control
                      value={calendarId}
                      onChange={(event) => setCalendarId(event.target.value)}
                      placeholder={statusInfo.default_holiday_calendar_id}
                      required
                    />
                  </Form.Group>
                </Col>
                <Col md={3}>
                  <Form.Group controlId="gcalDefaultHolidayType">
                    <Form.Label className="small mb-1">Default type</Form.Label>
                    <Form.Select
                      value={defaultType}
                      onChange={(event) => setDefaultType(event.target.value)}
                    >
                      {HOLIDAY_TYPES.map((type) => (
                        <option key={type} value={type}>
                          {type}
                        </option>
                      ))}
                    </Form.Select>
                  </Form.Group>
                </Col>
                <Col md={3} className="d-flex gap-2">
                  <Button type="submit" disabled={loadingPreview || !yearId}>
                    {loadingPreview ? (
                      <>
                        <Spinner size="sm" animation="border" className="me-1" />
                        Loading...
                      </>
                    ) : (
                      'Preview events'
                    )}
                  </Button>
                  {calendarId !== statusInfo.default_holiday_calendar_id && (
                    <Button
                      type="button"
                      variant="outline-secondary"
                      size="sm"
                      onClick={() => setCalendarId(statusInfo.default_holiday_calendar_id)}
                    >
                      Reset
                    </Button>
                  )}
                </Col>
              </Row>
            </Form>

            {preview && (
              <>
                <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
                  <div className="small text-muted">
                    <strong>{preview.calendar_summary || preview.calendar_id}</strong> ·{' '}
                    {rows.filter((r) => !r.already_exists).length} new,{' '}
                    {rows.filter((r) => r.already_exists).length} already added
                  </div>
                  <div className="d-flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="outline-secondary"
                      onClick={() => selectPreset('public')}
                    >
                      Select public only
                    </Button>
                    <Button
                      size="sm"
                      variant="outline-secondary"
                      onClick={() => selectPreset('all')}
                    >
                      Select all new
                    </Button>
                    <Button
                      size="sm"
                      variant="outline-secondary"
                      onClick={() => selectPreset('none')}
                    >
                      Clear
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={importing || selectedRows.length === 0}
                      onClick={handleImport}
                    >
                      {importing
                        ? 'Importing...'
                        : `Import selected (${selectedRows.length})`}
                    </Button>
                  </div>
                </div>

                {rows.length === 0 ? (
                  <Alert variant="light" className="border mb-0">
                    No Google Calendar events found inside the selected leave year.
                  </Alert>
                ) : (
                  <div style={{ maxHeight: 360, overflowY: 'auto' }}>
                    <Table size="sm" responsive hover className="align-middle mb-0">
                      <thead className="sticky-top bg-white">
                        <tr>
                          <th style={{ width: 36 }} />
                          <th style={{ width: 120 }}>Date</th>
                          <th>Title</th>
                          <th style={{ width: 145 }}>Type</th>
                          <th style={{ width: 160 }}>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row) => (
                          <tr
                            key={row.key}
                            className={row.already_exists ? 'table-light text-muted' : ''}
                          >
                            <td>
                              <Form.Check
                                type="checkbox"
                                checked={row.checked}
                                disabled={row.already_exists}
                                onChange={(event) =>
                                  updateRow(row.key, { checked: event.target.checked })
                                }
                              />
                            </td>
                            <td className="text-nowrap">{row.date}</td>
                            <td>
                              {row.already_exists ? (
                                <span>{row.title}</span>
                              ) : (
                                <Form.Control
                                  size="sm"
                                  value={row.title}
                                  maxLength={150}
                                  onChange={(event) =>
                                    updateRow(row.key, { title: event.target.value })
                                  }
                                />
                              )}
                            </td>
                            <td>
                              {row.already_exists ? (
                                <span>{row.type}</span>
                              ) : (
                                <Form.Select
                                  size="sm"
                                  value={row.type}
                                  onChange={(event) =>
                                    updateRow(row.key, { type: event.target.value })
                                  }
                                >
                                  {HOLIDAY_TYPES.map((t) => (
                                    <option key={t} value={t}>
                                      {t}
                                    </option>
                                  ))}
                                </Form.Select>
                              )}
                            </td>
                            <td>
                              {row.already_exists ? (
                                <Badge bg="secondary" title={row.existing_title || undefined}>
                                  Already added
                                </Badge>
                              ) : row.duplicate_in_batch ? (
                                <Badge bg="warning" text="dark">
                                  Same-date event
                                </Badge>
                              ) : row.type === 'OPTIONAL' ? (
                                <Badge bg="info" text="dark">
                                  Observance / Optional
                                </Badge>
                              ) : (
                                <Badge bg="success">New</Badge>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </div>
                )}
              </>
            )}
          </>
        )}
      </Card.Body>
    </Card>
  )
}
