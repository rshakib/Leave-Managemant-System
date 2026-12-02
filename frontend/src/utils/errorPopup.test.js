import { describe, expect, it } from 'vitest'

import { showErrorPopup, subscribeErrorPopup, titleForHttpStatus } from './errorPopup.js'

describe('errorPopup', () => {
  it('delivers error payload to subscribers and deduplicates rapid repeats', () => {
    const received = []
    const unsub = subscribeErrorPopup((payload) => received.push(payload))

    showErrorPopup('Invalid file format', { title: 'Invalid File', status: 400 })
    showErrorPopup('Invalid file format', { title: 'Invalid File', status: 400 })
    expect(received).toHaveLength(1)
    expect(received[0]).toEqual({
      variant: 'error',
      title: 'Invalid File',
      message: 'Invalid file format',
      status: 400,
    })

    showErrorPopup({ title: 'Server Error', message: 'Boom', status: 500 })
    expect(received).toHaveLength(2)
    unsub()
  })

  it('maps HTTP status codes to clear titles', () => {
    expect(titleForHttpStatus(null)).toBe('Connection Error')
    expect(titleForHttpStatus(400)).toBe('Invalid Request')
    expect(titleForHttpStatus(403)).toBe('Access Denied')
    expect(titleForHttpStatus(404)).toBe('Not Found')
    expect(titleForHttpStatus(409)).toBe('Conflict Detected')
    expect(titleForHttpStatus(500)).toBe('Server Error')
  })
})
