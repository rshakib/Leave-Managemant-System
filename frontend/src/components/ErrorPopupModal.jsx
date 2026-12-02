import { useEffect, useState } from 'react'
import { Button, Modal } from 'react-bootstrap'

import Icon from './Icon.jsx'
import { subscribeErrorPopup } from '../utils/errorPopup.js'

const VARIANT_STYLES = {
  error: {
    strip: 'linear-gradient(90deg, #dc2626 0%, #f97316 100%)',
    iconName: 'alertCircle',
    iconBg: '#fef2f2',
    iconBorder: '#fecaca',
    iconColor: '#dc2626',
    iconShadow: '0 6px 16px rgba(220, 38, 38, 0.12)',
    btnVariant: 'danger',
    btnBg: '#dc2626',
    btnShadow: '0 4px 12px rgba(220, 38, 38, 0.24)',
  },
  success: {
    strip: 'linear-gradient(90deg, #16a34a 0%, #22c55e 100%)',
    iconName: 'checkPlain',
    iconBg: '#f0fdf4',
    iconBorder: '#bbf7d0',
    iconColor: '#16a34a',
    iconShadow: '0 6px 16px rgba(22, 163, 74, 0.14)',
    btnVariant: 'success',
    btnBg: '#16a34a',
    btnShadow: '0 4px 12px rgba(22, 163, 74, 0.24)',
  },
  warning: {
    strip: 'linear-gradient(90deg, #d97706 0%, #f79020 100%)',
    iconName: 'alertCircle',
    iconBg: '#fffbeb',
    iconBorder: '#fde68a',
    iconColor: '#d97706',
    iconShadow: '0 6px 16px rgba(217, 119, 6, 0.14)',
    btnVariant: 'warning',
    btnBg: '#d97706',
    btnShadow: '0 4px 12px rgba(217, 119, 6, 0.24)',
  },
  info: {
    strip: 'linear-gradient(90deg, #2563eb 0%, #3b82f6 100%)',
    iconName: 'alertCircle',
    iconBg: '#eff6ff',
    iconBorder: '#bfdbfe',
    iconColor: '#2563eb',
    iconShadow: '0 6px 16px rgba(37, 99, 235, 0.14)',
    btnVariant: 'primary',
    btnBg: '#2563eb',
    btnShadow: '0 4px 12px rgba(37, 99, 235, 0.24)',
  },
}

export default function ErrorPopupModal() {
  const [queue, setQueue] = useState([])

  useEffect(() => {
    return subscribeErrorPopup((payload) => {
      setQueue((prev) => {
        const last = prev[prev.length - 1]
        if (
          last &&
          last.message === payload.message &&
          last.title === payload.title &&
          last.variant === payload.variant
        ) {
          return prev
        }
        return [...prev, payload]
      })
    })
  }, [])

  const current = queue[0] || null
  const style = VARIANT_STYLES[current?.variant] || VARIANT_STYLES.error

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
          <div style={{ height: 4, background: style.strip }} />

          <Modal.Body className="px-4 pt-4 pb-3 text-center">
            <div
              className="mx-auto mb-3 rounded-circle d-inline-flex align-items-center justify-content-center"
              style={{
                width: 56,
                height: 56,
                backgroundColor: style.iconBg,
                border: `1px solid ${style.iconBorder}`,
                color: style.iconColor,
                boxShadow: style.iconShadow,
              }}
            >
              <Icon name={style.iconName} size={28} />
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
              variant={style.btnVariant}
              onClick={handleClose}
              autoFocus
              className="fw-semibold px-5 py-2 rounded-3 text-white"
              style={{
                minWidth: 140,
                backgroundColor: style.btnBg,
                borderColor: style.btnBg,
                boxShadow: style.btnShadow,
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
