// Preferences open one focused page at a time. Android's first run only opens the phone page.

import { motion } from 'motion/react'
import { type FormEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, auth, isNativeApp } from './api'
import { useBack } from './back'
import { emit } from './bus'
import {
  calendarPermission, chooseCalendar, chosenCalendar, connectCalendar, disconnectCalendar, exclusive, phoneCalendars,
  type PhoneCalendar, shareCalendar,
} from './calendar'
import { phoneContactPickerAvailable, pickPhoneContact, sendContactSms, type SmsResult } from './contactsPicker'
import { IconBell, IconBrain, IconCalendar, IconChevron, IconGear, IconGlobe, IconHeart, IconMoon, IconNote, IconPhone, IconPlus, IconShield, IconTrash, IconX } from './icons'
import { useModalFocus } from './modal'
import { askNotifications, notificationPermission, type PermissionState, syncReminders } from './notify'
import type { Contact, Memory, MemorySuggestion } from './protocol'
import { SETUP_KEY } from './settingsStorage'
import './preferences.css'

const sheet = { type: 'spring', bounce: 0, duration: 0.35 } as const
const VERSION = '1.9.0'

function useSettingsResource<T>(read: () => Promise<T>) {
  const [value, setValue] = useState<T | null>(null)
  const [failed, setFailed] = useState(false)
  const sequence = useRef(0)
  const refresh = useCallback((active: () => boolean = () => true) => {
    const request = ++sequence.current
    return read().then((next) => {
      if (active() && request === sequence.current) { setValue(next); setFailed(false) }
    }, () => {
      if (active() && request === sequence.current) setFailed(true)
    })
  }, [read])
  useEffect(() => {
    let active = true
    void refresh(() => active)
    return () => { active = false }
  }, [refresh])
  const replace = (next: T) => { sequence.current++; setValue(next); setFailed(false) }
  return { value, failed, refresh, replace }
}

function LoadIssue({ children, onRetry }: { children: ReactNode; onRetry: () => void }) {
  return <div className="preferences-issue" role="alert"><span>{children}</span>
    <button type="button" className="btn sm" onClick={onRetry}>לנסות שוב</button>
  </div>
}

function PermRow({ icon, title, sub, state, onAsk }: {
  icon: ReactNode; title: string; sub: string; state: PermissionState | 'unknown'; onAsk?: () => void
}) {
  return (
    <div className="perm-row">
      <span className="perm-ic">{icon}</span>
      <div className="perm-text"><b>{title}</b><span>{sub}</span></div>
      {state === 'granted' ? <span className="perm-ok">פעיל</span>
        : state === 'denied' ? <span className="perm-no">חסום</span>
        : state === 'unknown' ? <span className="hint">בודקת…</span>
        : onAsk && <button className="btn primary sm" onClick={onAsk}>לאפשר</button>}
    </div>
  )
}

function Phone() {
  const [notif, setNotif] = useState<PermissionState | 'unknown'>('unknown')
  const [error, setError] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let active = true
    const refresh = () => {
      if (document.visibilityState !== 'visible') return
      void notificationPermission().then((state) => {
        if (active) { setNotif(state); setError(false) }
      }, () => { if (active) setError(true) })
    }
    refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => { active = false; document.removeEventListener('visibilitychange', refresh) }
  }, [])
  const enable = async () => {
    setBusy(true)
    setError(false)
    try {
      const state = await askNotifications()
      setNotif(state)
      if (state === 'granted') emit('bina:notification-permission', null)
    } catch { setError(true) }
    finally { setBusy(false) }
  }
  return (
    <section className="settings-sec">
      <PermRow icon={<IconBell width={18} height={18} />} title="התראות" state={notif}
        sub={notif === 'denied' ? 'להפעלה: הגדרות הטלפון ← אפליקציות ← בינה ← התראות.' : 'תזכורות שסונכרנו לטלפון יכולות להגיע גם כשהמחשב ישן.'}
        onAsk={busy ? undefined : () => void enable()} />
      {busy && <p role="status">מחכה לתשובת הטלפון…</p>}
      {error && <p className="form-error" role="alert">בינה לא הצליחה לבדוק את ההתראות. אפשר לבדוק אותן בהגדרות של הטלפון.</p>}
    </section>
  )
}

