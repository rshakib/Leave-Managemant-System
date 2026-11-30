import { useEffect, useState } from 'react'
import { Button, Modal } from 'react-bootstrap'

import Icon from './Icon.jsx'
import { subscribeErrorPopup } from '../utils/errorPopup.js'

export default function ErrorPopupModal() {
  const [queue, setQueue] = useState([])

  useEffect(() => {
    return subscribeErrorPopup((payload) => {
      setQueue((prev) => {
        const last = prev[prev.length - 1]
        if (last && last.message === payload.message && last.title === payload.title) {
          return prev
        }
        return [...prev, payload]
      })
    })
  }, [])

  const current = queue[0] || null

  const handleClose = () => {
    setQueue((prev) => prev.slice(1))
  }

  return (
    <Modal
      show={Boolean(current)}
      onHide={handleClose}
      centered
      backdrop="static"
      keyboard
      dialogClassName="lms-error-modal"
      aria-labelledby="lms-error-popup-title"
    >
      {current && (
        <>
          {/* Top Accent Strip */}
          <div
            style={{
              height: 4,
              background: 'linear-gradient(90deg, #dc2626 0%, #f97316 100%)',
            }}
          />

          <Modal.Body className="px-4 pt-4 pb-3 text-center">
            <div
              className="mx-auto mb-3 rounded-circle d-inline-flex align-items-center justify-content-center"
              style={{
                width: 56,
                height: 56,
                backgroundColor: '#fef2f2',
                border: '1px solid #fecaca',
                color: '#dc2626',
                boxShadow: '0 6px 16px rgba(220, 38, 38, 0.12)',
              }}
            >
              <Icon name="alertCircle" size={28} />
            </div>

            <div className="d-flex align-items-center justify-content-center gap-2 mb-2">
              <h5 id="lms-error-popup-title" className="fw-bold text-dark mb-0" style={{ fontSize: '1.08rem' }}>
                {current.title}
              </h5>
              {current.status ? (
                <span
                  className="badge rounded-pill fw-semibold"
                  style={{
                    backgroundColor: '#fef2f2',
                    color: '#b91c1c',
                    border: '1px solid #fecaca',
                    fontSize: '0.68rem',
                  }}
                >
                  HTTP {current.status}
                </span>
              ) : null}
            </div>

            <p
              className="text-secondary mb-0"
              style={{
                fontSize: '0.9rem',
                lineHeight: 1.55,
                whiteSpace: 'pre-line',
                wordBreak: 'break-word',
              }}
            >
              {current.message}
            </p>
          </Modal.Body>

          <Modal.Footer className="border-0 px-4 pb-4 pt-2 justify-content-center">
            <Button
              variant="danger"
              onClick={handleClose}
              autoFocus
              className="fw-semibold px-5 py-2 rounded-3"
              style={{
                minWidth: 140,
                backgroundColor: '#dc2626',
                borderColor: '#dc2626',
                boxShadow: '0 4px 12px rgba(220, 38, 38, 0.24)',
              }}
            >
              OK
            </Button>
          </Modal.Footer>
        </>
      )}
    </Modal>
  )
}
