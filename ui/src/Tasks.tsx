import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { useBack } from './back'
import { listen, type TaskTarget } from './bus'
import { isDedicatedTaskChat, type TaskBrief, repeatName } from './taskChat'
import { useBina } from './context'
import { IconBell, IconBrain, IconCalendar, IconChevron, IconMessage, IconPlus, IconSpark } from './icons'
import type { BinaInbox, CalendarDay, ControlTask, Reminder } from './protocol'
import { refusalOf } from './runs'
import { type Kind, TaskCreate } from './TaskCreate'
import { MAY_USE } from './tools'
import './tasks.css'

const timeFormat = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const dateFormat = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'long' })
const headingFormat = new Intl.DateTimeFormat('he-IL', { weekday: 'long', day: 'numeric', month: 'long' })
const syncFormat = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' })
// one vocabulary on every screen (28.11): הסתיימה / נכשלה, משימה (she runs it), הודעה (WhatsApp she writes)
const runNames = {
  queued: 'מחכה להרצה', running: 'רצה עכשיו', succeeded: 'הסתיימה', failed: 'נכשלה',
  skipped: 'דולגה', cancelled: 'בוטלה',
} as const

const kinds = {
  automation: { label: 'משימה', icon: IconBrain },
  draft: { label: 'הודעה', icon: IconMessage },
  alarm: { label: 'שעון מעורר', icon: IconBell },
  calendar: { label: 'אירוע ליומן', icon: IconCalendar },
  reminder: { label: 'תזכורת', icon: IconBell },
}

function kindOf(r: Reminder): keyof typeof kinds {
  if (r.task) return 'automation'
  if (r.send_to) return 'draft'
  if (r.alarm) return 'alarm'
  if (r.duration) return 'calendar'
  return 'reminder'
}

function localDay(d: Date) {
  // Use wall-calendar days, including days with a DST shift.
  return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86_400_000
}

function dayLabel(d: Date, today: number) {
  const diff = localDay(d) - today
  if (diff === 0) return 'היום'
  if (diff === 1) return 'מחר'
  return headingFormat.format(d)
}

function localDateTime(d: Date) {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function EditTask({ reminder, close, saved }: { reminder: Reminder; close: () => void; saved: (r: Reminder) => void }) {
  const [initialText] = useState(reminder.text)
  const [initialWhen] = useState(() => localDateTime(new Date(reminder.due_at * 1000)))
  const [earliest] = useState(() => localDateTime(new Date()))
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  useBack(true, () => { if (!saving) close() })
  useEffect(() => { input.current?.focus() }, [])

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (saving) return
    const fields = new FormData(e.currentTarget)
    const title = String(fields.get('title') ?? '').trim()
    const when = String(fields.get('dueAt') ?? '')
    const date = new Date(when)
    const timeChanged = when !== initialWhen
    if (!title || !Number.isFinite(date.getTime()) || date.getTime() <= Date.now()) {
      setError('צריך להזין שם ומועד עתידי.')
      return
    }
    if (title === initialText && !timeChanged) {
      close()
      return
    }
    setSaving(true)
    setError('')
    try {
      saved(await api.updateReminder(reminder.id, {
        ...(title !== initialText && { text: title }),
        ...(timeChanged && { when: date.toISOString() }),
      }))
    } catch {
      setError('השינוי לא נשמר. אפשר לרענן את המשימות ולנסות שוב.')
      setSaving(false)
    }
  }

  return <form className="task-editor" onSubmit={(e) => void save(e)}>
    <label>שם<input ref={input} name="title" defaultValue={initialText} maxLength={300} required disabled={saving} dir="auto" /></label>
    <label>מועד<input name="dueAt" type="datetime-local" defaultValue={initialWhen}
      min={earliest} required disabled={saving} dir="ltr" /></label>
    {!!reminder.repeat && <p className="task-muted">המועד החדש יחול גם על ההופעות הבאות.</p>}
    {error && <p role="alert" className="task-error">{error}</p>}
    <div className="task-row-actions">
      <button className="task-button task-primary" type="submit" disabled={saving}>{saving ? 'שומרת…' : 'שמירה'}</button>
      <button className="task-button" type="button" onClick={close} disabled={saving}>ביטול עריכה</button>
    </div>
  </form>
}