/** Google Calendar on the phone: Bina's reminders go in it, and she can see what's coming up. */
function CalendarLink() {
  const [chosen, setChosen] = useState<PhoneCalendar | null>(chosenCalendar)
  const [all, setAll] = useState<PhoneCalendar[]>([])
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!chosen) return
    let active = true
    void calendarPermission().then((p) => {
      if (!active) return
      if (p === 'granted') return phoneCalendars().then((calendars) => { if (active) setAll(calendars) })
      setProblem('ההרשאה ליומן בוטלה. מחזירים אותה בהגדרות של הטלפון: אפליקציות, בינה, הרשאות, יומן.')
    }).catch(() => { if (active) setProblem('לא הצלחתי לקרוא את הגדרות היומן מהטלפון.') })
    return () => { active = false }
  }, [chosen])
  const sync = () => api.reminders().then(syncReminders).then(shareCalendar)
  const run = async (step: () => Promise<void>) => {
    setBusy(true); setProblem('')
    try { await step() } catch (e) { setProblem(`לא הצליח: ${String((e as Error).message ?? e)}`) } finally { setBusy(false) }
  }
  const connect = () => run(async () => {
    const r = await connectCalendar()
    if (typeof r === 'string') {
      setProblem(r === 'denied' ? 'ההרשאה ליומן חסומה. מפעילים בהגדרות של הטלפון: אפליקציות, בינה, הרשאות, יומן.'
        : 'לא נמצא בטלפון יומן שאפשר לכתוב אליו.')
      return
    }
    setChosen(r)
    await sync()
  })
  return (
    <section className="settings-sec">
      <h3 className="dialog-h3"><IconCalendar width={16} height={16} />יומן Google</h3>
      <p>{chosen
        ? 'מחובר. התזכורות מופיעות ביומן, ההתראה מגיעה מבינה. בינה קוראת אירועים מהחודש הקרוב.'
        : 'הצג תזכורות ביומן Google ואפשר לבינה לקרוא אירועים מהחודש הקרוב.'}</p>
      {chosen && <p className="preferences-detail"><b>{chosen.name}</b></p>}
      {chosen && all.length > 1 && (
        <select aria-label="יומן מחובר" className="field" value={chosen.id} disabled={busy} onChange={(e) => {
          const c = all.find((x) => x.id === Number(e.target.value))
          if (c) void run(async () => { await exclusive(() => chooseCalendar(c)); setChosen(c); await sync() })
        }}>
          {all.map((c) => <option key={c.id} value={c.id}>{c.name}{c.account && c.account !== c.name ? ` (${c.account})` : ''}</option>)}
        </select>
      )}
      {problem && <div className="form-error" role="alert">{problem}</div>}
      {busy && <p role="status">מעדכנת את החיבור ליומן…</p>}
      <div className="row-end">
        {chosen
          ? <button className="btn sm" disabled={busy} onClick={() => {
              if (confirm('לנתק את היומן ולהסיר ממנו תזכורות עתידיות שבינה הוסיפה?'))
                void run(async () => { await exclusive(disconnectCalendar); setChosen(null); setAll([]); await api.reminders().then(syncReminders) })
            }}>לנתק</button>
          : <button className="btn primary sm" disabled={busy} onClick={() => void connect()}>לחבר את היומן</button>}
      </div>
    </section>
  )
}

export function AboutYou() {
  const profile = useSettingsResource(api.profile)
  const [draft, setDraft] = useState<string | null>(null)
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const saved = profile.value?.text ?? ''
  const text = draft ?? saved
  const limit = profile.value?.limit ?? 4000
  const save = async () => {
    setStatus('saving')
    try {
      profile.replace(await api.saveProfile(text)); setDraft(null); setStatus('saved')
    } catch { setStatus('error') }
  }
  return (
    <section className="settings-sec">
      <h3 className="dialog-h3"><IconHeart width={16} height={16} />פרופיל אישי</h3>
      <p>מידע והעדפות שבינה משתמשת בהם בכל שיחה.</p>
      {profile.failed && <LoadIssue onRetry={() => void profile.refresh()}>הפרופיל לא נטען.</LoadIssue>}
      {profile.value ? <>
        <textarea aria-label="פרופיל אישי" className="field area" dir="auto" rows={6} value={text} maxLength={limit}
          disabled={status === 'saving'} onChange={(e) => { setDraft(e.target.value); setStatus('idle') }}
          placeholder="למשל, איך לפנות אליך ואיך אתה מעדיף לקבל תשובות" />
        <div className="row-end">
          <span className={status === 'error' ? 'form-error' : 'hint'} role="status">
            {status === 'saved' ? 'נשמר להודעה הבאה' : status === 'error' ? 'השמירה נכשלה. הטקסט נשאר כאן.' : `${text.length}/${limit}`}
          </span>
          <button className="btn primary sm" disabled={text === saved || status === 'saving'} onClick={() => void save()}>
            {status === 'saving' ? 'שומרת…' : 'שמירה'}
          </button>
        </div>
      </> : !profile.failed && <p role="status">טוענת את הפרופיל…</p>}
    </section>
  )
}

const SUGG_TAG = { add: 'חדש', update: 'עדכון', delete: 'למחוק' } as const
const SUGG_YES = { add: 'לזכור', update: 'לעדכן', delete: 'למחוק' } as const

