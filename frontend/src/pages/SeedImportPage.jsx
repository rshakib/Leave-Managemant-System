import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Form,
  Modal,
  Row,
  Spinner,
} from 'react-bootstrap'

import api, { errorMessage } from '../api/client'
import { useAuth } from '../auth/AuthContext.jsx'
import Icon from '../components/Icon'
import { usePopupNotice } from '../hooks/usePopupNotice.js'
import { showErrorPopup } from '../utils/errorPopup'

function formatFileSize(bytes) {
  if (!bytes) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function KpiCard({ icon, tint, label, value }) {
  return (
    <div className="lms-stat h-100">
      <span
        className="lms-stat__icon"
        style={{
          background: `${tint}14`,
          color: tint,
          border: `1px solid ${tint}26`,
        }}
      >
        <Icon name={icon} size={19} />
      </span>
      <div>
        <div className="lms-stat__label">{label}</div>
        <div className="lms-stat__value" style={{ fontSize: '1.25rem' }}>{value}</div>
      </div>
    </div>
  )
}

export default function SeedImportPage() {
  const { user } = useAuth()
  const isSuperAdmin = Boolean(user?.is_super_admin)
  const canFetchPasswords = Boolean(user?.is_super_admin || user?.can_import_data)
  const fileInputRef = useRef(null)
  const [statusData, setStatusData] = useState(null)
  const [loadingStatus, setLoadingStatus] = useState(true)
  const [, setError] = useState('')
  const [, setNotice] = usePopupNotice()

  const [selectedFile, setSelectedFile] = useState(null)
  const [dragActive, setDragActive] = useState(false)
  const [importKind, setImportKind] = useState('auto')
  const [activeAction, setActiveAction] = useState('')
  const running = Boolean(activeAction)
  const [downloadingTemplate, setDownloadingTemplate] = useState('')
  const [result, setResult] = useState(null)
  const [remoteDbUrl, setRemoteDbUrl] = useState('')
  const [adminCandidates, setAdminCandidates] = useState([])
  const [adminIds, setAdminIds] = useState([])
  const [savingAdmins, setSavingAdmins] = useState(false)
  const [adminSearch, setAdminSearch] = useState('')

  const loadAdmins = useCallback(async () => {
    if (!isSuperAdmin) return
    try {
      const { data } = await api.get('/admin/seed/admins')
      setAdminCandidates((data?.employees || []).filter((e) => !e.is_super_admin))
      setAdminIds(data?.admin_ids || [])
    } catch {
      setAdminCandidates([])
      setAdminIds([])
    }
  }, [isSuperAdmin])

  const loadStatus = useCallback(async () => {
    try {
      const { data } = await api.get('/admin/seed/status')
      setStatusData(data)
      await loadAdmins()
    } catch (err) {
      setError(errorMessage(err, 'Could not load seed status.'))
    } finally {
      setLoadingStatus(false)
    }
  }, [loadAdmins])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  const toggleAdmin = (empId) => {
    setAdminIds((prev) =>
      prev.includes(empId) ? prev.filter((id) => id !== empId) : [...prev, empId],
    )
  }

  const saveAdmins = async () => {
    setSavingAdmins(true)
    setNotice('')
    try {
      const { data } = await api.put('/admin/seed/admins', { employee_ids: adminIds })
      setAdminIds(data?.admin_ids || [])
      setNotice('Admin roles updated successfully.')
    } catch (err) {
      setError(errorMessage(err, 'Could not update Admin roles.'))
    } finally {
      setSavingAdmins(false)
    }
  }

  const handleFilePick = (file) => {
    if (!file) return
    const lower = (file.name || '').toLowerCase()
    if (!lower.endsWith('.xlsx') && !lower.endsWith('.csv')) {
      const msg = 'Please select a valid Excel (.xlsx) or CSV (.csv) file.'
      setError(msg)
      showErrorPopup(msg, { title: 'Invalid File' })
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      const msg = 'File exceeds 5 MB upload limit. Please upload a smaller .xlsx or .csv file.'
      setError(msg)
      showErrorPopup(msg, { title: 'File Too Large' })
      return
    }
    setError('')
    setNotice('')
    setSelectedFile(file)
    setResult(null)
  }

  const clearFile = () => {
    setSelectedFile(null)
    setResult(null)
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const downloadTemplate = async (format, kind = 'all') => {
    const key = `${format}-${kind}`
    setDownloadingTemplate(key)
    setError('')
    try {
      const response = await api.get('/admin/seed/template', {
        params: { format, kind },
        responseType: 'blob',
      })
      const disposition = response.headers['content-disposition'] ?? ''
      const match = /filename="?([^";]+)"?/.exec(disposition)
      const filename = match ? match[1] : `lms-seed-${kind}.${format}`

      const url = window.URL.createObjectURL(response.data)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (err) {
      setError(errorMessage(err, 'Could not download seed template.'))
    } finally {
      setDownloadingTemplate('')
    }
  }

  const runFileImport = async (dryRun) => {
    if (!selectedFile) {
      const msg = 'Please choose an Excel (.xlsx) or CSV (.csv) file first.'
      setError(msg)
      showErrorPopup(msg, { title: 'No File Selected' })
      return
    }
    setActiveAction(dryRun ? 'file-dry' : 'file-import')
    setError('')
    setNotice('')
    setResult(null)
    try {
      const formData = new FormData()
      formData.append('file', selectedFile)
      formData.append('import_kind', importKind)
      formData.append('dry_run', dryRun ? 'true' : 'false')

      const { data } = await api.post('/admin/seed/import', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setResult(data)
      if (dryRun) {
        setNotice('Validation preview complete — no changes were written to the database.')
      } else {
        setNotice('Data import completed successfully.')
        await loadStatus()
      }
    } catch (err) {
      setError(errorMessage(err, 'Data import failed.'))
    } finally {
      setActiveAction('')
    }
  }

  const runRemoteSync = async (dryRun) => {
    const customUrl = remoteDbUrl.trim()
    if (!statusData?.remote_db_configured && !customUrl) {
      showErrorPopup(
        'Please paste the Remote HR PostgreSQL URL (or set REMOTE_HR_DATABASE_URL on the server).',
        { title: 'Remote DB URL Required' },
      )
      return
    }
    setActiveAction(dryRun ? 'remote-dry' : 'remote-seed')
    setError('')
    setNotice('')
    setResult(null)
    try {
      const { data } = await api.post(
        '/admin/seed/remote-sync',
        customUrl ? { remote_db_url: customUrl } : null,
        {
          params: { dry_run: dryRun },
        },
      )
      setResult(data)
      if (dryRun) {
        const sheets = (data?.sheets_detected || []).join(', ')
        setNotice(
          `Remote HR DB dry-run preview complete — no changes were written.${sheets ? `\n\nDetected: ${sheets}\nWill update/insert: ${data?.departments_created ?? 0} dept(s), ${data?.employees_inserted ?? 0} new / ${data?.employees_updated ?? 0} updated employee(s), ${data?.balances_created ?? 0} new / ${data?.balances_updated ?? 0} updated balance(s), ${data?.requests_created ?? 0} request(s).` : ''}`,
        )
      } else {
        setNotice('Synchronized directly from Remote HR Database.')
        await loadStatus()
      }
    } catch (err) {
      setError(errorMessage(err, 'Remote HR database sync failed.'))
    } finally {
      setActiveAction('')
    }
  }

  return (
    <div className="container-fluid py-2 px-1 px-md-2">
      {/* Page Header */}
      <div className="d-flex flex-wrap justify-content-between align-items-start gap-2 pb-3 mb-3 border-bottom">
        <div>
          <div className="d-flex align-items-center gap-2">
            <h1 className="h4 mb-0 fw-bold">HR Data Import</h1>
            <Badge bg="dark" className="fw-medium">Admin / HR</Badge>
          </div>
          <p className="text-muted small mb-0 mt-1">
            Bulk-import employees, departments, reporting managers, leave quotas, and leave requests directly from Excel or CSV exports.
          </p>
        </div>
        <div className="d-flex align-items-center gap-2">
          <Badge
            bg={statusData?.remote_db_configured ? 'success-subtle' : 'light'}
            text={statusData?.remote_db_configured ? 'success' : 'secondary'}
            className="border px-2 py-1 fw-medium"
          >
            {statusData?.remote_db_configured ? 'Remote DB Connected' : 'File Import Mode'}
          </Badge>
        </div>
      </div>

      {/* KPI Metrics Row */}
      {loadingStatus ? (
        <div className="small text-muted d-flex align-items-center gap-2 mb-3">
          <Spinner size="sm" animation="border" /> Loading current database metrics…
        </div>
      ) : statusData ? (
        <Row className="g-2 mb-3">
          <Col xs={6} md={4} xl>
            <KpiCard
              icon="calendar"
              tint="#f79020"
              label="Active Leave Year"
              value={statusData.active_leave_year || '—'}
            />
          </Col>
          <Col xs={6} md={4} xl>
            <KpiCard
              icon="users"
              tint="#2563eb"
              label="Employees"
              value={statusData.counts?.employees ?? 0}
            />
          </Col>
          <Col xs={6} md={4} xl>
            <KpiCard
              icon="layers"
              tint="#0d9488"
              label="Departments"
              value={statusData.counts?.departments ?? 0}
            />
          </Col>
          <Col xs={6} md={6} xl>
            <KpiCard
              icon="balance"
              tint="#7c3aed"
              label="Leave Balances"
              value={statusData.counts?.balances ?? 0}
            />
          </Col>
          <Col xs={12} md={6} xl>
            <KpiCard
              icon="list"
              tint="#475569"
              label="Leave Requests"
              value={statusData.counts?.leave_requests ?? 0}
            />
          </Col>
        </Row>
      ) : null}

      {/* Prominent 1-Click Server Seed Card (Super Admin Only) */}
      {canFetchPasswords && (
        <Card className="border-0 shadow-sm mb-3" style={{ backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0' }}>
          <Card.Body className="py-3 d-flex flex-column gap-2">
            <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
              <div className="d-flex align-items-center gap-2">
                <span
                  className="rounded-circle d-inline-flex align-items-center justify-content-center"
                  style={{ width: 28, height: 28, backgroundColor: '#dcfce7', color: '#15803d' }}
                >
                  <Icon name="refresh" size={15} />
                </span>
                <div>
                  <div className="fw-bold text-dark small">
                    1-Click Seed All Data (Employees, Passwords, Leave Balances &amp; Requests)
                  </div>
                  <div className="text-muted" style={{ fontSize: '0.76rem' }}>
                    Sync all employee details, DB passwords, quotas, and history directly from your HR PostgreSQL database.
                  </div>
                </div>
              </div>
              <Badge
                bg={statusData?.remote_db_configured ? 'success' : 'light'}
                text={statusData?.remote_db_configured ? undefined : 'dark'}
                className="border fw-medium"
              >
                {statusData?.remote_db_configured ? 'Server DB URL Ready' : 'Enter HR DB URL'}
              </Badge>
            </div>

            <div className="d-flex flex-wrap align-items-center gap-2">
              {!statusData?.remote_db_configured && (
                <Form.Control
                  size="sm"
                  type="password"
                  placeholder="postgresql://user:password@host:5432/hr_database"
                  value={remoteDbUrl}
                  onChange={(e) => setRemoteDbUrl(e.target.value)}
                  autoComplete="off"
                  className="flex-grow-1"
                  style={{ minWidth: 260 }}
                />
              )}
              <div className="d-flex gap-2 ms-auto">
                <Button
                  variant="outline-secondary"
                  size="sm"
                  disabled={running}
                  onClick={() => runRemoteSync(true)}
                >
                  {activeAction === 'remote-dry' ? 'Previewing…' : 'Preview (Dry Run)'}
                </Button>
                <Button
                  variant="success"
                  size="sm"
                  disabled={running}
                  onClick={() => runRemoteSync(false)}
                  className="fw-semibold d-flex align-items-center gap-1 px-3"
                >
                  <Icon name="refresh" size={14} />
                  {activeAction === 'remote-seed' ? 'Seeding…' : 'Seed All Data Now'}
                </Button>
              </div>
            </div>
          </Card.Body>
        </Card>
      )}

      {/* Structured Visual Result Summary (shown prominently for both Remote Seed & File Import) */}
      {result && (
        <Card className="border-0 shadow-sm mb-3">
          <Card.Body className="p-3">
            <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
              <span className="fw-bold small text-uppercase text-dark">
                {result.dry_run ? 'Dry-Run Validation Report (What Will Be Seeded)' : 'Import Summary'}
              </span>
              <Badge bg={result.dry_run ? 'info' : 'success'} text={result.dry_run ? 'dark' : undefined}>
                {result.dry_run ? 'Preview Only (Rolled Back)' : 'Committed to Database'}
              </Badge>
            </div>

            {result.sheets_detected?.length > 0 && (
              <div className="d-flex flex-wrap gap-1 mb-2">
                {result.sheets_detected.map((s) => (
                  <Badge key={s} bg="light" text="dark" className="border fw-normal">
                    {s}
                  </Badge>
                ))}
              </div>
            )}

            <Row className="g-2 mb-2">
              {[
                { label: 'Depts Created', val: result.departments_created, color: '#0d9488' },
                { label: 'Emp. Inserted', val: result.employees_inserted, color: '#2563eb' },
                { label: 'Emp. Updated', val: result.employees_updated, color: '#475569' },
                { label: 'Managers Linked', val: result.supervisors_linked, color: '#7c3aed' },
                { label: 'Balances New/Upd', val: `${result.balances_created} / ${result.balances_updated}`, color: '#d97706' },
                { label: 'Requests Added', val: result.requests_created, color: '#16a34a' },
              ].map((m) => (
                <Col key={m.label} xs={6} sm={4} md={2}>
                  <div className="p-2 rounded border bg-light text-center">
                    <div className="text-muted text-uppercase fw-semibold" style={{ fontSize: '0.64rem' }}>
                      {m.label}
                    </div>
                    <div className="fw-bold" style={{ fontSize: '1.05rem', color: m.color }}>
                      {m.val}
                    </div>
                  </div>
                </Col>
              ))}
            </Row>

            <div className="d-flex justify-content-between small text-muted px-1">
              <span>Skipped / unchanged rows: <strong>{result.rows_skipped}</strong></span>
              <span>Warnings: <strong>{result.warning_count}</strong></span>
            </div>

            {result.warnings?.length > 0 && (
              <Alert variant="warning" className="py-2 mt-2 mb-0 small">
                <div className="fw-semibold mb-1">Row Warnings:</div>
                <ul className="mb-0 ps-3">
                  {result.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </Alert>
            )}
          </Card.Body>
        </Card>
      )}

      <Row className="g-3">
        {/* Step 1: Download Template & Format Guide */}
        <Col lg={5}>
          <Card className="border-0 shadow-sm h-100">
            <Card.Header className="bg-white py-3 border-bottom d-flex align-items-center justify-content-between">
              <div className="d-flex align-items-center gap-2">
                <span
                  className="rounded-circle d-inline-flex align-items-center justify-content-center fw-bold text-white"
                  style={{ width: 22, height: 22, fontSize: '0.72rem', background: '#0f172a' }}
                >
                  1
                </span>
                <span className="fw-bold small text-uppercase text-dark" style={{ letterSpacing: '0.4px' }}>
                  Download HR Import Template
                </span>
              </div>
              <Badge bg="light" text="dark" className="border fw-normal">XLSX / CSV</Badge>
            </Card.Header>

            <Card.Body className="d-flex flex-column gap-3">
              {/* Primary Excel Workbook Download Box */}
              <div
                className="p-3 rounded-3 border"
                style={{ backgroundColor: '#fffbf5', borderColor: '#fde6c4' }}
              >
                <div className="d-flex justify-content-between align-items-start gap-2 mb-2">
                  <div>
                    <div className="fw-bold text-dark small">All-in-One HR Import Workbook (.xlsx)</div>
                    <div className="text-muted" style={{ fontSize: '0.76rem' }}>
                      Includes 3 pre-formatted tabs (Employees, Leave Balances, Leave Requests) matching your HR export format.
                    </div>
                  </div>
                </div>
                <Button
                  variant="primary"
                  size="sm"
                  className="w-100 d-flex align-items-center justify-content-center gap-2 fw-semibold"
                  disabled={Boolean(downloadingTemplate)}
                  onClick={() => downloadTemplate('xlsx', 'all')}
                >
                  <Icon name="download" size={15} />
                  {downloadingTemplate === 'xlsx-all'
                    ? 'Preparing Workbook…'
                    : 'Download Excel Template (.xlsx)'}
                </Button>
              </div>

              {/* Individual CSV Templates */}
              <div>
                <div className="small text-muted fw-semibold mb-2" style={{ fontSize: '0.75rem' }}>
                  Or download individual CSV templates:
                </div>
                <div className="d-flex flex-wrap gap-2">
                  {[
                    { kind: 'employees', label: 'Employees' },
                    { kind: 'leave_balances', label: 'Leave Balances' },
                    { kind: 'leave_requests', label: 'Leave Requests' },
                  ].map((item) => (
                    <Button
                      key={item.kind}
                      variant="outline-secondary"
                      size="sm"
                      className="flex-fill d-flex align-items-center justify-content-center gap-1"
                      style={{ fontSize: '0.78rem' }}
                      disabled={Boolean(downloadingTemplate)}
                      onClick={() => downloadTemplate('csv', item.kind)}
                    >
                      <Icon name="download" size={13} />
                      {downloadingTemplate === `csv-${item.kind}` ? '…' : item.label}
                    </Button>
                  ))}
                </div>
              </div>

              {/* Compact Import Checklist */}
              <div
                className="mt-auto p-3 rounded-3 border"
                style={{ backgroundColor: '#f8fafc', borderColor: '#e2e8f0' }}
              >
                <div
                  className="fw-bold text-dark text-uppercase mb-2"
                  style={{ fontSize: '0.7rem', letterSpacing: '0.4px' }}
                >
                  What Gets Updated
                </div>
                <div className="d-flex flex-column gap-2" style={{ fontSize: '0.76rem' }}>
                  {[
                    {
                      title: 'Employees & Managers',
                      desc: 'Creates staff profiles, departments, and reporting lines.',
                    },
                    {
                      title: 'Leave Balances',
                      desc: 'Updates annual quotas and carry-forward days.',
                    },
                    {
                      title: 'Leave Requests',
                      desc: 'Imports leave history safely without duplicates.',
                    },
                  ].map((item) => (
                    <div key={item.title} className="d-flex align-items-start gap-2 text-muted">
                      <span
                        className="rounded-circle d-inline-flex align-items-center justify-content-center flex-shrink-0 mt-1"
                        style={{ width: 16, height: 16, backgroundColor: '#dcfce7', color: '#15803d' }}
                      >
                        <Icon name="checkPlain" size={10} />
                      </span>
                      <div>
                        <span className="fw-semibold text-dark">{item.title}:</span> {item.desc}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card.Body>
          </Card>
        </Col>

        {/* Step 2: Upload & Import */}
        <Col lg={7}>
          <Card className="border-0 shadow-sm h-100">
            <Card.Header className="bg-white py-3 border-bottom d-flex align-items-center justify-content-between">
              <div className="d-flex align-items-center gap-2">
                <span
                  className="rounded-circle d-inline-flex align-items-center justify-content-center fw-bold text-white"
                  style={{ width: 22, height: 22, fontSize: '0.72rem', background: '#f79020' }}
                >
                  2
                </span>
                <span className="fw-bold small text-uppercase text-dark" style={{ letterSpacing: '0.4px' }}>
                  Upload &amp; Import Data
                </span>
              </div>
              <span className="small text-muted" style={{ fontSize: '0.75rem' }}>Max 5 MB · Up to 5,000 rows</span>
            </Card.Header>

            <Card.Body className="d-flex flex-column gap-3">
              {/* Hidden native input */}
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.csv"
                className="d-none"
                onChange={(e) => handleFilePick(e.target.files?.[0] || null)}
              />

              {/* Drag-and-Drop Zone */}
              <div
                role="button"
                tabIndex={0}
                onClick={() => fileInputRef.current?.click()}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    fileInputRef.current?.click()
                  }
                }}
                onDragOver={(e) => {
                  e.preventDefault()
                  setDragActive(true)
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault()
                  setDragActive(false)
                  handleFilePick(e.dataTransfer.files?.[0] || null)
                }}
                className="p-4 rounded-3 text-center transition-all"
                style={{
                  border: `2px dashed ${dragActive || selectedFile ? '#f79020' : '#cbd5e1'}`,
                  backgroundColor: dragActive ? '#fff7ed' : '#f8fafc',
                  cursor: 'pointer',
                }}
              >
                {!selectedFile ? (
                  <>
                    <div
                      className="mx-auto mb-2 rounded-circle d-flex align-items-center justify-content-center"
                      style={{ width: 46, height: 46, backgroundColor: '#fff', border: '1px solid #e2e8f0', color: '#f79020' }}
                    >
                      <Icon name="upload" size={20} />
                    </div>
                    <div className="fw-semibold text-dark small">
                      Drag &amp; drop your Excel (<span className="fw-bold text-dark">.xlsx</span>) or CSV (<span className="fw-bold text-dark">.csv</span>) file here
                    </div>
                    <div className="text-muted mt-1" style={{ fontSize: '0.76rem' }}>
                      or <span className="text-primary fw-semibold text-decoration-underline">click to browse</span> from your computer
                    </div>
                    <div className="text-muted mt-2" style={{ fontSize: '0.72rem' }}>
                      Supports multi-sheet .xlsx workbooks or single .csv exports
                    </div>
                  </>
                ) : (
                  <div
                    className="d-flex align-items-center justify-content-between gap-2 bg-white border rounded-3 p-2 px-3 text-start"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <div className="d-flex align-items-center gap-2 min-w-0">
                      <Badge
                        bg={selectedFile.name.toLowerCase().endsWith('.xlsx') ? 'success' : 'primary'}
                        className="text-uppercase"
                      >
                        {selectedFile.name.toLowerCase().endsWith('.xlsx') ? 'XLSX' : 'CSV'}
                      </Badge>
                      <div className="text-truncate">
                        <div className="fw-semibold text-dark small text-truncate">{selectedFile.name}</div>
                        <div className="text-muted" style={{ fontSize: '0.72rem' }}>
                          {formatFileSize(selectedFile.size)} · Ready to validate or import
                        </div>
                      </div>
                    </div>
                    <Button
                      variant="outline-secondary"
                      size="sm"
                      onClick={clearFile}
                      disabled={running}
                      title="Remove selected file"
                    >
                      Change
                    </Button>
                  </div>
                )}
              </div>

              {/* Options + Action Bar */}
              <div className="pt-1">
                <Row className="g-2 align-items-end">
                  <Col sm={6}>
                    <Form.Label className="small fw-semibold text-muted mb-1" style={{ fontSize: '0.75rem' }}>
                      Import Scope
                    </Form.Label>
                    <Form.Select
                      size="sm"
                      value={importKind}
                      onChange={(e) => setImportKind(e.target.value)}
                    >
                      <option value="auto">Auto-detect Sheets / Columns</option>
                      <option value="employees">Employees &amp; Managers Only</option>
                      <option value="leave_balances">Leave Balances Only</option>
                      <option value="leave_requests">Leave Requests Only</option>
                    </Form.Select>
                  </Col>
                  <Col sm={6} className="d-flex flex-wrap justify-content-sm-end gap-2">
                    <Button
                      variant="outline-dark"
                      size="sm"
                      disabled={running || !selectedFile}
                      onClick={() => runFileImport(true)}
                      className="fw-medium"
                    >
                      {activeAction === 'file-dry' ? 'Validating…' : 'Preview (Dry Run)'}
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={running || !selectedFile}
                      onClick={() => runFileImport(false)}
                      className="fw-semibold px-3"
                    >
                      {activeAction === 'file-import' ? (
                        <>
                          <Spinner size="sm" animation="border" className="me-1" /> Importing…
                        </>
                      ) : (
                        'Import Now'
                      )}
                    </Button>
                  </Col>
                </Row>
              </div>

              {/* Safe Idempotency Notice */}
              <div
                className="mt-auto p-2 px-3 rounded-3 border d-flex align-items-start gap-2 small text-muted"
                style={{ fontSize: '0.76rem', backgroundColor: '#f8fafc', borderColor: '#e2e8f0' }}
              >
                <span className="text-success flex-shrink-0" style={{ marginTop: 1 }}>
                  <Icon name="shield" size={14} />
                </span>
                <div>
                  <span className="fw-semibold text-dark">Safe Upsert Guarantee:</span> Re-importing updates changed employee fields cleanly, preserves <span className="fw-semibold text-dark">ADMIN</span> accounts and existing passwords, and skips duplicate leave requests.
                </div>
              </div>
            </Card.Body>
          </Card>
        </Col>
      </Row>

      {/* Assign Admins Card (Super Admin Only) */}
      {isSuperAdmin && (
        <Card className="border-0 shadow-sm mt-3">
          <Card.Header className="bg-white py-3 border-bottom d-flex flex-wrap justify-content-between align-items-center gap-2">
            <div className="d-flex align-items-center gap-2">
              <span
                className="rounded-circle d-inline-flex align-items-center justify-content-center"
                style={{ width: 24, height: 24, backgroundColor: '#fff7ed', color: '#f79020' }}
              >
                <Icon name="shield" size={14} />
              </span>
              <span className="fw-bold small text-uppercase text-dark" style={{ letterSpacing: '0.4px' }}>
                Assign Admins (Super Admin Only)
              </span>
            </div>
            <div className="d-flex align-items-center gap-2">
              <Form.Control
                size="sm"
                type="search"
                placeholder="Search employee…"
                value={adminSearch}
                onChange={(e) => setAdminSearch(e.target.value)}
                style={{ width: 200 }}
              />
              <Button
                size="sm"
                variant="primary"
                disabled={savingAdmins}
                onClick={saveAdmins}
                className="fw-semibold"
              >
                {savingAdmins ? 'Saving…' : `Save Admins (${adminIds.length})`}
              </Button>
            </div>
          </Card.Header>
          <Card.Body className="py-3">
            <div className="text-muted small mb-2">
              Select which seeded employees should have the <strong>ADMIN</strong> role (since CSV/Excel seed does not grant Admin automatically).
            </div>
            <div
              className="d-flex flex-wrap gap-2"
              style={{ maxHeight: 190, overflowY: 'auto' }}
            >
              {adminCandidates
                .filter((e) => {
                  const q = adminSearch.trim().toLowerCase()
                  if (!q) return true
                  return (
                    (e.full_name || '').toLowerCase().includes(q) ||
                    (e.email || '').toLowerCase().includes(q) ||
                    (e.employee_code || '').toLowerCase().includes(q)
                  )
                })
                .map((e) => {
                  const checked = adminIds.includes(e.id)
                  return (
                    <Form.Check
                      key={e.id}
                      type="checkbox"
                      id={`seed-admin-${e.id}`}
                      checked={checked}
                      onChange={() => toggleAdmin(e.id)}
                      className="border rounded-2 px-3 py-1 bg-light m-0 d-flex align-items-center gap-2"
                      label={
                        <span className="small">
                          <span className="fw-semibold text-dark">{e.full_name}</span>{' '}
                          <span className="text-muted">({e.email})</span>
                        </span>
                      }
                    />
                  )
                })}
            </div>
          </Card.Body>
        </Card>
      )}

      <Modal show={running} backdrop="static" keyboard={false} centered>
        <Modal.Body className="text-center py-4 px-4">
          <Spinner animation="border" variant="primary" className="mb-3" />
          <h5 className="fw-bold mb-2">
            {activeAction === 'remote-seed'
              ? 'Seeding HR Data from Remote Database…'
              : activeAction === 'remote-dry'
                ? 'Running Remote DB Dry-Run Preview…'
                : activeAction === 'file-import'
                  ? 'Importing HR Data…'
                  : 'Validating Import File…'}
          </h5>
          <p className="text-muted small mb-0">
            Syncing departments, employees, leave balances, and leave requests. Please keep this page open until it finishes.
          </p>
        </Modal.Body>
      </Modal>
    </div>
  )
}
