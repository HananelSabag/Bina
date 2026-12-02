import { type FormEvent, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { emit } from './bus'
import { phoneContactPickerAvailable, pickPhoneContact } from './contactsPicker'
import type { Contact } from './protocol'
import { repeatName } from './taskChat'
import { IconBell, IconBrain, IconMessage } from './icons'
import { refusalOf } from './runs'
import { MAY_USE } from './tools'

const types = {
  reminder: { name: 'תזכורת', action: 'לשמור תזכורת' },
  task: { name: 'משימה שבינה תריץ', action: 'לשמור משימה' },
  draft: { name: 'הודעת WhatsApp', action: 'לקבוע את ההודעה' },
} as const

export type Kind = keyof typeof types
type RepeatKind = '' | 'daily' | 'workdays' | 'weekly' | 'monthly' | 'yearly' | 'days' | 'hours' | 'every-days'

const REPEAT_CHOICES: [RepeatKind, string][] = [
  ['', 'פעם אחת'], ['daily', 'כל יום'], ['workdays', 'בימי חול (א׳–ה׳)'], ['days', 'בימים מסוימים'],
  ['weekly', 'כל שבוע'], ['every-days', 'כל כמה ימים'], ['hours', 'כמה פעמים ביום'], ['monthly', 'כל חודש'], ['yearly', 'כל שנה'],
]
const DAYS: [string, string][] = [['sun', 'א׳'], ['mon', 'ב׳'], ['tue', 'ג׳'], ['wed', 'ד׳'], ['thu', 'ה׳'], ['fri', 'ו׳'], ['sat', 'ש׳']]

interface Routine {
  icon: string; label: string; kind: Kind; text: string; time: string
  repeat: RepeatKind; days?: string[]; every?: number; between?: string; nag?: boolean; title?: string; dayOfMonth?: number
  mayUse?: string[]
}

/** Ready-made routines (26.11): one tap fills the form; the user can still change anything before saving. */
const ROUTINES: Routine[] = [
  { icon: '', label: 'כדור / תרופה', kind: 'reminder', text: 'לקחת את הכדור', time: '09:00', repeat: 'daily', nag: true },
  { icon: '', label: 'לשתות מים', kind: 'reminder', text: 'לשתות כוס מים', time: '09:00', repeat: 'hours', every: 2, between: '09:00-21:00' },
  { icon: '', label: 'להוציא זבל', kind: 'reminder', text: 'להוציא את הזבל', time: '20:00', repeat: 'days', days: ['sun', 'wed'] },
  { icon: '', label: 'לשלם חשבונות', kind: 'reminder', text: 'לשלם חשבונות', time: '10:00', repeat: 'monthly', dayOfMonth: 10 },
  { icon: '', label: 'אימון', kind: 'reminder', text: 'אימון', time: '18:00', repeat: 'days', days: ['sun', 'tue', 'thu'] },
  { icon: '', label: 'להתקשר להורים', kind: 'reminder', text: 'להתקשר להורים', time: '11:00', repeat: 'weekly' },
  { icon: '', label: 'סיכום בוקר', kind: 'task', title: 'סיכום בוקר', time: '07:30', repeat: 'daily',
    text: 'סכמי לי את היום: מה ביומן, תזכורות, מזג האוויר ומה ללבוש. קצר.', mayUse: ['weather'] },
  { icon: '', label: 'מה מחכה מחר', kind: 'task', title: 'מה מחר', time: '21:30', repeat: 'workdays',
    text: 'תגידי לי בקצרה מה יש לי מחר ביומן ובתזכורות, ומה כדאי להכין מהערב.' },
  { icon: '', label: 'בוקר טוב לאישה', kind: 'draft', text: 'בוקר טוב חם ואוהב, בנוסח אחר כל יום', time: '08:00', repeat: 'daily' },
]

const pad = (n: number) => String(n).padStart(2, '0')
const localStamp = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`

/** The next time `hh:mm` comes around (on day-of-month `dom` when given). */
function nextAt(time: string, dom?: number): string {
  const [h, m] = time.split(':').map(Number)
  const now = new Date()
  const at = new Date(now)
  at.setHours(h, m, 0, 0)
  if (dom) {
    at.setDate(dom)
    if (at <= now) at.setMonth(at.getMonth() + 1)
  } else if (at <= now) at.setDate(at.getDate() + 1)
  return localStamp(at)
}

interface TaskCreateProps {
  initial?: { kind: Kind; text: string } // what he already wrote in a tool that had no model to fill it in
  onCancel: () => void
  onSaved: (date: Date) => void
  onBusy: (saving: boolean) => void
  online: boolean
  pending: boolean
}

export function TaskCreate({ initial, onCancel, onSaved, onBusy, online, pending }: TaskCreateProps) {
  const [kind, setKind] = useState<Kind>(initial?.kind ?? 'reminder')
  const [repeat, setRepeat] = useState<RepeatKind>('')
  const [days, setDays] = useState<string[]>(['sun'])
  const [every, setEvery] = useState(2)
  const [between, setBetween] = useState('08:00-22:00')
  const [nag, setNag] = useState(false)
  const [mayUse, setMayUse] = useState<string[]>([])
  const [text, setText] = useState(initial?.text ?? '')
  const [title, setTitle] = useState('')
  const [when, setWhen] = useState(() => nextAt('08:00'))
  const [contactLoad, setContactLoad] = useState(0)
  const [contacts, setContacts] = useState<Contact[] | null>()
  const [recipient, setRecipient] = useState('')
  const [phoneContact, setPhoneContact] = useState<{ name: string; phone: string } | null>(null)
  const [picking, setPicking] = useState(false)
  const [error, setError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const locking = useRef(false)

  useEffect(() => { heading.current?.focus({ preventScroll: true }) }, [])
  useEffect(() => {
    if (kind !== 'draft' || !online) return
    let active = true
    api.contacts().then(
      (rows) => { if (active) setContacts(rows) },
      () => { if (active) setContacts(null) },
    )
    return () => { active = false }
  }, [kind, online, contactLoad])

  function applyRoutine(r: Routine) {
    setKind(r.kind); setText(r.text); setTitle(r.title ?? ''); setRepeat(r.repeat)
    setDays(r.days ?? ['sun']); setEvery(r.every ?? 2); setBetween(r.between ?? '08:00-22:00'); setNag(!!r.nag); setMayUse(r.mayUse ?? [])
    setWhen(nextAt(r.time, r.dayOfMonth)); setError('')
    if (r.kind === 'draft') setRecipient('')
  }

  /** The form's choice as the core's fields (repeat_rule in reminders.py turns them into the stored rule). */
  function rule(): { repeat: string; days?: string[]; every?: number; hours_between?: string } {
    if (repeat === 'every-days') return { repeat: 'daily', every }
    if (repeat === 'days') return { repeat: 'days', days }
    if (repeat === 'hours') return { repeat: 'hours', every, hours_between: between }
    return { repeat }
  }
  /** The same rule in the words the core would show, for the request to Bina and the summary line. */
  function ruleWords(): string {
    const r = rule()
    if (r.repeat === 'days') return repeatName(`days:${(r.days ?? []).join(',')}`)
    if (r.repeat === 'hours') return repeatName(`hours/${r.every}@${r.hours_between}`)
    if (r.repeat === 'daily' && r.every && r.every > 1) return repeatName(`daily/${r.every}`)
    return repeatName(r.repeat)
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!online || locking.current) return
    const due = new Date(when)
    const words = text.trim()
    const chosen = contacts?.find((c) => c.id === Number(recipient))
    if (!Number.isFinite(due.getTime()) || due.getTime() <= Date.now()) { setError('בחר מועד עתידי.'); return }
    if (!words || (kind === 'task' && (!title.trim() || words.length < 5))) { setError('יש למלא את השדות המסומנים.'); return }
    if (repeat === 'days' && !days.length) { setError('בחר לפחות יום אחד.'); return }
    if (kind === 'draft' && ((!chosen && !phoneContact) || words.length < 2)) {
      setError('יש לבחור איש קשר ולכתוב בקצרה מה להכין.')
      return
    }

    locking.current = true
    setError('')
    onBusy(true)
    try {
      if (kind === 'draft') {
        // his own choices, straight to the tool: no conversation, no model (2.12). The number is his contact's, or the
        // one he picked on the phone, which goes along in his words (the core takes a number from nowhere else).
        const to = phoneContact?.phone ?? chosen?.phone ?? ''
        const run = await api.startRun('schedule_message', { args: { to, idea: words, when: localStamp(due), ...rule() },
          text: `הודעה ל${phoneContact ? `${phoneContact.name} ${phoneContact.phone}` : chosen?.name}: ${words}` })
        onSaved(due)
        emit('bina:run', run.id)
        return
      }
      if (kind === 'reminder') await api.addReminder({ text: words, when: localStamp(due), ...rule(), until_done: nag ? 15 : 0 })
      else await api.control.addTask({ title: title.trim(), instructions: words, when: localStamp(due), ...rule(), may_use: mayUse })
      onSaved(due)
    } catch (err) {
      setError(`לא נשמר. ${refusalOf(err).message}`)
    } finally {
      locking.current = false
      onBusy(false)
    }
  }

  return <>
    <div className="tasks-intro">
      <h1 ref={heading} id="tasks-title" tabIndex={-1}>משימה חדשה</h1>
    </div>
    <div className="routine-strip" role="list" aria-label="שגרות מוכנות">
      {ROUTINES.map((r) => (
        <button key={r.label} type="button" role="listitem" className={`routine-chip kind-${r.kind}`} disabled={pending}
          onClick={() => applyRoutine(r)}>
          <span className="routine-icon" aria-hidden>{r.kind === 'task' ? <IconBrain width={16} height={16} /> : r.kind === 'draft' ? <IconMessage width={16} height={16} /> : <IconBell width={16} height={16} />}</span>{r.label}
        </button>
      ))}
    </div>
    <form className="task-create task-editor task-create-form" onSubmit={(event) => void submit(event)}>
      <div className="kind-switch" role="radiogroup" aria-label="סוג">
        {(Object.keys(types) as Kind[]).map((k) => (
          <button key={k} type="button" role="radio" aria-checked={kind === k} className={`kind-pill kind-${k}`} disabled={pending}
            onClick={() => { setKind(k); setError(''); if (k !== 'reminder') setNag(false); if (k === 'task' && repeat === 'hours') setRepeat('daily') }}>
            {types[k].name}
          </button>
        ))}
      </div>
      {kind === 'task' && <label>שם המשימה
        <input name="title" dir="auto" maxLength={60} required disabled={pending} placeholder="למשל סיכום יומן הבוקר"
          value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>}
      {kind === 'draft' && <label>איש קשר בבינה
        <select name="recipient" value={recipient} required={!phoneContact} disabled={!contacts?.length || pending}
          onChange={(e) => { setRecipient(e.target.value); setPhoneContact(null); setError('') }}>
          <option value="">{contacts === undefined ? 'טוענת אנשי קשר…' : 'בחירת איש קשר'}</option>
          {contacts?.map((contact) => <option key={contact.id} value={contact.id}>{contact.name}</option>)}
        </select>
      </label>}
      {kind === 'draft' && phoneContactPickerAvailable && <div className="task-row-actions">
        <button type="button" className="task-button" disabled={picking || pending} onClick={() => {
          setPicking(true)
          setError('')
          void pickPhoneContact().then((selected) => { if (selected) setPhoneContact(selected) },
            () => setError('לא הצלחתי לפתוח את אנשי הקשר.')).finally(() => setPicking(false))
        }}>חיפוש באנשי הקשר בטלפון</button>
        {phoneContact && <p className="task-muted">נבחר: {phoneContact.name} <bdi>{phoneContact.phone}</bdi></p>}
      </div>}
      {kind === 'draft' && contacts?.length === 0 && !phoneContact && <p className="task-muted">אין עוד אנשי קשר בבינה.{' '}
        <button type="button" className="tool-link" onClick={() => emit('bina:settings', 'contacts')}>להוסיף בהגדרות</button></p>}
      {kind === 'draft' && contacts === null && <button className="task-button task-create-retry" type="button" onClick={() => {
        setContacts(undefined)
        setContactLoad((value) => value + 1)
      }}>טעינה מחדש של אנשי הקשר</button>}
      <label>{kind === 'task' ? 'מה בינה תעשה?' : kind === 'draft' ? 'מה להכין להודעה?' : 'על מה להזכיר?'}
        {kind === 'reminder'
          ? <input name="instructions" dir="auto" maxLength={300} required disabled={pending} value={text}
            onChange={(e) => setText(e.target.value)} placeholder="למשל, להוציא את הכביסה" />
          : <textarea name="instructions" dir="auto" rows={3} minLength={kind === 'task' ? 5 : 2} value={text}
            onChange={(e) => setText(e.target.value)} maxLength={kind === 'task' ? 1000 : 300}
            placeholder={kind === 'draft' ? 'למשל, בוקר טוב אישי בנוסח אחר בכל פעם' : 'למשל, סיכום האירועים שלי להיום'}
            required disabled={pending} />}
      </label>
      <fieldset className="task-create-timing">
        <legend>מתי</legend>
        <div className="task-create-timing-fields">
          <label>{repeat ? 'פעם ראשונה' : 'מועד'}
            <input name="when" type="datetime-local" dir="ltr" value={when} onChange={(e) => setWhen(e.target.value)}
              required disabled={pending} />
          </label>
          <label>חזרה
            <select value={repeat} disabled={pending} onChange={(event) => setRepeat(event.target.value as RepeatKind)}>
              {REPEAT_CHOICES.filter(([k]) => kind === 'reminder' || k !== 'hours').map(([key, value]) =>
                <option key={key} value={key}>{value}</option>)}
            </select>
          </label>
        </div>
        {repeat === 'days' && <div className="day-picks" role="group" aria-label="ימים">
          {DAYS.map(([key, name]) => (
            <button key={key} type="button" aria-pressed={days.includes(key)} className="day-pick" disabled={pending}
              onClick={() => setDays((d) => d.includes(key) ? d.filter((x) => x !== key) : [...d, key])}>{name}</button>
          ))}
        </div>}
        {(repeat === 'every-days' || repeat === 'hours') && <div className="task-create-timing-fields">
          <label>{repeat === 'hours' ? 'כל כמה שעות' : 'כל כמה ימים'}
            <input type="number" min={repeat === 'hours' ? 1 : 2} max={repeat === 'hours' ? 12 : 30} dir="ltr" value={every}
              disabled={pending} onChange={(e) => setEvery(Math.max(1, Number(e.target.value) || 1))} />
          </label>
          {repeat === 'hours' && <label>בין השעות
            <input dir="ltr" value={between} pattern="\d\d:\d\d-\d\d:\d\d" disabled={pending}
              onChange={(e) => setBetween(e.target.value)} />
          </label>}
        </div>}
        {repeat && <p className="task-muted rule-line">{ruleWords()}</p>}
      </fieldset>
      {kind === 'reminder' && <label className="nag-toggle">
        <input type="checkbox" checked={nag} disabled={pending} onChange={(e) => setNag(e.target.checked)} />
        <span><b>עד שאסמן ״בוצע״</b><span className="task-muted">תחזור כל 15 דקות (עד 6 פעמים) עד שתלחץ בוצע</span></span>
      </label>}
      {kind === 'task' && <fieldset className="task-create-timing may-use">
        <legend>מותר לה בלי לשאול</legend>
        {MAY_USE.map(([name, label]) => <label key={name} className="nag-toggle">
          <input type="checkbox" checked={mayUse.includes(name)} disabled={pending}
            onChange={(e) => setMayUse((m) => e.target.checked ? [...m, name] : m.filter((x) => x !== name))} />
          <span><b>{label}</b></span>
        </label>)}
      </fieldset>}
      {kind === 'draft' && <p className="task-muted">בינה תכין טיוטה במועד שבחרת. השליחה ב־WhatsApp נשארת בידיך.</p>}
      {!online && <p className="task-muted">צריך חיבור לבינה כדי להמשיך.</p>}
      {error && <p role="alert" className="task-error">{error}</p>}
      <div className="task-row-actions">
        <button className="task-button task-primary" type="submit" disabled={!online || pending || picking || (kind === 'draft' && !contacts?.length && !phoneContact)}>
          {pending ? 'שומרת…' : types[kind].action}
        </button>
        <button className="task-button" type="button" onClick={onCancel} disabled={pending}>ביטול</button>
      </div>
    </form>
  </>
}
