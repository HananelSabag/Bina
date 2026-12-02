// "מחכה לך" (28.11): everything that waits for the owner, in one list. It replaces the banner over every screen,
// the "לטיפול" section and the results inbox: approvals (any conversation), reminders that went off, WhatsApp
// messages she wrote, task results he hasn't read, and (2.12) tools he ran: a card that waits for his OK, and a result
// he hasn't seen. Same item, same words, wherever it shows.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import { useBina } from './context'
import type { NoteKind } from './engraving'
import type { Approval, BinaInbox, Contact, Reminder, ToolRun } from './protocol'
import { isViewed, runTitle } from './runs'

export interface WaitingItem {
  key: string
  kind: NoteKind
  label: string // the kind in words: אישור · הודעה לדנה · תזכורת · משימה
  title: string
  detail?: string
  at: number // seconds
  approval?: Approval
  reminder?: Reminder
  result?: BinaInbox['sent'][number]
  run?: ToolRun
  failed?: boolean
}

const SEEN_KEY = 'bina.seenResults'
const RESULT_WINDOW_S = 24 * 3600 // a task result waits a day; after that it lives in the task's own conversation

function readSeen(): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]') as string[]) } catch { return new Set() }
}
function writeSeen(seen: Set<string>) {
  try { localStorage.setItem(SEEN_KEY, JSON.stringify([...seen].slice(-200))) } catch { /* storage blocked: it shows again */ }
}

export function waLink(r: Reminder): string {
  return `https://wa.me/${encodeURIComponent(r.send_to)}?text=${encodeURIComponent(r.message)}`
}

export function useWaiting() {
  const { state } = useBina()
  const [contacts, setContacts] = useState<Contact[]>([])
  const [results, setResults] = useState<BinaInbox['sent']>([])
  const [seen, setSeen] = useState(readSeen)
  const [gone, setGone] = useState<Set<string>>(() => new Set()) // acted on here; the core's event follows
  const [now, setNow] = useState(() => Date.now() / 1000) // a task result drops off after a day
  useEffect(() => { const t = setInterval(() => setNow(Date.now() / 1000), 60_000); return () => clearInterval(t) }, [])
  const online = state.connection === 'open'

  const needContacts = state.alerts.some((r) => r.send_to)
  useEffect(() => {
    if (!needContacts || !online) return
    let live = true
    api.contacts().then((rows) => { if (live) setContacts(rows) }, () => {})
    return () => { live = false }
  }, [needContacts, online])

  useEffect(() => {
    if (!online) return
    let live = true
    const load = () => { api.inbox().then((box) => { if (live) setResults(box.sent) }, () => {}) }
    load()
    const onShow = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', onShow)
    return () => { live = false; document.removeEventListener('visibilitychange', onShow) }
  }, [online, state.reminderTick])

  const items = useMemo(() => {
    const who = (phone: string) => contacts.find((c) => c.phone === phone)?.name ?? `+${phone}`
    const list: WaitingItem[] = []
    for (const a of Object.values(state.approvals)) {
      list.push({ key: `a:${a.id}`, kind: 'approval', label: 'אישור', title: a.title, at: a.expires_at - 300, approval: a })
    }
    for (const r of state.alerts) {
      if (r.task) continue // a task's run reports through its result
      const at = r.fired_at ?? r.due_at
      if (r.send_to) {
        const failed = r.state === 'draft_failed'
        list.push({ key: `r:${r.id}`, kind: 'message', label: `הודעה ל${who(r.send_to)}`, failed, reminder: r, at,
          title: failed ? `ההודעה ל${who(r.send_to)} לא נכתבה` : r.message || r.text,
          detail: failed ? r.text : r.text })
      } else {
        list.push({ key: `r:${r.id}`, kind: 'reminder', label: r.nag_of ? 'תזכורת · עדיין מחכה' : 'תזכורת', title: r.text, at, reminder: r })
      }
    }
    for (const x of results) {
      if (x.kind !== 'task' || seen.has(x.key) || now - x.at > RESULT_WINDOW_S) continue
      list.push({ key: `t:${x.key}`, kind: 'task', label: 'משימה', title: x.title, detail: x.body, at: x.at, result: x })
    }
    for (const r of Object.values(state.runs)) {
      if (r.parent || isViewed(r.id)) continue
      const at = r.finished_at ?? r.updated_at
      if (r.state === 'confirm' && r.card) list.push({ key: `u:${r.id}:confirm`, kind: 'approval', label: 'מחכה לאישור', title: r.title, detail: r.text, at, run: r })
      else if (r.state === 'done' && !r.seen) list.push({ key: `u:${r.id}`, kind: 'task', label: r.text ? `${r.title} · התוצאה מוכנה` : 'התוצאה מוכנה', title: runTitle(r), detail: r.display, at, run: r })
      else if (r.state === 'failed' && !r.seen) list.push({ key: `u:${r.id}`, kind: 'task', label: r.text ? `${r.title} · לא הצליח` : 'לא הצליח', title: runTitle(r), detail: r.error, at, failed: true, run: r })
    }
    return list.filter((x) => !gone.has(x.key)).sort((a, b) => b.at - a.at)
  }, [state.approvals, state.alerts, state.runs, results, contacts, seen, gone, now])

  // something new buzzes once while the app is in front (the phone's own sound belongs to the notification)
  const buzzed = useRef<Set<string>>(new Set())
  const top = items[0]?.key
  useEffect(() => {
    if (!top || buzzed.current.has(top)) return
    buzzed.current.add(top)
    if (document.visibilityState === 'visible' && buzzed.current.size > 1) navigator.vibrate?.([90, 60, 90])
  }, [top])

  const hide = useCallback((key: string) => setGone((g) => new Set(g).add(key)), [])
  const markRead = useCallback((key: string) => {
    setSeen((s) => { const next = new Set(s).add(key); writeSeen(next); return next })
  }, [])
  return { items, hide, markRead }
}
