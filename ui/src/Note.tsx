// A note (28.11): one thing that waits for the owner, drawn as a banknote in Bina's one ink with its kind's own
// engraving. The note carries its own actions, so nothing waits behind a banner or another screen. NoteStack
// shows the newest one open and the next three peeking behind it, like notes in a wallet.

import { AnimatePresence, motion } from 'motion/react'
import { type ReactNode, useEffect, useState } from 'react'
import { api } from './api'
import { emit } from './bus'
import { useBina } from './context'
import { IconAlert, IconBell, IconMessage, IconShield, IconSpark } from './icons'
import { when } from './kinds'
import { Rosette } from './Rosette'
import type { WaitingItem } from './waiting'
import { waLink } from './waiting'
import './notes.css'

const ICON = { approval: IconShield, message: IconMessage, reminder: IconBell, task: IconSpark }

function useLeft(until: number | undefined): number {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!until) return
    const t = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(t)
  }, [until])
  return until ? Math.max(0, Math.round(until - now)) : 0
}
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

interface Act { label: string; run: () => void; disabled?: boolean }

export function Note({ item, onHide, onRead }: { item: WaitingItem; onHide: (key: string) => void; onRead: (key: string) => void }) {
  const { answerApproval } = useBina()
  const [code, setCode] = useState('')
  const [sealed, setSealed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const a = item.approval
  const r = item.reminder
  const left = useLeft(a?.expires_at)
  const Icon = ICON[item.kind]

  const later = (fn: () => Promise<unknown>) => () => {
    setBusy(true)
    setFailed(false)
    // only a confirmed change takes the note away: a snooze that didn't save must not look like it did
    fn().then(() => onHide(item.key), () => setFailed(true)).finally(() => setBusy(false))
  }
  let primary: Act
  let secondary: Act | null = null
  if (a) {
    primary = { label: 'אישור', disabled: sealed || (a.needs_code && !code), run: () => { if (answerApproval(a.id, true, a.needs_code ? code : undefined)) setSealed(true) } }
    secondary = { label: 'לא עכשיו', disabled: sealed, run: () => { if (answerApproval(a.id, false)) onHide(item.key) } }
  } else if (r && item.kind === 'message' && !item.failed) {
    primary = { label: 'פתיחה ב-WhatsApp', run: later(async () => { api.openOutside(waLink(r)); await api.reminderDone(r.id) }) }
    secondary = { label: 'כבר שלחתי', run: later(() => api.reminderDone(r.id)) }
  } else if (r && item.failed) {
    primary = { label: 'ללו״ז', run: () => emit('bina:tasks', { kind: 'reminder', id: r.id }) }
    secondary = { label: 'הבנתי', run: later(() => api.reminderDone(r.id)) }
  } else if (r) {
    primary = { label: 'בוצע', run: later(() => api.reminderDone(r.id)) }
    secondary = { label: 'עוד 10 דק׳', run: later(() => api.reminderSnooze(r.id, 10)) }
  } else {
    const x = item.result
    primary = { label: 'קריאה', run: () => { if (x?.conversation_id) emit('bina:task-chat', x.conversation_id); onRead(item.result?.key ?? item.key) } }
    secondary = { label: 'סימון כנקרא', run: () => onRead(item.result?.key ?? item.key) }
  }

  return (
    <article className={`note k-${item.kind}${sealed ? ' sealed' : ''}`} aria-label={`${item.label}: ${item.title}`}>
      <div className="note-top"><Icon width={16} height={16} aria-hidden /><span>{item.label}</span><span className="sp" /><time>{when(item.at)}</time></div>
      <h3 dir="auto">{item.title}</h3>
      {item.detail && item.detail !== item.title && <p dir="auto">{item.detail}</p>}
      {a && <>
        {a.lines.length > 0 && <ul>{a.lines.map((line, i) => <li key={i} dir="auto">{line}</li>)}</ul>}
        {a.code && <pre className="note-code" dir="auto">{a.code}</pre>}
        {(a.danger || a.warning) && <p className="note-warn"><IconAlert width={15} height={15} aria-hidden />{a.danger ?? a.warning}</p>}
        {a.needs_code && <input className="note-pin" type="password" inputMode="numeric" autoComplete="off" value={code} disabled={sealed}
          onChange={(e) => setCode(e.target.value)} placeholder="הקוד האישי שלך" aria-label="הקוד האישי"
          onKeyDown={(e) => { if (e.key === 'Enter' && code) primary.run() }} />}
      </>}
      <div className="note-acts">
        <button type="button" className="note-primary" disabled={busy || primary.disabled} onClick={primary.run}>{primary.label}</button>
        {secondary && <button type="button" className="note-ghost" disabled={busy || secondary.disabled} onClick={secondary.run}>{secondary.label}</button>}
      </div>
      {failed && <div className="note-foot" role="alert">לא הצליח. אפשר לנסות שוב.</div>}
      {a && <div className="note-foot">{sealed ? 'אישרת. בינה ממשיכה.' : `בלי תשובה הבקשה תבוטל בעוד ${mmss(left)}`}</div>}
      {a && <Rosette className="note-seal" size={76} />}
    </article>
  )
}

export function NoteStack({ items, onHide, onRead, empty }: {
  items: WaitingItem[]; onHide: (key: string) => void; onRead: (key: string) => void; empty?: ReactNode
}) {
  const [frontKey, setFrontKey] = useState<string | null>(null)
  const front = items.find((x) => x.key === frontKey) ?? items[0]
  if (!front) return <>{empty ?? <div className="notes-empty"><Rosette size={34} /><span>אין כלום שמחכה לך.</span></div>}</>
  const behind = items.filter((x) => x !== front)
  return (
    <div className="notes">
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.div key={front.key} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -10, scale: 0.98 }} transition={{ duration: 0.32, ease: [0.16, 1, 0.3, 1] }}>
          <Note item={front} onHide={onHide} onRead={onRead} />
        </motion.div>
      </AnimatePresence>
      {behind.slice(0, 3).map((x, i) => {
        const Icon = ICON[x.kind]
        return <button type="button" key={x.key} className={`note-peek depth-${i}`} onClick={() => setFrontKey(x.key)}
          aria-label={`${x.label}: ${x.title}. לפתוח`}>
          <Icon width={17} height={17} aria-hidden /><span className="peek-title" dir="auto">{x.title}</span><time>{when(x.at)}</time>
        </button>
      })}
      {behind.length > 3 && <p className="notes-more">ועוד {behind.length - 3}</p>}
    </div>
  )
}