/** A new item, opened with what he already wrote (a tool with no model to fill it in). */
export interface PlanNew { kind: Kind; text: string; key: number }

interface TaskRowProps {
  reminder: Reminder
  task?: ControlTask
  editing: boolean
  startEdit: () => void
  stopEdit: () => void
  saved: (r: Reminder) => void
  ask: (text: string, brief: TaskBrief) => void
  dismiss: () => void
  cancelled: (id: number) => void
  online: boolean
  allowed?: string[] // a task's standing permissions (undefined: not a task, or not loaded)
  onAllowed: (id: number, allowed: string[]) => void
  onRun: (id: number) => void
  withDate?: boolean
  overdue?: boolean
}

function TaskRow({ reminder: r, task, editing, startEdit, stopEdit, saved, ask, dismiss, cancelled, online, allowed, onAllowed, onRun, withDate, overdue }: TaskRowProps) {
  const [cancelState, setCancelState] = useState<'hidden' | 'asking' | 'saving' | 'failed'>('hidden')
  const kind = kindOf(r)
  const { icon: Icon, label } = kinds[kind]
  const d = new Date(r.due_at * 1000)
  const editable = r.state === 'pending' && !r.alarm
  const fired = r.state === 'fired'
  const draftFailed = r.state === 'draft_failed'
  const kindLabel = draftFailed ? 'ההודעה לא נכתבה' : fired && kind === 'draft' && r.message ? 'הודעה מוכנה' : label
  const runStatus = task?.status
  const details = r.task || (kind === 'draft' && !draftFailed ? r.message || r.compose : '')

  async function cancelTask() {
    setCancelState('saving')
    try {
      await api.cancelReminder(r.id)
      cancelled(r.id)
    } catch {
      setCancelState('failed')
    }
  }

  return <details className="task-entry" id={`task-reminder-${r.id}`}>
    <summary className="task-entry-head">
      <span className={`task-entry-icon task-kind-${kind}`} aria-hidden="true"><Icon width={19} height={19} /></span>
      <span className="task-entry-main">
        <span className="task-title" dir="auto">{r.text}</span>
        <span className={draftFailed ? 'task-entry-label task-error' : 'task-entry-label'}>{kindLabel}{r.repeat && ` · ${repeatName(r.repeat)}`}{!!r.nag && ' · עד שתסמן בוצע'}</span>
      </span>
      <span className="task-entry-when">
        {withDate && <span>{dateFormat.format(d)}</span>}
        <time dateTime={d.toISOString()}>{timeFormat.format(d)}</time>
        {overdue && <span className="task-past">ממתינה</span>}
      </span>
      <IconChevron className="task-entry-chevron" width={16} height={16} aria-hidden="true" />
    </summary>
    <div className="task-entry-detail">
      {details && <p className="task-detail-text" dir="auto">{details}</p>}
      {kind === 'calendar' && <p className="task-muted">{r.duration} דקות</p>}
      {!!runStatus && <p className={runStatus === 'failed' ? 'task-error' : 'task-muted'}>
        {runNames[runStatus]}{task?.last_error ? ` · ${task.last_error}` : ''}
      </p>}
      {!!r.alarm && r.state === 'pending' && <p className="task-muted">אם השעון כבר נקבע בטלפון, אפשר לשנות אותו באפליקציית השעון.</p>}
      {kind === 'automation' && r.state === 'pending' && !editing && allowed && <div className="task-allowed" role="group" aria-label="מותר לה בלי לשאול"><span className="task-muted">מותר לה בלי לשאול:</span>
          {MAY_USE.map(([name, words]) => <button key={name} type="button" className="day-pick wide" aria-pressed={allowed.includes(name)} disabled={!online}
            onClick={() => onAllowed(r.id, allowed.includes(name) ? allowed.filter((x) => x !== name) : [...allowed, name])}>{words}</button>)}
        </div>}
      {editing ? <EditTask reminder={r} close={stopEdit} saved={saved} /> : <div className="task-row-actions">
        {kind === 'automation' && r.state === 'pending' && <button className="task-button task-primary" type="button"
          disabled={!online || runStatus === 'queued' || runStatus === 'running'} onClick={() => onRun(r.id)}>
          {runStatus === 'running' ? 'רצה עכשיו' : runStatus === 'queued' ? 'מחכה להרצה' : 'להריץ עכשיו'}</button>}
        {editable && <>
          <button className="task-button" type="button" onClick={startEdit} aria-label={`עריכת ${r.text}`}>עריכה</button>
          <button className="task-button" type="button" onClick={() => ask(
            `אני רוצה לשנות את ״${r.text}״ (משימה מס׳ ${r.id}). השינוי: `,
            { intent: 'change', title: r.text, kind: label, at: r.due_at, repeat: r.repeat },
          )}>
            <IconSpark width={16} height={16} aria-hidden="true" /> לבקש שינוי
          </button>
          {cancelState === 'hidden' && <button className="task-button task-quiet" type="button" disabled={!online}
            onClick={() => setCancelState('asking')}>{r.repeat ? 'ביטול סדרה' : 'ביטול משימה'}</button>}
        </>}
        {fired && kind === 'draft' && r.message && <button className="task-button task-primary" type="button"
          onClick={() => api.openOutside(`https://wa.me/${encodeURIComponent(r.send_to)}?text=${encodeURIComponent(r.message)}`)}>
          פתיחה ב־WhatsApp
        </button>}
        {(fired || draftFailed) && <button className="task-button" type="button" onClick={dismiss} disabled={!online}>
          {kind === 'draft' && !draftFailed ? 'סימון כטופלה' : 'ראיתי'}
        </button>}
      </div>}
      {editable && !editing && cancelState !== 'hidden' && <div className="task-cancel">
        <p>{r.repeat ? 'לבטל את המועד הזה ואת החזרות הבאות?' : 'לבטל את המשימה הזאת?'}</p>
        {cancelState === 'failed' && <p role="alert" className="task-error">הביטול לא נשמר. אפשר לנסות שוב.</p>}
        <div className="task-row-actions">
          <button className="task-button task-danger" type="button" onClick={() => void cancelTask()}
            disabled={cancelState === 'saving' || !online}>{cancelState === 'saving' ? 'מבטלת…' : 'כן, לבטל'}</button>
          <button className="task-button" type="button" onClick={() => setCancelState('hidden')} disabled={cancelState === 'saving'}>להשאיר</button>
        </div>
      </div>}
    </div>
  </details>
}