/** One suggestion: the fact (editable before saying yes), where it came from, yes or no. */
function Suggestion({ s, onDone }: { s: MemorySuggestion; onDone: () => void }) {
  const [text, setText] = useState(s.text)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const decide = async (accept: boolean) => {
    setBusy(true); setError('')
    try {
      const edited = accept && s.op !== 'delete' && text.trim() !== s.text ? text.trim() : undefined
      await api.decideSuggestion(s.id, accept, edited)
      onDone()
    } catch (e) {
      setError(String((e as Error).message ?? e)); setBusy(false)
      onDone() // a stale one (its memory is gone) disappears on the reload
    }
  }
  return (
    <div className="sugg-card">
      <div className="sugg-head">
        <span className={`sugg-tag ${s.op}`}>{SUGG_TAG[s.op]}</span>
        {s.why && <span className="hint" dir="auto" title={s.why}>{s.why}</span>}
      </div>
      {s.op === 'update' && s.memory_text && <div className="sugg-old" dir="auto">{s.memory_text}</div>}
      {editing ? (
        <textarea className="field area" dir="auto" rows={2} value={text} autoFocus onChange={(e) => setText(e.target.value)} />
      ) : s.op === 'delete' ? (
        <div className="mem-text struck" dir="auto">{s.memory_text ?? s.text}</div>
      ) : (
        <button className="mem-text" dir="auto" title="עריכה לפני השמירה" onClick={() => setEditing(true)}>{text}</button>
      )}
      {error && <div className="form-error" role="alert">{error}</div>}
      <div className="row-end">
        <button className="btn sm" disabled={busy} onClick={() => void decide(false)}>לא</button>
        <button className="btn primary sm" disabled={busy || !text.trim()} onClick={() => void decide(true)}>{SUGG_YES[s.op]}</button>
      </div>
    </div>
  )
}

