import { useEffect, useState } from 'react'
import { Alert, Badge, Button, Card, Col, Row, Spinner } from 'react-bootstrap'
import { Link } from 'react-router-dom'

import api, { errorMessage } from '../api/client'
import { useAuth } from '../auth/AuthContext.jsx'
import Icon from '../components/Icon.jsx'
import MonthCalendar from '../components/MonthCalendar.jsx'
import RequestStatusBadge from '../components/RequestStatusBadge.jsx'
import { useAutoRefresh } from '../hooks/useAutoRefresh.js'

function formatDays(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '0'
  return Number.isInteger(number) ? String(number) : number.toFixed(1)
}

function dayUnit(value) {
  return Number(value) === 1 ? 'day' : 'days'
}

function formatDateLabel(iso) {
  if (!iso) return ''
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return iso
  return parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function formatDateRange(start, end) {
  if (!start) return ''
  const s = formatDateLabel(start)
  if (!end || end === start) return s
  return `${s} – ${formatDateLabel(end)}`
}

function greetingFor(date) {
  const hour = date.getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

function Stat({ icon, tint, label, value, hint, to }) {
  const isHex = tint?.startsWith?.('#')
  const body = (
    <div className="lms-stat">
      <span
        className="lms-stat__icon"
        style={{
          background: isHex ? `${tint}14` : tint,
          color: tint,
          border: isHex ? `1px solid ${tint}26` : undefined,
        }}
      >
        <Icon name={icon} size={20} />
      </span>
      <div>
        <div className="lms-stat__label">{label}</div>
        <div className="lms-stat__value">{value}</div>
        {hint && <div className="lms-stat__hint">{hint}</div>}
      </div>
    </div>
  )
  return to ? (
    <Link to={to} className="lms-stat-link">
      {body}
    </Link>
  ) : (
    body
  )
}

export default function HomePage() {
  const { user } = useAuth()
  const roles = user?.roles ?? []
  const isAdmin = roles.includes('ADMIN')
  const isApprover = roles.includes('APPROVER')
  const isEmployee = roles.includes('EMPLOYEE')

  // Date text is built once in an effect (never during render).
  const [clock, setClock] = useState({ greeting: '', today: '' })
  const [reloadKey, setReloadKey] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [balances, setBalances] = useState([])
  const [myRequests, setMyRequests] = useState([])
  const [approvers, setApprovers] = useState([])
  const [activeYear, setActiveYear] = useState(null)
  const [pendingApprovals, setPendingApprovals] = useState(0)
  const [inboxItems, setInboxItems] = useState([])
  const [openRequests, setOpenRequests] = useState([])

  useEffect(() => {
    const now = new Date()
    setClock({
      greeting: greetingFor(now),
      today: now.toLocaleDateString(undefined, {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
        year: 'numeric',
      }),
    })
  }, [])

  useEffect(() => {
    let cancelled = false

    const load = async () => {
      // allSettled: one failing call must not blank the whole dashboard.
      const [balanceRes, requestRes, approverRes, yearRes, countRes, inboxRes] =
        await Promise.allSettled([
          api.get('/leave-balances/me'),
          api.get('/leave-requests/me', { params: { limit: 5 } }),
          api.get('/approvers/me'),
          api.get('/leave-years'),
          isApprover ? api.get('/approvals/inbox/count') : Promise.resolve(null),
          isApprover ? api.get('/approvals/inbox') : Promise.resolve(null),
        ])
      if (cancelled) return

      if (balanceRes.status === 'fulfilled') setBalances(balanceRes.value.data)
      if (requestRes.status === 'fulfilled') setMyRequests(requestRes.value.data)
      if (approverRes.status === 'fulfilled') setApprovers(approverRes.value.data)
      if (yearRes.status === 'fulfilled') {
        setActiveYear(yearRes.value.data.find((year) => year.is_active) ?? null)
      }
      if (countRes.status === 'fulfilled' && countRes.value) {
        const d = countRes.value.data
        setPendingApprovals(d.total ?? ((d.pending ?? 0) + (d.early_returns ?? 0)))
      }
      if (inboxRes.status === 'fulfilled' && inboxRes.value) {
        const items = Array.isArray(inboxRes.value.data)
          ? inboxRes.value.data
          : inboxRes.value.data?.items ?? []
        setInboxItems(items.slice(0, 2))
      } else if (!isApprover) {
        setInboxItems([])
      }

      if (isAdmin) {
        try {
          const { data } = await api.get('/leave-requests', {
            params: { status: 'PENDING', limit: 5 },
          })
          if (!cancelled) setOpenRequests(data)
        } catch {
          // the dashboard is still useful without this list
        }
      }

      const failed = [balanceRes, requestRes].find((r) => r.status === 'rejected')
      if (failed) {
        setError(errorMessage(failed.reason, 'Could not load your dashboard.'))
      }
      setLoading(false)
    }

    load()
    return () => {
      cancelled = true
    }
  }, [isAdmin, isApprover, reloadKey])

  const totalAvailable = balances.reduce(
    (sum, balance) => sum + Number(balance.available ?? 0),
    0,
  )
  const totalUsed = balances.reduce(
    (sum, balance) => sum + Number(balance.used ?? 0),
    0,
  )
  const pendingMine = myRequests.filter((r) => r.status === 'PENDING').length

  // Live view: reload after any change, when the tab returns, or on the poll.
  useAutoRefresh(() => setReloadKey((key) => key + 1), { intervalMs: 60000 })

  if (loading) {
    return (
      <div className="text-center py-5">
        <Spinner animation="border" role="status" />
      </div>
    )
  }

  return (
    <>
      {error && (
        <Alert variant="danger" dismissible onClose={() => setError('')}>
          {error}
        </Alert>
      )}

      {/* --- calm welcome header ---------------------------------------- */}
      <Card className="mb-3 lms-hero">
        <Card.Body className="py-3 px-4 d-flex flex-wrap justify-content-between align-items-center gap-3">
          <div>
            <div className="lms-hero__meta">
              <span>{clock.today}</span>
              <span className="lms-hero__year-pill">
                {activeYear ? `Leave Year ${activeYear.name}` : 'No active leave year'}
              </span>
            </div>
            <div className="d-flex flex-wrap align-items-center gap-2">
              <h2 className="h4 mb-0">
                {clock.greeting}, {user?.full_name?.split(' ')[0] ?? 'there'}
              </h2>
              {roles.map((role) => (
                <span key={role} className="lms-role-pill">
                  {role.toLowerCase()}
                </span>
              ))}
            </div>
          </div>

          <div className="d-flex flex-wrap gap-2">
            {isEmployee && (
              <Button as={Link} to="/leave-requests/new">
                <Icon name="plus" size={16} className="me-1" />
                Request leave
              </Button>
            )}
            {isApprover && (
              <Button
                as={Link}
                to="/approvals"
                variant="outline-secondary"
              >
                <Icon name="check" size={16} className="me-1" />
                Approvals
                {pendingApprovals > 0 && (
                  <Badge bg="warning" text="dark" className="ms-2">
                    {pendingApprovals}
                  </Badge>
                )}
              </Button>
            )}
          </div>
        </Card.Body>
      </Card>

      {/* --- single tidy approval strip when action is needed ----------- */}
      {isApprover && pendingApprovals > 0 && (
        <Card className="mb-3 lms-action-banner">
          <Card.Body className="py-2 px-3 d-flex flex-wrap justify-content-between align-items-center gap-3">
            <div className="d-flex align-items-center gap-3">
              <span className="lms-action-banner__icon">
                <Icon name="alertCircle" size={18} />
              </span>
              <div>
                <div className="fw-semibold text-dark small">
                  {pendingApprovals} leave request{pendingApprovals === 1 ? '' : 's'} waiting for your decision
                </div>
                {inboxItems.length > 0 && (
                  <div className="small text-muted">
                    {inboxItems
                      .map((item) => {
                        const req = item.leave_request ?? item
                        const name = item.employee_name ?? req.employee_name ?? 'Employee'
                        const lt = item.leave_type_code ?? req.leave_type_code ?? item.leave_type_name ?? 'Leave'
                        const range = formatDateRange(
                          req.start_date ?? item.start_date,
                          req.end_date ?? item.end_date,
                        )
                        return `${name} (${lt}${range ? ` · ${range}` : ''})`
                      })
                      .join('  •  ')}
                  </div>
                )}
              </div>
            </div>
            <Button as={Link} to="/approvals" size="sm" variant="primary">
              Review inbox →
            </Button>
          </Card.Body>
        </Card>
      )}

      {/* --- summary metrics -------------------------------------------- */}
      <Row className="g-3 mb-3">
        <Col sm={6} xl={3}>
          <Stat
            icon="balance"
            tint="#f97316"
            label="Available days"
            value={formatDays(totalAvailable)}
            hint={`across ${balances.length} leave type${balances.length === 1 ? '' : 's'}`}
            to="/my-balances"
          />
        </Col>
        <Col sm={6} xl={3}>
          <Stat
            icon="calendar"
            tint="#475569"
            label="Days used"
            value={formatDays(totalUsed)}
            hint={activeYear ? `in ${activeYear.name}` : 'no active year'}
          />
        </Col>
        <Col sm={6} xl={3}>
          <Stat
            icon="list"
            tint="#d97706"
            label="My pending"
            value={pendingMine}
            hint={pendingMine === 0 ? 'all caught up' : 'awaiting approval'}
            to="/my-requests"
          />
        </Col>
        {isApprover ? (
          <Col sm={6} xl={3}>
            <Stat
              icon="check"
              tint="#dc2626"
              label="Waiting for me"
              value={pendingApprovals}
              hint={pendingApprovals === 0 ? 'inbox clear' : 'to review'}
              to="/approvals"
            />
          </Col>
        ) : (
          <Col sm={6} xl={3}>
            <Stat
              icon="users"
              tint="#0d9488"
              label="My approvers"
              value={approvers.length}
              hint={approvers.length === 1 ? 'assigned reviewer' : 'assigned reviewers'}
            />
          </Col>
        )}
      </Row>

      {/* --- calendar + balances/approvers ------------------------------- */}
      <Row className="g-3 mb-3 align-items-stretch">
        <Col xl={7}>
          <MonthCalendar />
        </Col>

        <Col xl={5} className="d-flex flex-column gap-3">
          <Card className="flex-grow-1">
            <Card.Header className="d-flex justify-content-between align-items-center">
              <span>My leave balances</span>
              <Button as={Link} to="/my-balances" size="sm" variant="outline-secondary">
                Details
              </Button>
            </Card.Header>
            <Card.Body>
              {balances.length === 0 ? (
                <div className="empty-state">
                  No leave assigned for the active year yet.
                </div>
              ) : (
                <div className="lms-balance-list">
                  {balances.map((balance) => {
                    const avail = Math.max(0, Number(balance.available ?? 0))
                    const used = Math.max(0, Number(balance.used ?? 0))
                    const pending = Math.max(0, Number(balance.pending ?? 0))
                    const total = Math.max(avail + used + pending, 1)
                    const availPct = (avail / total) * 100
                    const pendingPct = (pending / total) * 100
                    return (
                      <div key={balance.id} className="lms-balance-item">
                        <div className="d-flex justify-content-between align-items-baseline gap-2">
                          <div>
                            <span className="fw-semibold text-dark">{balance.leave_type_code}</span>
                            <span className="text-muted small"> · {balance.leave_type_name}</span>
                          </div>
                          <div className="text-end small">
                            <span className="fw-bold text-dark">{formatDays(avail)}</span>
                            <span className="text-muted"> avail</span>
                            {pending > 0 && (
                              <span className="text-warning-emphasis ms-2">
                                · {formatDays(pending)} pend
                              </span>
                            )}
                            {used > 0 && (
                              <span className="text-muted ms-2">· {formatDays(used)} used</span>
                            )}
                          </div>
                        </div>
                        <div className="lms-balance-bar" aria-hidden="true">
                          <div className="lms-balance-bar__avail" style={{ width: `${availPct}%` }} />
                          <div className="lms-balance-bar__pending" style={{ width: `${pendingPct}%` }} />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </Card.Body>
          </Card>

          <Card>
            <Card.Header>Who approves my leave</Card.Header>
            <Card.Body>
              {approvers.length === 0 ? (
                <div className="text-muted small">
                  No approver assigned yet — contact HR/Admin before submitting leave.
                </div>
              ) : (
                <div className="d-flex flex-wrap gap-2">
                  {approvers.map((approver) => (
                    <span key={approver.id} className="lms-approver-pill">
                      <span>{approver.full_name}</span>
                      {approver.is_supervisor && (
                        <span className="lms-approver-pill__tag">Supervisor</span>
                      )}
                    </span>
                  ))}
                </div>
              )}
            </Card.Body>
          </Card>
        </Col>
      </Row>

      {/* --- recent activity -------------------------------------------- */}
      <Row className="g-3">
        <Col xl={isAdmin ? 6 : 12}>
          <Card className="h-100">
            <Card.Header className="d-flex justify-content-between align-items-center">
              <span>My recent requests</span>
              <Button as={Link} to="/my-requests" size="sm" variant="outline-secondary">
                View all
              </Button>
            </Card.Header>
            <Card.Body>
              {myRequests.length === 0 ? (
                <div className="empty-state">
                  No leave requests yet.{' '}
                  {isEmployee && <Link to="/leave-requests/new">Create your first request</Link>}
                </div>
              ) : (
                <ul className="lms-feed">
                  {myRequests.map((request) => (
                    <li key={request.id}>
                      <Link to={`/leave-requests/${request.id}`} className="lms-feed__link">
                        <div className="lms-feed__main">
                          <span className="fw-semibold text-dark">{request.leave_type_code}</span>
                          <span className="text-muted small">
                            {formatDateRange(request.start_date, request.end_date)} ·{' '}
                            {formatDays(request.chargeable_days)} {dayUnit(request.chargeable_days)}
                          </span>
                        </div>
                        <RequestStatusBadge status={request.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card.Body>
          </Card>
        </Col>

        {isAdmin && (
          <Col xl={6}>
            <Card className="h-100">
              <Card.Header className="d-flex justify-content-between align-items-center">
                <span>Team requests waiting for approval</span>
                <Button
                  as={Link}
                  to="/admin/leave-requests"
                  size="sm"
                  variant="outline-secondary"
                >
                  All requests
                </Button>
              </Card.Header>
              <Card.Body>
                {openRequests.length === 0 ? (
                  <div className="empty-state">All team requests are up to date.</div>
                ) : (
                  <ul className="lms-feed">
                    {openRequests.map((request) => (
                      <li key={request.id}>
                        <Link to={`/leave-requests/${request.id}`} className="lms-feed__link">
                          <div className="lms-feed__main">
                            <span className="fw-semibold text-dark">
                              {request.employee_name ?? request.employee_code}
                            </span>
                            <span className="text-muted small">
                              {request.leave_type_code} ·{' '}
                              {formatDateRange(request.start_date, request.end_date)}
                            </span>
                          </div>
                          <span className="small fw-semibold text-muted">
                            {formatDays(request.chargeable_days)} {dayUnit(request.chargeable_days)}
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </Card.Body>
            </Card>
          </Col>
        )}
      </Row>
    </>
  )
}