interface Schedule {
  reminders: Reminder[]
  runs: ControlTask[]
  box: BinaInbox | null
}

function CalendarToday({ snapshot, day }: { snapshot?: CalendarDay | null; day: string }) {
  const syncedAt = snapshot?.synced_at
  const events = snapshot?.events ?? []
  const list = (items: CalendarDay['events']) => <ul className="task-calendar-list">
    {items.map((event, i) => {
      const label = event.all_day ? 'כל היום' : event.start.slice(0, 10) < day ? 'כבר התחיל' : event.start.slice(11)
      return <li key={`${i}-${event.start}`}>
        <div>
          <span className="task-title" dir="auto">{event.title || 'אירוע ללא שם'}</span>
          {event.location && <span className="task-entry-label" dir="auto">{event.location}</span>}
        </div>
          <span className="task-calendar-when" dir="auto">{label}</span>
      </li>
    })}
  </ul>
  return <section className="task-calendar" aria-labelledby="task-calendar-title">
    <div className="task-calendar-head">
      <h3 id="task-calendar-title"><IconCalendar width={18} height={18} aria-hidden="true" /> יומן מהטלפון</h3>
      {syncedAt && <time className="task-muted" dateTime={new Date(syncedAt * 1000).toISOString()}>
        סונכרן {syncFormat.format(syncedAt * 1000)}
      </time>}
    </div>
    {snapshot === null ? <p className="task-muted">אין כרגע נתוני סנכרון.</p> :
      snapshot === undefined ? <p className="task-muted">טוענת את היומן…</p> :
      !syncedAt ? <p className="task-muted">אפשר לחבר את היומן דרך הגדרות בינה בטלפון.</p> :
      events.length ? list(events.slice(0, 3)) : <p className="task-muted">אין עוד אירועים להיום ביומן.</p>}
    {events.length > 3 && <details className="tasks-fold task-calendar-more">
      <summary>עוד {events.length - 3} היום<IconChevron width={16} height={16} aria-hidden="true" /></summary>
      {list(events.slice(3))}
    </details>}
  </section>
}