export function Memories({ focus }: { focus?: boolean }) {
  const memory = useSettingsResource(api.memories)
  const proposed = useSettingsResource(api.memorySuggestions)
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [problem, setProblem] = useState<{ id: number; text: string } | null>(null)
  const ref = useRef<HTMLElement>(null)
  const items = memory.value
  const suggestions = proposed.value ?? []
  const refresh = () => { void memory.refresh(); void proposed.refresh() }
  const save = async () => {
    if (!editing) return
    setBusyId(editing.id); setProblem(null)
    try {
      const changed = await api.editMemory(editing.id, editing.text.trim())
      memory.replace((items ?? []).map((m) => m.id === changed.id ? changed : m))
      setEditing(null)
      void proposed.refresh()
    } catch { setProblem({ id: editing.id, text: 'הזיכרון לא נשמר. אפשר לנסות שוב.' }) }
    finally { setBusyId(null) }
  }
  const remove = async (item: Memory) => {
    if (!confirm('למחוק את זה מהזיכרון של בינה?')) return
    setBusyId(item.id); setProblem(null)
    try {
      await api.deleteMemory(item.id)
      memory.replace((items ?? []).filter((m) => m.id !== item.id))
      void proposed.refresh()
    } catch { setProblem({ id: item.id, text: 'הזיכרון לא נמחק. אפשר לנסות שוב.' }) }
    finally { setBusyId(null) }
  }
  // opened from the chat's "Bina suggests" banner: straight to this section
  useEffect(() => { if (focus) ref.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }) }, [focus])
  return (
    <section className="settings-sec" ref={ref} tabIndex={focus ? -1 : undefined} data-modal-focus={focus || undefined}>
      <h3 className="dialog-h3"><IconHeart width={16} height={16} />הזיכרון של בינה</h3>
      <p>דברים שנשמרו לשיחות עתידיות. אפשר לערוך אותם או למחוק.</p>
      {memory.failed && <LoadIssue onRetry={() => void memory.refresh()}>הזיכרון לא נטען.</LoadIssue>}
      {proposed.failed && <LoadIssue onRetry={() => void proposed.refresh()}>הצעות הזיכרון לא נטענו.</LoadIssue>}
      {suggestions.length > 0 && (
        <div className="sugg-list">
          <div className="sugg-title">הצעות מהשיחות האחרונות, מחכות לאישור</div>
          {suggestions.map((s) => <Suggestion key={s.id} s={s} onDone={refresh} />)}
        </div>
      )}
      {items === null ? !memory.failed && <p role="status">טוענת את הזיכרון…</p> : items.length === 0 ? (
        <p className="empty-note">עוד אין כאן כלום. אפשר להגיד לה "תזכרי ש…", והיא גם תציע בעצמה אחרי שיחה.</p>
      ) : (
        <div className="mem-list">
          {items.map((m) => (
            <div key={m.id} className="mem-row">
              {editing?.id === m.id ? (
                <>
                  <textarea aria-label="עריכת זיכרון" className="field area" dir="auto" rows={2} value={editing.text} autoFocus disabled={busyId !== null}
                    onChange={(e) => setEditing({ id: m.id, text: e.target.value })} />
                  <div className="row-end">
                    <button className="btn sm" disabled={busyId !== null} onClick={() => { setEditing(null); setProblem(null) }}>ביטול</button>
                    <button className="btn primary sm" disabled={busyId !== null || !editing.text.trim()} onClick={() => void save()}>
                      {busyId === m.id ? 'שומרת…' : 'שמירה'}
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <button className="mem-text" dir="auto" disabled={busyId !== null} onClick={() => { setEditing({ id: m.id, text: m.text }); setProblem(null) }}
                    title="עריכה">{m.text}</button>
                  <button className="icon-btn" aria-label="מחיקה מהזיכרון" disabled={busyId !== null} onClick={() => void remove(m)}><IconTrash /></button>
                </>
              )}
              {problem?.id === m.id && <p className="form-error preferences-row-error" role="alert">{problem.text}</p>}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function Notes() {
  const notes = useSettingsResource(api.notes)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [error, setError] = useState(false)
  const remove = async (id: number) => {
    if (!confirm('למחוק את ההערה?')) return
    setBusyId(id); setError(false)
    try {
      await api.deleteNote(id)
      notes.replace((notes.value ?? []).filter((n) => n.id !== id))
    } catch { setError(true) }
    finally { setBusyId(null) }
  }
  return (
    <section className="settings-sec">
      {notes.failed && <LoadIssue onRetry={() => void notes.refresh()}>ההערות לא נטענו.</LoadIssue>}
      {error && <p className="form-error" role="alert">ההערה לא נמחקה. אפשר לנסות שוב.</p>}
      {notes.value === null ? !notes.failed && <p role="status">טוענת את ההערות…</p> :
        notes.value.length === 0 ? <p className="empty-note">עוד אין הערות. אפשר לבקש ״בינה, תרשמי לי…״</p> : (
        <div className="mem-list preferences-notes">
          {notes.value.map((n) => (
            <div key={n.id} className="mem-row">
              <div className="mem-text agenda" dir="auto">
                {n.title && <b>{n.title}</b>}
                <span>{n.text}</span>
              </div>
              <button className="icon-btn" aria-label="מחיקת ההערה" disabled={busyId !== null}
                onClick={() => void remove(n.id)}><IconTrash /></button>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function Mail() {
  const account = useSettingsResource(api.settings)
  const [address, setAddress] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const mail = account.value?.mail
  const save = async (a: string, p: string) => {
    setBusy(true); setError('')
    try { account.replace(await api.setMail(a, p)); setPassword('') }
    catch (e) {
      setError(e instanceof Error && e.message === 'an app password is 16 letters'
        ? 'סיסמת אפליקציה צריכה להכיל 16 תווים.'
        : 'החיבור ל־Gmail לא עודכן. בדוק שבינה מחוברת למחשב ונסה שוב.')
    } finally { setBusy(false) }
  }
  return (
    <section className="settings-sec">
      <h3 className="dialog-h3"><IconBell width={16} height={16} />Gmail</h3>
      {account.failed && <LoadIssue onRetry={() => void account.refresh()}>מצב החיבור ל־Gmail לא נטען.</LoadIssue>}
      {!account.value ? !account.failed && <p role="status">בודקת את החיבור…</p> : mail ? <>
        <p className="preferences-detail">חשבון שמור <bdi>{mail}</bdi></p>
        <p>בינה יכולה לחפש מיילים וליצור טיוטות. השליחה עצמה נעשית ב־Gmail.</p>
        <div className="row-end"><button className="btn sm" disabled={busy} onClick={() => void save('', '')}>{busy ? 'מעדכנת…' : 'לנתק'}</button></div>
      </> : <form className="preferences-form" onSubmit={(e) => { e.preventDefault(); void save(address.trim(), password) }}>
        <p>בינה משתמשת בסיסמת אפליקציה של Google, בת 16 תווים.</p>
        <label>כתובת דוא״ל<input className="field" dir="ltr" type="email" value={address}
          onChange={(e) => setAddress(e.target.value)} placeholder="you@gmail.com" autoComplete="off" required disabled={busy} /></label>
        <label>סיסמת אפליקציה<input className="field" dir="ltr" type="password" value={password}
          onChange={(e) => setPassword(e.target.value)} placeholder="xxxx xxxx xxxx xxxx" autoComplete="off" spellCheck={false} required disabled={busy} /></label>
        <div className="row-end">
          <button className="btn primary sm" disabled={busy || !address.includes('@') || password.replace(/\s/g, '').length !== 16}>
            {busy ? 'מעדכנת…' : 'לשמור חיבור'}
          </button>
        </div>
      </form>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  )
}

type ContactDraft = { id?: number; name: string; phone: string; originalPhone?: string; fromPhone?: boolean }
type SmsDraft = { contact: Pick<Contact, 'name' | 'phone'>; text: string; result?: SmsResult }

function smsStatus(result: SmsResult): string {
  switch (result.status) {
    case 'sent': return 'ההודעה נשלחה ב־SMS. אפשר לראות אותה באפליקציית ההודעות.'
    case 'failed': return 'שליחת ה־SMS נכשלה.'
    case 'partial': return `נשלחו ${result.sentParts} מתוך ${result.totalParts} חלקים. אפשר לבדוק את ההודעה באפליקציית ההודעות.`
    case 'unknown': return 'Android עדיין לא אישר אם ההודעה נשלחה. אפשר לבדוק באפליקציית ההודעות.'
    case 'permission-denied': return 'אין לבינה הרשאת SMS. אפשר לבדוק את הרשאות בינה בהגדרות Android.'
    case 'no-sim': return 'יש לבחור SIM לשליחת SMS בהגדרות Android.'
    case 'unavailable': return 'שליחת SMS אינה זמינה במכשיר הזה.'
    case 'cancelled': return ''
  }
}

/** Match the Core's Israeli local-number convention when comparing saved contacts. */
function contactDigits(phone: string): string {
  const digits = phone.replace(/\D/g, '')
  if (digits.startsWith('00')) return digits.slice(2)
  if (digits.startsWith('0')) return `972${digits.slice(1)}`
  return digits
}

function Contacts() {
  const contacts = useSettingsResource(api.contacts)
  const [query, setQuery] = useState('')
  const [draft, setDraft] = useState<ContactDraft | null>(null)
  const [sms, setSms] = useState<SmsDraft | null>(null)
  const smsState = sms?.result?.status
  const smsFinished = smsState === 'sent' || smsState === 'partial' || smsState === 'unknown'
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [picking, setPicking] = useState(false)
  const previous = useRef<number | 'manual' | 'phone' | null>(null)
  const contactList = useRef<HTMLElement>(null)
  const list = contacts.value ?? []
  const needle = query.trim().toLowerCase()
  const phoneNeedle = contactDigits(needle)
  const filtered = needle ? list.filter((c) => c.name.toLowerCase().includes(needle) || (!!phoneNeedle && c.phone.includes(phoneNeedle))) : list
  const canSave = !!(draft?.name.trim() && /^[0-9]{9,15}$/.test(contactDigits(draft.phone)))
  const begin = (contact?: Contact) => {
    setError(''); setNotice('')
    previous.current = contact?.id ?? 'manual'
    setDraft(contact ? { id: contact.id, name: contact.name, phone: `+${contact.phone}`, originalPhone: `+${contact.phone}` } : { name: '', phone: '' })
  }
  const fromPhone = async () => {
    setError(''); setNotice(''); setPicking(true)
    try {
      const selected = await pickPhoneContact()
      if (!selected) return
      const known = list.find((contact) => contact.phone === contactDigits(selected.phone))
      previous.current = 'phone'
      setDraft(known
        ? { id: known.id, name: known.name, phone: `+${known.phone}`, originalPhone: `+${known.phone}`, fromPhone: true }
        : { name: Array.from(selected.name.trim()).slice(0, 40).join(''), phone: selected.phone, fromPhone: true })
    } catch {
      setError('הבחירה מהטלפון לא הצליחה. אפשר לנסות שוב או להוסיף ידנית.')
    } finally { setPicking(false) }
  }
  const stop = () => {
    if (busy) return
    setError('')
    if (sms) setSms(null)
    else setDraft(null)
  }
  useBack(draft !== null, stop)
  useLayoutEffect(() => {
    if (draft || previous.current === null) return
    const container = contactList.current
    const row = container?.querySelector<HTMLElement>(`[data-contact-id="${previous.current}"]`)
    const target = row ?? container?.querySelector<HTMLElement>(previous.current === 'phone' ? '[data-pick-contact]' : '[data-add-contact]')
    target?.focus({ preventScroll: true })
    previous.current = null
  }, [draft])

  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (!draft || busy || !canSave) return
    setBusy(true); setError('')
    try {
      const rows = await (draft.id === undefined
        ? api.addContact(draft.name.trim(), draft.phone)
        : api.editContact(draft.id, draft.name.trim(), draft.phone))
      contacts.replace(rows); setDraft(null); setQuery(''); setNotice('איש הקשר נשמר.')
    } catch (e) {
      setError(e instanceof Error && e.message === 'not a phone number'
        ? 'מספר הטלפון לא תקין. בדוק את הספרות.'
        : 'איש הקשר לא נשמר. אפשר לנסות שוב.')
    } finally { setBusy(false) }
  }

  const submitSms = async (event: FormEvent) => {
    event.preventDefault()
    if (!sms || !sms.text.trim() || busy || smsFinished) return
    setBusy(true)
    setError('')
    try {
      const result = await sendContactSms(sms.contact.name, `+${sms.contact.phone}`, sms.text)
      setSms({ ...sms, result })
    } catch {
      setError('לא הצלחנו להתחיל שליחת SMS.')
    } finally { setBusy(false) }
  }

  const remove = async (id: number) => {
    if (busy || !confirm('למחוק את איש הקשר מבינה? טיוטות שתוזמנו כבר יישארו עם המספר המקורי.')) return
    setBusy(true); setError('')
    try {
      contacts.replace(await api.deleteContact(id)); setDraft(null); setNotice('איש הקשר נמחק.')
    } catch { setError('איש הקשר לא נמחק. אפשר לנסות שוב.') }
    finally { setBusy(false) }
  }

  if (sms) {
    const feedback = sms.result && smsStatus(sms.result)
    return <form className="preferences-form contact-editor" onSubmit={(event) => void submitSms(event)}>
      <h3>שליחת SMS</h3>
      <div className="contact-sms-recipient">
        <b dir="auto">{sms.contact.name}</b>
        <bdi dir="ltr">+{sms.contact.phone}</bdi>
      </div>
      <label>הודעה
        <textarea className="field" dir="auto" autoFocus rows={4} maxLength={500} required readOnly={busy || smsFinished}
          value={sms.text} onChange={(event) => setSms({ ...sms, text: event.target.value })} />
      </label>
      {feedback && <p role="status" className={smsState === 'sent' ? 'contact-save-hint' : 'form-error'}>{feedback}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="contact-actions">
        <button type="button" className="btn sm" disabled={busy} onClick={stop}>{smsFinished ? 'חזרה לאיש הקשר' : 'ביטול'}</button>
        {!smsFinished && <button className="btn primary sm" disabled={busy || !sms.text.trim()}>
          {busy ? 'ממתינה ל־Android…' : 'לאישור שליחה'}
        </button>}
      </div>
    </form>
  }

  const smsContact = draft && phoneContactPickerAvailable && canSave
    ? draft.fromPhone && draft.id === undefined
      ? { name: draft.name.trim(), phone: contactDigits(draft.phone) }
      : draft.phone === draft.originalPhone ? list.find((contact) => contact.id === draft.id) : undefined
    : undefined

  if (draft) return (
    <form className="preferences-form contact-editor" onSubmit={(e) => void save(e)}
      onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); stop() } }}>
      <h3>{draft.id !== undefined ? 'עריכת איש קשר' : draft.fromPhone ? 'איש קשר מהטלפון' : 'איש קשר חדש'}</h3>
      {draft.fromPhone && <p className="contact-save-hint">לחיצה על ״שמירה״ תוסיף את השם והמספר לאנשי הקשר של בינה במחשב.</p>}
      <label>שם וכינוי
        <input className="field" dir="auto" autoFocus={!draft.fromPhone || !draft.name} value={draft.name} maxLength={40} required disabled={busy}
          onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="למשל, דני / אחי" />
      </label>
      <label>מספר טלפון
        <input className="field" dir="ltr" type="tel" inputMode="tel" autoComplete="off" value={draft.phone} maxLength={30} required disabled={busy}
          onChange={(e) => setDraft({ ...draft, phone: e.target.value })} placeholder="054-1234567" />
      </label>
      {draft.originalPhone && draft.originalPhone !== draft.phone &&
        <p>המספר החדש יחול על בקשות עתידיות. הודעות שכבר תוזמנו שומרות את המספר המקורי.</p>}
      {smsContact &&
        <button type="button" className="btn sm contact-sms" disabled={busy}
          onClick={() => { setError(''); setSms({ contact: smsContact, text: '' }) }}>שליחת SMS</button>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="contact-actions">
        {draft.id !== undefined && <button type="button" className="btn sm contact-remove" disabled={busy}
          onClick={() => void remove(draft.id!)}><IconTrash width={16} height={16} aria-hidden="true" /> מחיקה</button>}
        <button type="button" className="btn sm" disabled={busy} onClick={stop}>ביטול</button>
        <button className="btn primary sm" disabled={busy || !canSave}>
          {busy ? 'מעדכנת…' : 'שמירה'}
        </button>
      </div>
    </form>
  )

  return (
    <section className="preferences-contacts" ref={contactList}>
      <div className="contacts-heading">
        <div className="contacts-entry-actions">
          {phoneContactPickerAvailable && <button type="button" className="btn primary sm" data-pick-contact
            onClick={() => void fromPhone()} disabled={picking || !contacts.value}>
            <IconPhone width={16} height={16} aria-hidden="true" /> {picking ? 'פותחת אנשי קשר…' : 'בחירה מהטלפון'}
          </button>}
          <button type="button" className={phoneContactPickerAvailable ? 'btn sm' : 'btn primary sm'} data-add-contact
            onClick={() => begin()} disabled={picking || !contacts.value}>
            <IconPlus width={16} height={16} aria-hidden="true" /> הוספה ידנית
          </button>
        </div>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="preferences-notice" role="status">{notice}</p>}
      {contacts.failed && <LoadIssue onRetry={() => void contacts.refresh()}>אנשי הקשר לא נטענו.</LoadIssue>}
      {contacts.value === null && !contacts.failed && <p role="status">טוענת אנשי קשר…</p>}
      {list.length > 6 && <input className="field" type="search" aria-label="חיפוש באנשי קשר" placeholder="חיפוש לפי שם או מספר"
        value={query} onChange={(e) => setQuery(e.target.value)} />}
      {contacts.value && list.length === 0 && <p className="empty-note">בינה משתמשת באנשי קשר שמורים כשמבקשים ממנה להכין טיוטת הודעה.</p>}
      {list.length > 0 && filtered.length === 0 && <p className="empty-note">לא נמצאו תוצאות.</p>}
      {filtered.length > 0 && <ul className="contact-list">
        {filtered.map((contact) => {
          const [name, ...aliases] = contact.name.split(/[/,()]/).map((part) => part.trim()).filter(Boolean)
          return <li key={contact.id}>
            <button type="button" className="contact-row" data-contact-id={contact.id} onClick={() => begin(contact)} aria-label={`עריכת ${contact.name}`}>
              <span className="contact-avatar" aria-hidden="true">{name ? Array.from(name)[0].toUpperCase() : '•'}</span>
              <span className="contact-details">
                <b dir="auto">{name || contact.name}</b>
                <span className="contact-secondary">
                  {aliases.length > 0 && <span dir="auto">{aliases.join(' · ')}</span>}
                  <bdi dir="ltr">+{contact.phone}</bdi>
                </span>
              </span>
              <IconChevron className="preferences-chevron" width={18} height={18} aria-hidden="true" />
            </button>
          </li>
        })}
      </ul>}
    </section>
  )
}

function Camera() {
  const camera = useSettingsResource(api.settings)
  const on = camera.value?.camera
  const [code, setCode] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async (value: string) => {
    setError(''); setBusy(true)
    try { camera.replace(await api.setCameraCode(value)); setCode(''); setAgain('') }
    catch { setError('הגדרת המצלמה לא נשמרה. אפשר לנסות שוב.') }
    finally { setBusy(false) }
  }
  return (
    <section className="settings-sec">
      <h3 className="dialog-h3"><IconShield width={16} height={16} />מצלמת המחשב</h3>
      {camera.failed && <LoadIssue onRetry={() => void camera.refresh()}>מצב המצלמה לא נטען.</LoadIssue>}
      {!camera.value ? !camera.failed && <p role="status">בודקת את מצב המצלמה…</p> : <>
        <p>{on ? 'פעילה. בינה מבקשת קוד ואישור לפני צילום, ומודיעה על מסך המחשב בזמן הצילום.'
          : 'כבויה. אפשר להפעיל אותה עם קוד אישי של ארבעה תווים לפחות.'}</p>
        <div className="preferences-form">
          <label>{on ? 'קוד חדש' : 'קוד אישי'}
            <input className="field" dir="ltr" type="password" inputMode="numeric" autoComplete="new-password"
              value={code} onChange={(e) => setCode(e.target.value)} disabled={busy} />
          </label>
          <label>אימות הקוד
            <input className="field" dir="ltr" type="password" inputMode="numeric" autoComplete="new-password"
              value={again} onChange={(e) => setAgain(e.target.value)} disabled={busy} />
          </label>
        </div>
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="row-end">
          {on && <button className="btn sm" disabled={busy} onClick={() => { if (confirm('לכבות את המצלמה?')) void save('') }}>לכבות</button>}
          <button className="btn primary sm" disabled={busy || code.trim().length < 4 || code !== again} onClick={() => void save(code)}>
            {busy ? 'מעדכנת…' : on ? 'להחליף קוד' : 'להפעיל'}
          </button>
        </div>
      </>}
    </section>
  )
}

function Connection() {
  const [server, setServer] = useState(auth.server)
  const [error, setError] = useState('')
  const save = () => {
    try {
      const url = new URL(server.trim())
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.hash || url.search) throw new Error()
    } catch {
      setError('הכתובת צריכה להתחיל ב־http:// או https:// ולהצביע על המחשב של בינה.')
      return
    }
    auth.setServer(server)
    location.reload()
  }
  return (
    <section className="settings-sec">
      <h3 className="dialog-h3"><IconGear width={16} height={16} />כתובת המחשב</h3>
      <p>הכתובת של מחשב בינה ברשת הביתית או ב־Tailscale.</p>
      <input className="field" aria-label="כתובת המחשב" dir="ltr" value={server}
        onChange={(e) => { setServer(e.target.value); setError('') }} inputMode="url"
        autoCapitalize="none" autoCorrect="off" spellCheck={false} placeholder="http://100.x.y.z:8420" />
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="row-end">
        <button className="btn primary sm" disabled={!server.trim() || server.trim() === auth.server}
          onClick={save}>שמירה וחיבור מחדש</button>
      </div>
    </section>
  )
}

const PREFERENCES = {
  phone: { title: 'הטלפון הזה', hint: 'התראות וסנכרון יומן Google', icon: IconBell },
  contacts: { title: 'אנשי קשר', hint: 'שמות וכינויים שבינה מכירה', icon: IconPhone },
  connections: { title: 'חיבורים', hint: 'מחשב, מכשירים מחוברים ו־Gmail', icon: IconGlobe },
  about: { title: 'פרופיל אישי', hint: 'איך לפנות אליך ומה חשוב לך', icon: IconHeart },
  memory: { title: 'זיכרון', hint: 'מה נשמר לשיחות עתידיות', icon: IconBrain },
  notes: { title: 'הערות', hint: 'דברים שביקשת לרשום', icon: IconNote },
  advanced: { title: 'מתקדם', hint: 'מצלמת המחשב ופרטי האפליקציה', icon: IconShield },
} as const
export type Preference = keyof typeof PREFERENCES
const NAV_SECTIONS: readonly { key: string; label: string; items: readonly Preference[]; theme?: true }[] = [
  { key: 'devices', label: 'מכשירים וחיבורים', items: ['phone', 'contacts', 'connections'] },
  { key: 'personal', label: 'המידע שלך', items: ['about', 'memory', 'notes'] },
  { key: 'display', label: 'תצוגה ואפליקציה', items: ['advanced'], theme: true },
]

export function SettingsDialog({ onClose, welcome, focus, onDevices, theme, onTheme }: {
  onClose: () => void
  welcome?: boolean
  focus?: Preference // opened straight on one page (from search, or from a tool that needs it): back leaves
  onDevices?: () => void
  theme?: 'dark' | 'light'
  onTheme?: () => void
}) {
  const [page, setPage] = useState<Preference | 'home'>(focus ?? (welcome && isNativeApp ? 'phone' : 'home'))
  const lastPage = useRef<Preference | null>(focus ?? null)
  const body = useRef<HTMLDivElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const close = () => {
    try { localStorage.setItem(SETUP_KEY, '1') } catch { /* fine */ }
    onClose()
  }
  const parentPage = () => {
    if (page === 'home' || welcome || page === focus) close()
    else setPage('home')
  }
  const { ref, present } = useModalFocus(parentPage)
  useBack(present, parentPage)
  useLayoutEffect(() => {
    if (!present) return
    body.current?.scrollTo(0, 0)
    if (page === 'home' && lastPage.current) {
      body.current?.querySelector<HTMLElement>(`[data-preference="${lastPage.current}"]`)?.focus({ preventScroll: true })
    } else if (page !== 'home' && !(focus && focus === page)) title.current?.focus({ preventScroll: true })
  }, [page, present, focus])
  const name = welcome ? 'רגע לפני שמתחילים' : page === 'home' ? 'הגדרות' : PREFERENCES[page].title
  return (
    <>
      <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={close} />
      <div className="dialog-wrap preferences-wrap" onClick={close} inert={!present}>
        <motion.div ref={ref} tabIndex={-1} className="dialog glass settings preferences" role="dialog" aria-modal aria-labelledby="set-title" onClick={(e) => e.stopPropagation()}
          initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }} transition={sheet}>
          <div className={`preferences-header${page === 'home' && !welcome ? ' preferences-header-home' : ''}`}>
            {page !== 'home' && !welcome && <button type="button" className="icon-btn preferences-back" aria-label="חזרה להגדרות" onClick={parentPage}>
              <IconChevron aria-hidden="true" />
            </button>}
            <h2 id="set-title" ref={title} tabIndex={-1}>{name}</h2>
            <button data-modal-focus={focus ? undefined : true} className="icon-btn" aria-label="סגירה" onClick={close}><IconX /></button>
          </div>
          <div className="preferences-body" ref={body}>
            {page === 'home' && <nav className="preferences-navigation" aria-label="מדורי הגדרות">
              {NAV_SECTIONS.map((section) => <section key={section.key} data-preference-group={section.key}>
                <h3 className="preferences-section-title">{section.label}</h3>
                <ul className="preferences-list">
                  {section.items.filter((option) => option !== 'phone' || isNativeApp).map((option) => {
                    const { title: label, hint, icon: Icon } = PREFERENCES[option]
                    return <li key={option}><button type="button" className="preferences-row" data-preference={option}
                      onClick={() => { lastPage.current = option; setPage(option) }}>
                      <span className="preferences-icon"><Icon width={19} height={19} aria-hidden="true" /></span>
                      <span className="preferences-label"><b>{label}</b><span>{hint}</span></span>
                      <IconChevron className="preferences-chevron" width={18} height={18} aria-hidden="true" />
                    </button></li>
                  })}
                  {section.theme && theme && onTheme && <li>
                    <button type="button" className="preferences-row" role="switch" aria-checked={theme === 'dark'} aria-label="מצב ערב" onClick={onTheme}>
                      <span className="preferences-icon"><IconMoon width={19} height={19} aria-hidden="true" /></span>
                      <span className="preferences-label"><b>מצב ערב</b><span>{theme === 'dark' ? 'פעיל' : 'כעת במצב יום'}</span></span>
                      <span className="preferences-switch" aria-hidden="true" />
                    </button>
                  </li>}
                </ul>
              </section>)}
            </nav>}
            {page === 'phone' && <>
              {welcome && <p>אפשר לאפשר לבינה להתריע ולסנכרן תזכורות ליומן בטלפון.</p>}
              <Phone />
              <CalendarLink />
            </>}
            {page === 'contacts' && <Contacts />}
            {page === 'connections' && <>
              {isNativeApp && <Connection />}
              {onDevices && <section className="settings-sec">
                <h3 className="dialog-h3"><IconPhone width={16} height={16} />מכשירים</h3>
                <p>צימוד מכשיר חדש ובדיקה מי מחובר לבינה.</p>
                <button type="button" className="btn sm" onClick={onDevices}>לניהול מכשירים</button>
              </section>}
              <Mail />
            </>}
            {page === 'about' && <AboutYou />}
            {page === 'memory' && <Memories focus={focus === 'memory'} />}
            {page === 'notes' && <Notes />}
            {page === 'advanced' && <>
              <Camera />
              <section className="settings-sec about">
                <img className="mark" src="icon.svg" alt="" aria-hidden />
                <div><b>בינה</b> <span className="hint" dir="ltr">v{VERSION}</span>
                  <div className="credit">נוצרה על ידי חננאל סבג</div></div>
              </section>
            </>}
          </div>
          {welcome && <div className="preferences-footer"><button className="btn primary" onClick={close}>מוכן</button></div>}
        </motion.div>
      </div>
    </>
  )
}
