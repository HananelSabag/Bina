// "No connection", with the likely cause and what to do about it (connection.ts, 2.12).

import { useContext } from 'react'
import { CauseCtx } from './connection'
import { useBina } from './context'
import { IconAlert } from './icons'

export function ConnectionNote() {
  const { state, retryConnection } = useBina()
  const cause = useContext(CauseCtx)
  if (state.connection === 'open') return null
  return <div className="offline-note" role="status">
    <IconAlert width={20} height={20} aria-hidden />
    <span><b>{cause?.title ?? 'אין חיבור למחשב'}</b><small>{cause?.line ?? 'בודקת למה…'}</small></span>
    <button type="button" className="tool-chip" onClick={cause?.action?.run ?? retryConnection}>{cause?.action?.label ?? 'לנסות שוב'}</button>
  </div>
}