type Filter = 'all' | 'reminder' | 'draft' | 'automation'
const FILTERS: [Filter, string][] = [['all', 'הכל'], ['reminder', 'תזכורות'], ['draft', 'הודעות'], ['automation', 'משימות']]
const passes = (f: Filter, r: Reminder) => f === 'all' || (f === 'reminder' ? !['draft', 'automation'].includes(kindOf(r)) : kindOf(r) === f)

/** The schedule (לו״ז, 28.11): everything time-based in one list by day, filtered by kind. What already went off
 *  waits in "מחכה לך" on the home screen, so it isn't repeated here. */
export function Tasks({ onClose, onAsk, target, create }: {
  onClose: () => void; onAsk: (prompt: string, existingId?: string, brief?: TaskBrief) => void; target?: TaskTarget | null
  create?: PlanNew | null
}) {
  const { state, dismissReminder } = useBina()
  const [schedule, setSchedule] = useState<Schedule | null>(null)
  const [calendar, setCalendar] = useState<{ day: string; snapshot: CalendarDay | null }>()
  const [error, setError] = useState(false)
  const [editId, setEditId] = useState<number | null>(null)
  const [notice, setNotice] = useState('')
  const [now, setNow] = useState(() => new Date())
  const [creating, setCreating] = useState(!!create)
  const [asked, setAsked] = useState(create)
  const [prefill, setPrefill] = useState(create ?? null) // what came from a tool, in the form that's open
  if (create && create !== asked) { setAsked(create); setPrefill(create); setCreating(true) }
  const [savingNew, setSavingNew] = useState(false)
  // a target from a notification always lands on the full list (the filter belongs to the target it was set under)
  const [chosen, setChosen] = useState<{ target: typeof target; filter: Filter }>({ target, filter: 'all' })
  const filter = chosen.target === target ? chosen.filter : 'all'
  const setFilter = (f: Filter) => setChosen({ target, filter: f })
  const request = useRef(0)
  const main = useRef<HTMLElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const createButton = useRef<HTMLButtonElement>(null)
  const focusedTarget = useRef<TaskTarget | null>(null)
  const online = state.connection === 'open'
  const day = localDateTime(now).slice(0, 10)
  const today = localDay(now)
  useBack(creating, handleBack) // the tab itself is left with the tab bar; only the new-item form takes the back gesture
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])

  const refresh = useCallback(async (active: () => boolean = () => true) => {
    const id = ++request.current
    void api.calendarDay(day).then((snapshot) => {
      if (active() && id === request.current) setCalendar({ day, snapshot })
    }, () => {
      if (active() && id === request.current) setCalendar((current) => current?.day === day ? current : { day, snapshot: null })
    })
    try {
      const [reminders, runs, box] = await Promise.all([api.reminders(), api.control.tasks().catch(() => []), api.inbox().catch(() => null)])
      if (!active() || id !== request.current) return
      setSchedule({ reminders, runs, box })
      setError(false)
    } catch {
      if (active() && id === request.current) setError(true)
    }
  }, [day])
  useEffect(() => {
    let active = true
    const load = () => { if (active && !document.hidden) void refresh(() => active) }
    void Promise.resolve().then(load)
    const poll = window.setInterval(load, 20_000)
    document.addEventListener('visibilitychange', load)
    const offCalendar = listen('bina:calendar-updated', load)
    return () => {
      active = false
      window.clearInterval(poll)
      document.removeEventListener('visibilitychange', load)
      offCalendar()
    }
  }, [refresh, online, state.reminderTick])

  useEffect(() => {
    if (!target || focusedTarget.current === target || !schedule || creating) return
    const item = main.current?.querySelector<HTMLElement>(`#task-${target.kind}-${target.id}`)
    if (!item) return
    focusedTarget.current = target
    let group = item.parentElement?.closest('details')
    while (group) {
      group.open = true
      group = group.parentElement?.closest('details')
    }
    if (item instanceof HTMLDetailsElement) item.open = true
    item.scrollIntoView({ block: 'center' })
    const focus = item.querySelector('summary') ?? item
    focus.focus({ preventScroll: true })
  }, [target, schedule, creating])

  function handleBack() {
    if (creating) {
      if (!savingNew) closeCreate()
    } else onClose()
  }

  function closeCreate() {
    setCreating(false)
    requestAnimationFrame(() => createButton.current?.focus({ preventScroll: true }))
  }

  function created() {
    closeCreate()
    setFilter('all')
    setNotice('המשימה נשמרה.')
    void refresh()
  }

  function setAllowed(id: number, allowed: string[]) {
    api.setAllowed(id, allowed).then((box) => setSchedule((current) => current && { ...current, box }),
      (e: unknown) => setNotice(refusalOf(e).message))
  }

  function runNow(id: number) {
    if (state.model?.game_mode) { setNotice('מצב משחק: המודל ירד מהכרטיס, אז המשימה לא יכולה לרוץ עכשיו.'); return }
    api.control.runTask(id).then(() => { setNotice('המשימה התחילה. התוצאה תופיע כאן וב״מחכה לך״.'); void refresh() },
      (e: unknown) => setNotice(refusalOf(e).message))
  }

  function saved(r: Reminder) {
    setEditId(null)
    setNotice('השינוי נשמר.')
    setSchedule((current) => current && { ...current, reminders: current.reminders.map((old) => old.id === r.id ? r : old) })
    void refresh()
  }

  function cancelled(id: number) {
    setEditId(null)
    setNotice('המשימה בוטלה.')
    setSchedule((current) => current && { ...current, reminders: current.reminders.filter((r) => r.id !== id) })
    void refresh()
  }

  const groups = new Map<number, Reminder[]>()
  const later: Reminder[] = []
  const waiting: Reminder[] = []
  const fired: Reminder[] = []
  const runs = schedule?.runs ?? []
  const ordered = [...(schedule?.reminders ?? [])].filter((r) => passes(filter, r)).sort((a, b) => a.due_at - b.due_at || a.id - b.id)
  for (const r of ordered) {
    if (r.state === 'fired' || r.state === 'draft_failed') {
      fired.push(r)
      continue
    }
    if (r.state !== 'pending') continue
    const day = localDay(new Date(r.due_at * 1000))
    if (day < today) waiting.push(r)
    else if (day >= today + 7) later.push(r)
    else {
      const group = groups.get(day)
      if (group) group.push(r)
      else groups.set(day, [r])
    }
  }
  const showRuns = filter === 'all' || filter === 'automation'
  const active = showRuns ? runs.filter((r) => r.status === 'queued' || r.status === 'running') : []
  const completed = showRuns ? runs.filter((r) => (r.run_id != null || r.pending === false) && r.status && r.status !== 'queued' && r.status !== 'running')
    .sort((a, b) => (b.last_run ?? b.due_at) - (a.last_run ?? a.due_at)) : []
  // what she sent and wrote this month, apart from what's listed above
  const listed = new Set(completed.map((r) => `task-run-${r.run_id}`))
  const past = (schedule?.box?.sent ?? []).filter((x) => !listed.has(x.key) && (x.kind === 'message' ? filter === 'all' || filter === 'draft' : showRuns))
  const todayTasks = groups.get(today) ?? []
  const upcoming = [...groups.entries()].filter(([date]) => date !== today)
  const nothing = !error && !waiting.length && !active.length && !todayTasks.length && !upcoming.length && !later.length
  const missingTarget = target && schedule && !error && (target.kind === 'reminder'
    ? !schedule.reminders.some((r) => r.id === target.id) : !runs.some((r) => r.run_id === target.id))
  const byId = new Map(runs.map((r) => [r.id, r]))
  const dedicatedThread = (id?: string | null) => state.conversations.find((item) =>
    item.id === id && isDedicatedTaskChat(item.title))?.id
  const row = (r: Reminder, withDate = false, overdue = false) => <TaskRow key={r.id} reminder={r}
    task={byId.get(r.id)} editing={editId === r.id} startEdit={() => { setNotice(''); setEditId(r.id) }}
    stopEdit={() => setEditId(null)} saved={saved} ask={(text, brief) => onAsk(text, dedicatedThread(r.conversation_id), brief)}
    dismiss={() => dismissReminder(r.id)}
    allowed={schedule?.box?.planned.find((p) => p.id === r.id && p.kind === 'task')?.allowed} onAllowed={setAllowed} onRun={runNow}
    cancelled={cancelled} online={online} withDate={withDate} overdue={overdue} />
  const runRow = (r: ControlTask) => {
    const runHead = <>
      <span className="task-entry-icon task-kind-automation" aria-hidden="true"><IconBrain width={19} height={19} /></span>
      <span className="task-entry-main">
        <span className="task-title" dir="auto">{r.title}</span>
        <span className={r.status === 'failed' ? 'task-error' : 'task-entry-label'}>{r.status && runNames[r.status]}</span>
      </span>
      <span className="task-entry-when">{r.last_run ? timeFormat.format(new Date(r.last_run * 1000)) : ''}</span>
    </>
    if (r.run_id == null || (!r.result && !r.last_error && !r.conversation_id)) {
      return <div className="task-run-line" key={r.id} id={r.run_id == null ? undefined : `task-run-${r.run_id}`} tabIndex={-1}>{runHead}</div>
    }
    return <details className="task-entry" key={r.run_id} id={`task-run-${r.run_id}`}>
      <summary className="task-entry-head">{runHead}<IconChevron className="task-entry-chevron" width={16} height={16} aria-hidden="true" /></summary>
      <div className="task-entry-detail">
        {r.status === 'succeeded' && r.result && <p className="task-detail-text" dir="auto">{r.result}</p>}
        {r.last_error && <p className="task-error" dir="auto">{r.last_error}</p>}
        <button className="task-button" type="button" onClick={() => {
          const thread = dedicatedThread(r.conversation_id)
          onAsk(thread ? '' : `עזרי לי עם המשימה ״${r.title}״ (הרצה מס׳ ${r.run_id}). `, thread,
            { intent: 'run', title: r.title, kind: 'אוטומציה', at: r.last_run ?? undefined, repeat: r.repeat })
        }}>
          לפתוח שיחת משימה
        </button>
      </div>
    </details>
  }

  return <main className="tasks-screen" ref={main} aria-labelledby="tasks-title">
    <div className="tasks-layout">
      {creating && <header className="tasks-header">
        <button className="task-button tasks-back" type="button" onClick={handleBack} disabled={savingNew}>
          <span aria-hidden="true">→</span> ללו״ז
        </button>
      </header>}
      {!creating && <div className="tasks-intro">
        <div>
          <h1 id="tasks-title" ref={heading} tabIndex={-1}>לו״ז</h1>
          <time className="tasks-date" dateTime={day}>{headingFormat.format(now)}</time>
        </div>
        <button ref={createButton} className="task-button task-primary" type="button" onClick={() => {
          setNotice('')
          setPrefill(null) // a plain new one
          setCreating(true)
        }}><IconPlus width={19} height={19} aria-hidden="true" /> חדש</button>
      </div>}
      {creating ? <TaskCreate key={prefill?.key ?? 0} initial={prefill ?? undefined} online={online} pending={savingNew} onBusy={setSavingNew}
        onCancel={closeCreate} onSaved={created} /> : <>
      <nav className="task-view-nav" aria-label="סינון לפי סוג">
        {FILTERS.map(([id, label]) => <button key={id} type="button" aria-pressed={filter === id} aria-controls="tasks-view"
          onClick={() => setFilter(id)}>{label}</button>)}
      </nav>
      <div className="tasks-content" id="tasks-view">
        {error && <div className="task-notice" role="alert">
          <span>{schedule ? 'הלוח לא התעדכן. מוצג העדכון האחרון.' : 'הלוח לא נטען. כדאי לבדוק את החיבור לבינה.'}</span>
          <button className="task-button" type="button" onClick={() => void refresh()}>לרענן</button>
        </div>}
        {notice && <div className="task-notice" role="status">{notice}</div>}
        {missingTarget && <p className="task-empty" role="status">הפריט מההתראה אינו מופיע עוד בלוח.</p>}
        {!schedule && !error && <p className="task-empty" role="status">טוענת את המשימות…</p>}
        {!!schedule && <>
          {nothing && <p className="task-empty">{filter === 'all' ? 'שום דבר לא מתוזמן.' : 'אין כאן כלום מהסוג הזה.'}</p>}
          {!!active.length && <section className="tasks-group">
            <h2>רצה עכשיו</h2>
            <div className="task-list">{active.map(runRow)}</div>
          </section>}
          {(!!todayTasks.length || !!waiting.length || filter === 'all') && <section className="tasks-group">
            <h2>היום</h2>
            <div className="task-list">{waiting.map((r) => row(r, true, true))}{todayTasks.map((r) => row(r))}</div>
            {filter === 'all' && <CalendarToday day={day} snapshot={calendar?.day === day ? calendar.snapshot : undefined} />}
          </section>}
          {!!upcoming.length && <div className="tasks-timeline">
            {upcoming.map(([date, rows]) => {
              const due = new Date(rows[0].due_at * 1000)
              return <section className="tasks-group tasks-timeline-day" key={date}>
                <h2><time dateTime={localDateTime(due).slice(0, 10)}>{dayLabel(due, today)}</time>
                  {date === today + 1 && <span>{dateFormat.format(due)}</span>}
                </h2>
                <div className="task-list">{rows.map((r) => row(r))}</div>
              </section>
            })}
          </div>}
          {!!later.length && <details className="tasks-fold">
            <summary>תאריכים מאוחרים יותר<IconChevron width={18} height={18} aria-hidden="true" /></summary>
            <div className="task-list">{later.map((r) => row(r, true))}</div>
          </details>}
          {!!fired.length && <details className="tasks-fold">
            <summary>הגיעו ומחכות לך ({fired.length})<IconChevron width={18} height={18} aria-hidden="true" /></summary>
            <div className="task-list">{[...fired].reverse().map((r) => row(r, true))}</div>
          </details>}
          {!!completed.length && <details className="tasks-fold">
            <summary>תוצאות אחרונות<IconChevron width={18} height={18} aria-hidden="true" /></summary>
            <div className="task-list">{completed.filter((r, i) => i < 12 || (target?.kind === 'run' && r.run_id === target.id)).map(runRow)}</div>
          </details>}
          {!!past.length && <details className="tasks-fold">
            <summary>מהחודש האחרון ({past.length})<IconChevron width={18} height={18} aria-hidden="true" /></summary>
            <div className="task-list">{past.map((x) => {
              const Icon = x.kind === 'message' ? IconMessage : IconBrain
              return <details className="task-entry" key={x.key}>
                <summary className="task-entry-head">
                  <span className="task-entry-icon" aria-hidden="true"><Icon width={19} height={19} /></span>
                  <span className="task-entry-main"><span className="task-title" dir="auto">{x.title}</span>
                    <span className="task-entry-label" dir="auto">{x.body.slice(0, 60)}</span></span>
                  <span className="task-entry-when"><span>{dateFormat.format(new Date(x.at * 1000))}</span><time>{timeFormat.format(new Date(x.at * 1000))}</time></span>
                  <IconChevron className="task-entry-chevron" width={16} height={16} aria-hidden="true" />
                </summary>
                <div className="task-entry-detail">
                  <p className="task-detail-text" dir="auto">{x.body}</p>
                  <div className="task-row-actions">
                    {x.wa && <button className="task-button" type="button" onClick={() => api.openOutside(x.wa!)}>לפתוח שוב ב-WhatsApp</button>}
                    {x.kind === 'task' && dedicatedThread(x.conversation_id) && <button className="task-button" type="button"
                      onClick={() => onAsk('', dedicatedThread(x.conversation_id))}>לפתוח שיחת משימה</button>}
                  </div>
                </div>
              </details>
            })}</div>
          </details>}
        </>}
      </div>
      </>}
    </div>
  </main>
}
