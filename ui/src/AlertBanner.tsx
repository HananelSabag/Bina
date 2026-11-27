// One banner at the top of every screen when a reminder goes off or a WhatsApp message is ready (26.11).
// With the app open Android shows no push, and the reminders lived only on the Tasks screen, so the user
// "didn't see" them. Done / snooze / open WhatsApp right here; the rest wait on the Tasks screen.

import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import './alerts.css'
import type { Contact, Reminder } from './protocol'
import { useBina } from './context'

const FRESH_S = 6 * 3600 // older ones are on the Tasks screen, not over the chat

function waLink(r: Reminder): string {
  return `https://wa.me/${encodeURIComponent(r.send_to)}?text=${encodeURIComponent(r.message)}`
}

export function AlertBanner({ onTasks }: { onTasks: () => void }) {
  const { state } = useBina()
  const [hidden, setHidden] = useState<Set<number>>(() => new Set())
  const [busy, setBusy] = useState<number | null>(null)
  const [contacts, setContacts] = useState<Contact[]>([])
  const seen = useRef<Set<number>>(new Set())

  const live = useMemo(() => {
    const now = Date.now() / 1000
    return state.alerts
      .filter((r) => !hidden.has(r.id) && !r.task && now - (r.fired_at ?? r.due_at) < FRESH_S)
      .sort((a, b) => (b.fired_at ?? b.due_at) - (a.fired_at ?? a.due_at))
  }, [state.alerts, hidden])
  const top = live[0]

  // a new one buzzes (the phone's own sound is the notification's; this is for the app in front)
  useEffect(() => {
    if (!top || seen.current.has(top.id)) return
    seen.current.add(top.id)
    if (document.visibilityState === 'visible') navigator.vibrate?.([90, 60, 90])
  }, [top])
  useEffect(() => {
    if (!top?.send_to) return
    let active = true
    api.contacts().then((rows) => { if (active) setContacts(rows) }, () => {})
    return () => { active = false }
  }, [top?.send_to])

  async function act(r: Reminder, how: 'done' | 'snooze' | 'whatsapp') {
    setBusy(r.id)
    try {
      if (how === 'whatsapp') api.openOutside(waLink(r))
      if (how === 'snooze') await api.reminderSnooze(r.id, 10)
      else await api.reminderDone(r.id)
    } catch { /* the banner stays; the Tasks screen has it too */ }
    finally {
      setHidden((h) => new Set(h).add(r.id))
      setBusy(null)
    }
  }

  const who = top?.send_to ? contacts.find((c) => c.phone === top.send_to)?.name ?? `+${top.send_to}` : ''
  const failed = top?.state === 'draft_failed'
  return (
    <div className="alert-dock" aria-live="polite">
      <AnimatePresence initial={false}>
        {top && (
          <motion.div key={top.id} className={`alert-banner ${top.send_to ? 'is-message' : 'is-reminder'}`} role="alert"
            initial={{ y: -24, opacity: 0, scale: 0.98 }} animate={{ y: 0, opacity: 1, scale: 1 }} exit={{ y: -16, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 520, damping: 38 }}>
            <div className="alert-glyph" aria-hidden>{top.send_to ? '💌' : top.nag_of ? '🔁' : '⏰'}</div>
            <div className="alert-body">
              <div className="alert-kicker">
                {top.send_to ? (failed ? `ההודעה ל${who} לא נכתבה` : `לשלוח ל${who}?`) : top.nag_of ? 'עדיין מחכה לך' : 'תזכורת'}
                {live.length > 1 && <button className="alert-more" onClick={onTasks}>+{live.length - 1}</button>}
              </div>
              <div className="alert-text" dir="auto">{top.send_to && !failed ? top.message : top.text}</div>
              <div className="alert-acts">
                {top.send_to ? (failed ? <button className="alert-btn primary" onClick={onTasks}>לפתוח במשימות</button> : <>
                  <button className="alert-btn primary" disabled={busy === top.id} onClick={() => void act(top, 'whatsapp')}>
                    פתיחה ב-WhatsApp</button>
                  <button className="alert-btn" onClick={() => setHidden((h) => new Set(h).add(top.id))}>אחר כך</button>
                </>) : <>
                  <button className="alert-btn primary" disabled={busy === top.id} onClick={() => void act(top, 'done')}>בוצע ✓</button>
                  <button className="alert-btn" disabled={busy === top.id} onClick={() => void act(top, 'snooze')}>עוד 10 דק׳</button>
                </>}
              </div>
            </div>
            <button className="alert-x" aria-label="סגירה" onClick={() => setHidden((h) => new Set(h).add(top.id))}>×</button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
