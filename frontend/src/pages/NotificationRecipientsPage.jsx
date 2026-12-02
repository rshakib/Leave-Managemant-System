import { useCallback, useEffect, useState } from 'react'
import { Alert, Badge, Button, Col, Form, Modal, Row, Spinner, Table } from 'react-bootstrap'

import api, { errorMessage } from '../api/client'
import { useAutoRefresh } from '../hooks/useAutoRefresh.js'
import { usePopupNotice } from '../hooks/usePopupNotice.js'

export default function NotificationRecipientsPage() {
  const [rows, setRows] = useState([])
  const [approverMap, setApproverMap] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = usePopupNotice()

  const [divisions, setDivisions] = useState([])
  const [departments, setDepartments] = useState([])
  const [employees, setEmployees] = useState([])

  const [filterDivision, setFilterDivision] = useState('')
  const [filterDepartment, setFilterDepartment] = useState('')
  const [onlyMissing, setOnlyMissing] = useState(false)

  const [showEdit, setShowEdit] = useState(false)
  const [editing, setEditing] = useState(null)
  const [selected, setSelected] = useState([])
  const [search, setSearch] = useState('')
  const [saving, setSaving] = useState(false)

  const loadLookups = useCallback(async () => {
    try {
      const [divisionList, departmentList, employeeList, approverList] = await Promise.all([
        api.get('/divisions'),
        api.get('/departments'),
        api.get('/employees', { params: { is_active: true } }),
        api.get('/approver-assignments'),
      ])
      setDivisions(divisionList.data)
      setDepartments(departmentList.data)
      setEmployees(employeeList.data)
      const map = {}
      ;(approverList.data ?? []).forEach((item) => {
        map[item.employee_id] = (item.approvers ?? []).map((a) => a.id)
      })
      setApproverMap(map)
    } catch (err) {
      setError(errorMessage(err, 'Could not load reference data.'))
    }
  }, [])

  const loadRows = useCallback(async () => {
    try {
      const params = {}
      if (filterDivision) params.division_id = filterDivision
      if (filterDepartment) params.department_id = filterDepartment
      if (onlyMissing) params.only_missing = true
      const { data } = await api.get('/notification-assignments', { params })
      setRows(data)
      setError('')
    } catch (err) {
      setError(errorMessage(err, 'Could not load notification recipient assignments.'))
    } finally {
      setLoading(false)
    }
  }, [filterDivision, filterDepartment, onlyMissing])

  useEffect(() => {
    loadLookups()
  }, [loadLookups])

  useEffect(() => {
    loadRows()
  }, [loadRows])

  useAutoRefresh(() => {
    loadRows()
  })

  const divisionName = (id) =>
    divisions.find((division) => division.id === id)?.name ?? `#${id}`
  const departmentName = (id) =>
    departments.find((department) => department.id === id)?.name ?? `#${id}`

  const openEdit = (row) => {
    setEditing(row)
    setSelected((row.recipients ?? []).map((r) => r.id))
    setSearch('')
    setError('')
    setNotice('')
    setShowEdit(true)
  }

  const toggle = (id, checked) => {
    setSelected((current) =>
      checked ? [...current, id] : current.filter((item) => item !== id),
    )
  }

  const copyFromApprovers = () => {
    if (!editing) return
    const approverIds = approverMap[editing.employee_id] ?? []
    setSelected((current) => Array.from(new Set([...current, ...approverIds])))
  }

  const save = async (event) => {
    event.preventDefault()
    setSaving(true)
    setError('')
    setNotice('')
    try {
      await api.put(`/employees/${editing.employee_id}/notification-recipients`, {
        recipient_ids: selected,
      })
      setShowEdit(false)
      setNotice('Notification recipients updated.')
      await loadRows()
    } catch (err) {
      setError(errorMessage(err, 'Could not save notification recipients.'))
    } finally {
      setSaving(false)
    }
  }

  const candidates = employees
    .filter((employee) => employee.id !== editing?.employee_id)
    .filter((employee) => {
      const query = search.trim().toLowerCase()
      if (!query) return true
      return (
        employee.full_name.toLowerCase().includes(query) ||
        employee.employee_code.toLowerCase().includes(query) ||
        (employee.email ?? '').toLowerCase().includes(query)
      )
    })

  const visibleDepartments = filterDivision
    ? departments.filter((d) => String(d.division_id) === String(filterDivision))
    : departments

  const editingApproverIds = editing ? approverMap[editing.employee_id] ?? [] : []

  return (
    <>
      <div className="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-3">
        <div>
          <h1 className="h3 mb-1">Leave Notification Recipients</h1>
          <p className="text-muted small mb-0">
            Configure multiple team members or managers per employee to receive email notices whenever they submit a leave request in the app or add a leave event on Google Calendar.
          </p>
        </div>
        <Badge bg="info" text="dark" className="px-2 py-1">
          Demo Safe Mode (Console Outbox)
        </Badge>
      </div>

      {error && (
        <Alert variant="danger" dismissible onClose={() => setError('')}>
          {error}
        </Alert>
      )}
      {notice && (
        <Alert variant="success" dismissible onClose={() => setNotice('')}>
          {notice}
        </Alert>
      )}

      <Row className="g-2 mb-3 align-items-end">
        <Col sm={4} md={3}>
          <Form.Label className="small">Division</Form.Label>
          <Form.Select
            size="sm"
            value={filterDivision}
            onChange={(e) => {
              setFilterDivision(e.target.value)
              setFilterDepartment('')
            }}
          >
            <option value="">All divisions</option>
            {divisions.map((division) => (
              <option key={division.id} value={division.id}>
                {division.name}
              </option>
            ))}
          </Form.Select>
        </Col>
        <Col sm={4} md={3}>
          <Form.Label className="small">Department</Form.Label>
          <Form.Select
            size="sm"
            value={filterDepartment}
            onChange={(e) => setFilterDepartment(e.target.value)}
          >
            <option value="">All departments</option>
            {visibleDepartments.map((department) => (
              <option key={department.id} value={department.id}>
                {department.name}
              </option>
            ))}
          </Form.Select>
        </Col>
        <Col sm={4} md={4}>
          <Form.Check
            type="checkbox"
            id="only-missing-recipients"
            label="Only show employees with no recipients"
            checked={onlyMissing}
            onChange={(e) => setOnlyMissing(e.target.checked)}
          />
        </Col>
      </Row>

      {loading ? (
        <div className="text-center py-5">
          <Spinner animation="border" role="status" />
        </div>
      ) : rows.length === 0 ? (
        <div className="empty-state">No employees match these filters.</div>
      ) : (
        <Table striped bordered hover responsive size="sm">
          <thead>
            <tr>
              <th>Code</th>
              <th>Employee</th>
              <th>Division</th>
              <th>Department</th>
              <th>Notification Recipients (Watchers)</th>
              <th className="text-end">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.employee_id}>
                <td>{row.employee_code}</td>
                <td>{row.employee_name}</td>
                <td>{divisionName(row.division_id)}</td>
                <td>{departmentName(row.department_id)}</td>
                <td>
                  {(row.recipients ?? []).length === 0 ? (
                    <span className="text-muted small">None assigned</span>
                  ) : (
                    row.recipients.map((rec) => (
                      <Badge
                        bg="secondary"
                        key={rec.id}
                        className="me-1 mb-1"
                        title={rec.email}
                      >
                        {rec.employee_code} — {rec.full_name}
                      </Badge>
                    ))
                  )}
                </td>
                <td className="text-end">
                  <Button
                    size="sm"
                    variant="outline-primary"
                    onClick={() => openEdit(row)}
                  >
                    Set Recipients
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}

      <Modal show={showEdit} onHide={() => setShowEdit(false)} size="lg" centered>
        <Form onSubmit={save}>
          <Modal.Header closeButton>
            <Modal.Title>
              Notification Recipients — {editing?.employee_name}
            </Modal.Title>
          </Modal.Header>
          <Modal.Body>
            <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
              <p className="text-muted small mb-0">
                Selected people will receive email alerts for both app leave requests and Google Calendar leave events.
              </p>
              {editingApproverIds.length > 0 && (
                <Button
                  size="sm"
                  variant="outline-secondary"
                  onClick={copyFromApprovers}
                >
                  + Add Assigned Approvers ({editingApproverIds.length})
                </Button>
              )}
            </div>
            <Form.Control
              size="sm"
              className="mb-2"
              placeholder="Search by name, code, or email…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <div style={{ maxHeight: 320, overflowY: 'auto' }} className="border rounded p-2">
              {candidates.length === 0 ? (
                <p className="text-muted small mb-0">No active employees match your search.</p>
              ) : (
                candidates.map((person) => (
                  <Form.Check
                    key={person.id}
                    type="checkbox"
                    id={`rec-${person.id}`}
                    className="mb-1"
                    checked={selected.includes(person.id)}
                    onChange={(e) => toggle(person.id, e.target.checked)}
                    label={
                      <span>
                        <strong>{person.employee_code}</strong> — {person.full_name}{' '}
                        <span className="text-muted small">({person.email})</span>
                        {editingApproverIds.includes(person.id) && (
                          <Badge bg="info" text="dark" className="ms-2">
                            Approver
                          </Badge>
                        )}
                      </span>
                    }
                  />
                ))
              )}
            </div>
            <div className="small text-muted mt-2">
              Selected: <strong>{selected.length}</strong> recipient(s)
            </div>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="secondary" onClick={() => setShowEdit(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? 'Saving…' : 'Save Recipients'}
            </Button>
          </Modal.Footer>
        </Form>
      </Modal>
    </>
  )
}
