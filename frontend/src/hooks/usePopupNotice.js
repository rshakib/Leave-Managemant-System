import { useCallback, useState } from 'react'

import { showNoticePopup } from '../utils/errorPopup.js'

// Drop-in replacement for useState('') on notice banners so every non-empty
// notice also opens the centered OK notification popup.
export function usePopupNotice() {
  const [notice, setNoticeState] = useState('')

  const setNotice = useCallback((msg, overrides = {}) => {
    setNoticeState(msg)
    if (msg) {
      showNoticePopup(msg, overrides)
    }
  }, [])

  return [notice, setNotice]
}
