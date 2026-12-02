// One tool, from the tap to the result (30.11, finished in 2.12). The run itself lives on the computer (core/bina/runs.py):
// this sheet only starts it and looks at it, so closing it, locking the phone or losing the connection loses nothing.
//
// Pages in one sheet: the tool (what to run), the run (what's happening, a card to approve, the result), Claude's thread,
// the history. A page opened from a result goes on top of it, and back returns to it.

import { AnimatePresence, motion } from 'motion/react'
import { type FormEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, isNativeApp, type ToolEntry } from './api'
import { back, useBack } from './back'
import { emit, listen, type ToolOpen } from './bus'
import { BinaText } from './Chat'
import { ConnectionNote } from './ConnectionNote'
import { useBina } from './context'
import { IconAlert, IconCheck, IconChevron, IconCopy, IconMic, IconTrash, IconX } from './icons'
import { Outcome } from './Outcome'
import type { ToolRun } from './protocol'
import { Rosette } from './Rosette'
import { ago, elapsed, plainText } from './runText'
import { isActive, isOver, refusalOf, runLine, runTitle, useHistory, useRun, usually, viewRun } from './runs'
import { copyText } from './text'
import { ToolIcon } from './ToolIcon'
import { addShortcut, cutThread, EMPTY_OK, FORM_KIND, oldThread, reloadTools, REPEATABLE, threadCut, useTools } from './tools'
import { dictate, voiceAvailable } from './voice'
import './tools.css'

type NewPage =
  | { kind: 'tool'; name: string; text: string; auto: boolean; note: string }
  | { kind: 'run'; id: string }
  | { kind: 'history' }
type Page = NewPage & { key: number; at: number }

interface Nav {
  replace: (p: NewPage) => void
  push: (p: NewPage) => void
  back: () => void
  close: () => void
  deep: boolean // there's a page under this one
}

const CLAUDE = 'ask_claude'
const toolPage = (o: ToolOpen): NewPage => ({ kind: 'tool', name: o.name, text: o.text ?? '', auto: !!o.auto, note: o.note ?? '' })

function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!on) return
    const t = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(t)
  }, [on])
  return now
}

function Head({ title, nav }: { title: string; nav: Nav }) {
  return <div className="sheet-head">
    {nav.deep && <button type="button" className="icon-btn sheet-back" aria-label="חזרה" onClick={nav.back}><IconChevron /></button>}
    <h2>{title}</h2>
    <button type="button" className="icon-btn" aria-label="סגירה" onClick={nav.close}><IconX /></button>
  </div>
}

// ---------- what went wrong, and where to put it right ----------

interface Problem { message: string; detail: string; fix: string }

const SETTINGS_LABEL: Record<string, string> = {
  advanced: 'לקבוע קוד', connections: 'לחבר את המייל', phone: 'לחבר את היומן', contacts: 'לאנשי הקשר',
}

function Fixes({ problem, tool, text, onRetry, nav }: { problem: Problem; tool: string; text: string; onRetry?: () => void; nav: Nav }) {
  const { setGameMode, retryConnection } = useBina()
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState('')
  const { fix } = problem
  const form = FORM_KIND[tool]
  const buttons: ReactNode[] = []
  if (fix.startsWith('settings/') && (isNativeApp || fix !== 'settings/phone')) { // the calendar is connected on the phone
    const page = fix.slice('settings/'.length)
    buttons.push(<button key="s" type="button" className="tool-go" onClick={() => emit('bina:settings', page)}>{SETTINGS_LABEL[page] ?? 'להגדרות'}</button>)
  }
  if (fix === 'on') {
    buttons.push(<button key="on" type="button" className="tool-go" disabled={busy} onClick={() => {
      setBusy(true)
      api.control.setTool(tool, true).then(() => { reloadTools(); setDone('הכלי דלוק. אפשר להריץ.') }, (e: unknown) => setDone(refusalOf(e).message)).finally(() => setBusy(false))
    }}>להדליק את הכלי</button>)
  }
  if ((fix === 'form' || fix === 'game') && form) {
    buttons.push(<button key="f" type="button" className="tool-go" onClick={() => { nav.close(); emit('bina:plan-new', { kind: form, text }) }}>למלא ביד</button>)
  }
  if (fix === 'game') {
    buttons.push(<button key="g" type="button" className={form ? 'tool-ghost' : 'tool-go'} disabled={busy} onClick={() => {
      setBusy(true)
      setGameMode(false).then(() => setDone('המודל נטען. זה לוקח עד דקה, ואז אפשר לנסות שוב.'), (e: unknown) => setDone(refusalOf(e).message)).finally(() => setBusy(false))
    }}>לצאת ממצב משחק</button>)
  }
  if (fix === 'offline') buttons.push(<button key="o" type="button" className="tool-ghost" onClick={retryConnection}>להתחבר שוב</button>)
  if (onRetry && fix !== 'on' && fix !== 'game' && !fix.startsWith('settings/')) {
    buttons.push(<button key="r" type="button" className={buttons.length ? 'tool-ghost' : 'tool-go'} onClick={onRetry}>לנסות שוב</button>)
  } else if (onRetry && buttons.length) {
    buttons.push(<button key="r" type="button" className="tool-ghost" onClick={onRetry}>לנסות שוב</button>)
  }
  return <>
    {buttons.length > 0 && <div className="tool-acts">{buttons}</div>}
    {done && <p className="tool-quiet" role="status">{done}</p>}
  </>
}

function Trouble({ problem, children }: { problem: Problem; children?: ReactNode }) {
  return <div className="run-failed" role="alert">
    <p><IconAlert width={20} height={20} aria-hidden /><span>{problem.message}</span></p>
    {problem.detail && problem.detail !== problem.message && <details><summary>פרטים טכניים</summary><pre dir="auto">{problem.detail}</pre></details>}
    {children}
  </div>
}

// ---------- the input ----------

function Words({ value, set, entry, rows, disabled, onEnter, focus = true }: {
  value: string; set: (v: string) => void; entry: ToolEntry; rows: number; disabled?: boolean; onEnter?: () => void; focus?: boolean
}) {
  const [listening, setListening] = useState(false)
  const max = entry.max ?? 0
  const left = max ? max - value.length : 1
  const speak = () => {
    setListening(true)
    dictate().then((said) => { if (said) set(value.trim() ? `${value.trimEnd()} ${said}` : said) }, () => { /* nothing heard, or closed */ })
      .finally(() => setListening(false))
  }
  return <div className="tool-words">
    <textarea className="tool-input" dir="auto" rows={rows} value={value} placeholder={entry.hint} aria-label={entry.title} disabled={disabled}
      autoFocus={focus} onChange={(e) => set(e.target.value)}
      onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing && onEnter && (e.ctrlKey || e.metaKey || rows === 1)) { e.preventDefault(); onEnter() } }} />
    {voiceAvailable && !disabled && <button type="button" className="icon-btn tool-mic" aria-label={listening ? 'מקשיבה' : 'הקלדה קולית'} aria-pressed={listening}
      disabled={listening} onClick={speak}><IconMic width={20} height={20} /></button>}
    {left < 0 && <p className="tool-error">הטקסט ארוך ב-{(-left).toLocaleString('he-IL')} תווים. אפשר עד {max.toLocaleString('he-IL')}.</p>}
  </div>
}

function ToolPage({ page, entry, nav }: { page: Extract<Page, { kind: 'tool' }>; entry: ToolEntry; nav: Nav }) {
  const { state, putRun } = useBina()
  const [text, setText] = useState(page.text)
  const [starting, setStarting] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const needsWords = entry.mode === 'model' || (entry.mode === 'text' && !EMPTY_OK.has(entry.name))
  const tooLong = !!entry.max && text.trim().length > entry.max
  const blocked = (needsWords && !text.trim()) || tooLong
  const game = entry.mode === 'model' && !!state.model?.game_mode
  const closed: Problem | null = entry.off ? { message: 'הכלי כבוי. כיבית אותו בחדר הבקרה.', detail: '', fix: 'on' }
    : entry.setup ? { message: entry.setup.say, detail: '', fix: entry.setup.fix }
    : game ? { message: 'מצב משחק: המודל ירד מהכרטיס, אז אין מי שימלא את הכלי.', detail: '', fix: 'game' } : null

  function go(e?: FormEvent) {
    e?.preventDefault()
    if (starting || blocked || closed) return
    setProblem(null); setStarting(true)
    api.startRun(entry.name, { text: text.trim() }).then((r) => { putRun(r); nav.replace({ kind: 'run', id: r.id }) },
      (err: unknown) => { setProblem(refusalOf(err)); setStarting(false) })
  }

  // a shortcut opens already filled in and runs (a card still waits for his tap), but only right after the tap: if the
  // list of tools arrived late, it just waits here
  const started = useRef(false)
  useEffect(() => {
    if (!page.auto || started.current || Date.now() - page.at > 3000) return
    started.current = true
    go()
  })

  return <>
    <Head title={entry.title} nav={nav} />
    {closed && <Trouble problem={closed}><Fixes problem={closed} tool={entry.name} text={text} nav={nav} /></Trouble>}
    {!closed && page.note && <p className="tool-quiet">{page.note}</p>}
    {!closed && entry.mode === 'model' && <p className="tool-quiet">{entry.name === 'make_page' ? 'בינה כותבת את הדף. זה לוקח דקה או שתיים, ואפשר לסגור בינתיים.'
      : 'בינה ממלאת את הפרטים מהתיאור, ומראה לך מה ייקבע לפני שזה נשמר.'}</p>}
    {(!closed || game) && <form className="tool-form" onSubmit={go}>
      {entry.mode !== 'none' && <Words value={text} set={setText} entry={entry} rows={entry.mode === 'model' ? 3 : 1} disabled={starting} onEnter={go} />}
      {state.connection !== 'open' && <ConnectionNote />}
      {problem && <Trouble problem={problem}><Fixes problem={problem} tool={entry.name} text={text} onRetry={problem.fix === 'retry' || problem.fix === 'offline' ? () => go() : undefined} nav={nav} /></Trouble>}
      {!closed && (starting ? <p className="tool-working"><Rosette state="thinking" size={28} />רגע…</p>
        : <button type="submit" className="tool-go wide" disabled={blocked}>{entry.label}</button>)}
    </form>}
  </>
}

/** A tool with no entry yet: still loading, or the core doesn't have it. */
function NoTool({ nav, failed, loaded }: { nav: Nav; failed: boolean; loaded: boolean }) {
  return <>
    <Head title="כלי" nav={nav} />
    <ConnectionNote />
    {loaded ? <p className="tool-quiet">הכלי הזה לא קיים בגרסה של בינה שרצה במחשב.</p>
      : failed ? <div className="tool-acts"><p className="tool-quiet">רשימת הכלים לא נטענה.</p><button type="button" className="tool-go" onClick={reloadTools}>לנסות שוב</button></div>
      : <p className="tool-working"><Rosette state="loading" size={28} />טוענת את הכלים…</p>}
  </>
}

// ---------- the run ----------

function Working({ run }: { run: ToolRun }) {
  const now = useNow(true)
  const most = usually(run)
  return <div className="tool-working" role="status"><Rosette state="thinking" size={34} />
    <span><b>{runLine(run)}…</b><small>{elapsed(run.created_at, now)}{most && ` · ${most}`}</small></span></div>
}

/** What will run, exactly: the tool's own card, rendered by the core from the real arguments. */
function Card({ run, nav }: { run: ToolRun; nav: Nav }) {
  const { putRun } = useBina()
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const card = run.card
  if (!card) return null
  const approve = () => {
    if (busy || (card.needs_code && !code)) return
    setBusy(true); setProblem(null)
    api.confirmRun(run.id, code).then(putRun, (e: unknown) => {
      setProblem(refusalOf(e)); setCode('')
      api.run(run.id).then(putRun, () => {}) // the card may have changed: show the one to approve now
    }).finally(() => setBusy(false))
  }
  const cancel = () => {
    setBusy(true)
    api.cancelRun(run.id).then((r) => { putRun(r); nav.back() }, (e: unknown) => setProblem(refusalOf(e))).finally(() => setBusy(false))
  }
  return <div className="tool-card" role="group" aria-label="מה ירוץ">
    {card.lines.map((line, i) => <p key={i} dir="auto">{line}</p>)}
    {card.code && <pre dir="auto">{card.code}</pre>}
    {card.danger && <p className="tool-danger"><IconAlert width={16} height={16} aria-hidden />{card.danger}</p>}
    {card.needs_code && <input className="tool-pin" type="password" inputMode="numeric" autoComplete="off" autoFocus value={code}
      onChange={(e) => setCode(e.target.value)} placeholder="הקוד האישי שלך" aria-label="הקוד האישי"
      onKeyDown={(e) => { if (e.key === 'Enter') approve() }} />}
    {problem && <p className="tool-danger" role="alert"><IconAlert width={16} height={16} aria-hidden />{problem.message}</p>}
    <div className="tool-acts">
      <button type="button" className="tool-go" disabled={busy || (card.needs_code && !code)} onClick={approve}>אישור</button>
      <button type="button" className="tool-ghost" disabled={busy} onClick={cancel}>ביטול</button>
    </div>
  </div>
}

/** Where an output can go next, with no model deciding (Alfred's universal actions, 30.11): its words become the next
 *  tool's input, to read and to send. Outside content (a page, news, mail) goes on only to Claude: never saved as his
 *  own note or memory. */
const SEND_TO: { name: string; label: string }[] = [
  { name: CLAUDE, label: 'ל-Claude' }, { name: 'add_note', label: 'להערה' }, { name: 'remember', label: 'לזיכרון' },
]
/** Results that show his own words: no need to repeat them above. */
const OWN_WORDS = new Set(['note', 'memory'])
/** Results that are his own words back, or a file: nothing to copy or pass on. */
const NO_SEND = new Set(['note', 'memory', 'reminder'])

function SendOn({ run }: { run: ToolRun }) {
  const tools = useTools().list
  const [copied, setCopied] = useState(false)
  if (run.data && NO_SEND.has(run.data.kind)) return null
  if (!run.data && !run.out) return null
  if (run.file && !run.data) return null
  if (run.data && 'items' in run.data && run.data.items.length === 0) return null
  const text = plainText(run)
  if (!text) return null
  const on = SEND_TO.filter((s) => s.name !== run.tool && (!run.untrusted || s.name === CLAUDE))
    .map((s) => ({ ...s, entry: tools?.find((t) => t.name === s.name) })).filter((s) => s.entry && !s.entry.off)
  return <div className="tool-send" aria-label="להעביר את התוצאה">
    <button type="button" className="tool-chip" onClick={() => { void copyText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }) }}>
      {copied ? <IconCheck width={15} height={15} aria-hidden /> : <IconCopy width={15} height={15} aria-hidden />}{copied ? 'הועתק' : 'העתקה'}</button>
    {on.map((s) => <button type="button" key={s.name} className="tool-chip" onClick={() => {
      const max = s.entry?.max ?? 0
      const cut = max > 0 && text.length > max
      emit('bina:tool', { name: s.name, text: cut ? text.slice(0, max) : text, push: true,
        note: cut ? `הטקסט קוצר ל-${max.toLocaleString('he-IL')} תווים, שזה המקסימום כאן.` : '' })
    }}>{s.label}</button>)}
  </div>
}

/** His input, when starting another: kept to change a word in (a search), empty when it would save the same thing twice. */
const keepsWords = (tool: string) => REPEATABLE.has(tool) || tool === 'make_page'

function RunPage({ id, nav }: { id: string; nav: Nav }) {
  const { run, gone } = useRun(id)
  const { state, putRun, seeRun } = useBina()
  const entry = useTools().list?.find((t) => t.name === run?.tool)
  const [again, setAgain] = useState<'' | 'busy'>('')
  const [problem, setProblem] = useState<Problem | null>(null)
  const [saved, setSaved] = useState(false)
  useEffect(() => viewRun(id), [id])

  // read: the result is in front of him (not while the phone is locked)
  const unread = !!run && isOver(run) && !run.seen && !run.brief
  useEffect(() => {
    if (!unread) return
    const read = () => { if (document.visibilityState === 'visible') seeRun(id) }
    read()
    document.addEventListener('visibilitychange', read)
    return () => document.removeEventListener('visibilitychange', read)
  }, [unread, id, seeRun])

  if (!run || (run.brief && isOver(run))) {
    return <><Head title={run?.title ?? 'תוצאה'} nav={nav} />
      {gone ? <><p className="tool-quiet" role="alert">{gone}</p><ConnectionNote /></> : <p className="tool-working"><Rosette state="loading" size={28} />טוענת…</p>}</>
  }

  const byHand = !run.text || !!run.parent || !entry // no words to start from: the same arguments again
  const restart = () => {
    setAgain('busy'); setProblem(null)
    api.startRun(run.tool, byHand ? { ...(run.args ? { args: run.args } : { text: '' }), parent: run.parent } : { text: run.text })
      .then((r) => { putRun(r); nav.replace({ kind: 'run', id: r.id }) }, (e: unknown) => setProblem(refusalOf(e))).finally(() => setAgain(''))
  }
  const toInput = (text: string) => nav.replace({ kind: 'tool', name: run.tool, text, auto: false, note: '' })
  const cancel = () => { api.cancelRun(run.id).then(putRun, (e: unknown) => setProblem(refusalOf(e))) }
  const camera = run.tool === 'camera_photo'
  const failed: Problem = { message: run.error, detail: run.detail, fix: run.fix }
  const typed = entry && entry.mode !== 'none' && !run.parent

  return <>
    <Head title={run.title} nav={nav} />
    {run.text && run.text !== run.card?.code && !(run.state === 'done' && OWN_WORDS.has(run.data?.kind ?? '')) && <p className="run-q" dir="auto">{run.text}</p>}

    {isActive(run) && <>
      <Working run={run} />
      <p className="tool-quiet">{state.connection === 'open' ? 'אפשר לסגור. זה ממשיך במחשב, והתוצאה תחכה לך ב״מחכה לך״.'
        : 'החיבור נותק, אבל הכלי ממשיך לרוץ במחשב. התוצאה תופיע כשהחיבור יחזור.'}</p>
      {run.state === 'preparing' && entry?.mode === 'model' && <div className="tool-acts"><button type="button" className="tool-ghost" onClick={cancel}>לבטל</button></div>}
    </>}

    {run.state === 'confirm' && <Card key={JSON.stringify(run.card)} run={run} nav={nav} />}

    {run.state === 'cancelled' && <><p className="out-none">{run.note ? `${run.note}.` : 'בוטל. שום דבר לא רץ.'}</p>
      <div className="tool-acts">{typed && <button type="button" className="tool-go" onClick={() => toInput(run.text)}>לערוך ולנסות שוב</button>}</div></>}

    {run.state === 'failed' && <Trouble problem={failed}>
      <Fixes problem={failed} tool={run.tool} text={run.text} onRetry={run.fix || !typed ? restart : undefined} nav={nav} />
      {typed && <button type="button" className={run.fix ? 'tool-link' : 'tool-go'} onClick={() => toInput(run.text)}>לערוך את הבקשה</button>}
    </Trouble>}

    {run.state === 'done' && <>
      <Outcome run={run} />
      <SendOn run={run} />
      <div className="tool-acts">
        {!run.parent && (typed
          ? <button type="button" className="tool-go" onClick={() => toInput(keepsWords(run.tool) ? run.text : '')}>עוד פעם</button>
          : <button type="button" className="tool-go" disabled={again === 'busy'} onClick={restart}>עוד פעם</button>)}
        {run.parent && nav.deep && <button type="button" className="tool-go" onClick={nav.back}>חזרה</button>}
        {!camera && !run.parent && entry && <button type="button" className="tool-ghost" disabled={saved} onClick={() => {
          const words = run.text.trim()
          addShortcut({ name: run.tool, text: words, title: words ? `${run.title}: ${words.slice(0, 28)}` : run.title })
          setSaved(true)
        }}>{saved ? 'נשמר כקיצור' : 'שמירה כקיצור'}</button>}
        <button type="button" className="tool-ghost" onClick={nav.close}>סגירה</button>
      </div>
    </>}
    {problem && <Trouble problem={problem}><Fixes problem={problem} tool={run.tool} text={run.text} nav={nav} /></Trouble>}
  </>
}

// ---------- Claude: a thread, kept on the computer ----------

function useThread() {
  const { state } = useBina()
  const [loaded, setLoaded] = useState<ToolRun[] | null>(null)
  const [cut, setCut] = useState(threadCut)
  const [old, setOld] = useState(oldThread)
  const [failed, setFailed] = useState(false)
  const online = state.connection === 'open'
  useEffect(() => {
    if (!online) return
    let live = true
    api.runs(CLAUDE, 40).then((rows) => { if (live) { setLoaded(rows); setFailed(false) } }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [online, state.runsTick])
  const byId = new Map((loaded ?? []).map((r) => [r.id, r]))
  for (const r of Object.values(state.runs)) if (r.tool === CLAUDE && (!r.brief || !byId.has(r.id))) byId.set(r.id, r)
  const all = [...byId.values()].filter((r) => r.state !== 'cancelled').sort((a, b) => a.created_at - b.created_at)
  let from = Math.max(all.findIndex((r) => r.id === cut) + 1, 0)
  all.forEach((r, i) => { if (r.fresh && i > from) from = i })
  const turns = all.slice(from)
  const before = from === 0 && !turns[0]?.fresh && !cut ? old : [] // what this device kept before 2.12
  const restart = () => { const last = all.at(-1)?.id ?? ''; cutThread(last); setCut(last); setOld([]) }
  // only a thread known to be empty starts a new conversation there too
  return { turns, before, loading: loaded === null && online && !failed, fresh: loaded !== null && !turns.length && !before.length, restart }
}

function ClaudePage({ text: first, note, nav }: { text: string; note: string; nav: Nav }) {
  const entry = useTools().list?.find((t) => t.name === CLAUDE)
  const { state, putRun, seeRun } = useBina()
  const { turns, before, loading, fresh, restart } = useThread()
  const [text, setText] = useState(first)
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<Problem | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const last = turns.at(-1)
  const busy = turns.some(isActive)
  const closed: Problem | null = entry?.off ? { message: 'הכלי כבוי. כיבית אותו בחדר הבקרה.', detail: '', fix: 'on' }
    : entry?.setup ? { message: entry.setup.say, detail: '', fix: entry.setup.fix } : null
  const ready = !!entry && !loading
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [turns.length, last?.state, ready])

  // every answer shown here has been read
  const unread = turns.filter((r) => isOver(r) && !r.seen && !r.brief).map((r) => r.id).join(' ')
  const shown = turns.map((r) => r.id).join(' ')
  useEffect(() => {
    const off = shown.split(' ').filter(Boolean).map(viewRun)
    return () => off.forEach((f) => f())
  }, [shown])
  useEffect(() => {
    if (!unread) return
    const read = () => { if (document.visibilityState === 'visible') unread.split(' ').forEach(seeRun) }
    read()
    document.addEventListener('visibilitychange', read)
    return () => document.removeEventListener('visibilitychange', read)
  }, [unread, seeRun])

  const ask = (question: string, after?: () => void) => {
    setSending(true); setProblem(null)
    api.startRun(CLAUDE, { text: question, fresh }).then((r) => { putRun(r); after?.() },
      (e: unknown) => setProblem(refusalOf(e))).finally(() => setSending(false))
  }
  const send = (e?: FormEvent) => {
    e?.preventDefault()
    if (sending || busy || loading || !text.trim() || (entry?.max && text.trim().length > entry.max)) return
    ask(text.trim(), () => setText(''))
  }

  return <>
    <Head title={entry?.title ?? 'Claude'} nav={nav} />
    {closed && <Trouble problem={closed}><Fixes problem={closed} tool={CLAUDE} text={text} nav={nav} /></Trouble>}
    {loading && !turns.length ? <p className="tool-working"><Rosette state="loading" size={28} />טוענת את השיחה…</p>
      : !turns.length && !before.length && <p className="tool-quiet">ישר אליך מ-Claude, בלי בינה באמצע. כל שאלה יורדת מהמכסה השבועית שלך. אפשר לסגור אחרי השליחה: התשובה תחכה.</p>}
    {(turns.length > 0 || before.length > 0) && <div className="claude-thread">
      {before.map((t) => <div key={t.at} className="claude-turn"><p className="claude-q" dir="auto">{t.q}</p><div className="claude-a"><BinaText text={t.a} /></div></div>)}
      {turns.map((r, i) => <div key={r.id} className="claude-turn">
        <p className="claude-q" dir="auto">{r.text}</p>
        {isActive(r) ? <Working run={r} />
          : r.state === 'failed' ? <Trouble problem={{ message: r.error, detail: r.detail, fix: r.fix }}>
            {i === turns.length - 1 && <div className="tool-acts"><button type="button" className="tool-ghost" disabled={sending} onClick={() => ask(r.text)}>לשאול שוב</button></div>}
          </Trouble>
          : r.brief ? <p className="tool-quiet">טוענת…</p>
          : <><div className="claude-a"><BinaText text={r.out ?? ''} /></div><SendOn run={r} /></>}
      </div>)}
    </div>}
    {(turns.length > 0 || before.length > 0) && <button type="button" className="tool-link" disabled={busy || sending} onClick={restart}>שיחה חדשה עם Claude</button>}
    {note && <p className="tool-quiet">{note}</p>}
    {state.connection !== 'open' && <ConnectionNote />}
    {problem && <Trouble problem={problem}><Fixes problem={problem} tool={CLAUDE} text={text} onRetry={problem.fix === 'retry' || problem.fix === 'offline' ? () => send() : undefined} nav={nav} /></Trouble>}
    {!closed && entry && <form className="tool-form" onSubmit={send}>
      <Words value={text} set={setText} entry={entry} rows={3} disabled={sending} onEnter={send} focus={!turns.length} />
      <button type="submit" className="tool-go wide" disabled={sending || busy || loading || !text.trim()}>{busy ? 'מחכה לתשובה…' : entry.label}</button>
    </form>}
    <div ref={end} />
  </>
}

// ---------- the history ----------

const STATE_WORD: Partial<Record<ToolRun['state'], string>> = { failed: 'לא הצליח', confirm: 'מחכה לאישור', cancelled: 'בוטל' }

export function RunRow({ run, onOpen, children }: { run: ToolRun; onOpen: () => void; children?: ReactNode }) {
  const now = useNow(isActive(run))
  const line = isActive(run) ? `${runLine(run)} · ${elapsed(run.created_at, now)}`
    : [run.text && run.title, STATE_WORD[run.state] ?? (run.text ? '' : run.display), ago(run.finished_at ?? run.created_at)].filter(Boolean).join(' · ')
  return <div className={`row recent${run.seen || !isOver(run) ? '' : ' unread'}`}>
    <span className="row-kind"><ToolIcon name={run.tool} /></span>
    <button type="button" className="row-main" onClick={onOpen}><b dir="auto">{runTitle(run).slice(0, 90)}</b><small className={run.state === 'failed' ? 'bad' : undefined}>{line}</small></button>
    {children}
  </div>
}

function HistoryPage({ nav }: { nav: Nav }) {
  const { list, failed, reload } = useHistory(100)
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState('')
  const drop = (id: string) => { api.deleteRun(id).then(reload, (e: unknown) => setError(refusalOf(e).message)) }
  return <>
    <Head title="כל מה שרץ" nav={nav} />
    {failed && <><p className="tool-quiet">הרשימה לא נטענה.</p><ConnectionNote /></>}
    {!failed && list === null && <p className="tool-working"><Rosette state="loading" size={28} />טוענת…</p>}
    {list?.length === 0 && <p className="out-none">עוד לא רץ כלום. מה שתריץ יישמר כאן חודש.</p>}
    {!!list?.length && <div className="rows">{list.map((r) => <RunRow key={r.id} run={r} onOpen={() => nav.push({ kind: 'run', id: r.id })}>
      {isOver(r) && <button type="button" className="icon-btn quiet" aria-label={`מחיקת ${runTitle(r)}`} onClick={() => drop(r.id)}><IconTrash width={17} height={17} /></button>}
    </RunRow>)}</div>}
    {error && <p className="tool-error" role="alert">{error}</p>}
    {!!list?.length && <div className="tool-acts">{asking ? <>
      <button type="button" className="tool-go" onClick={() => { setAsking(false); api.clearRuns().then(reload, (e: unknown) => setError(refusalOf(e).message)) }}>כן, למחוק הכל</button>
      <button type="button" className="tool-ghost" onClick={() => setAsking(false)}>להשאיר</button>
    </> : <button type="button" className="tool-ghost" onClick={() => setAsking(true)}>למחוק את ההיסטוריה</button>}</div>}
  </>
}

// ---------- the sheet ----------

function PageBody({ page, nav }: { page: Page; nav: Nav }) {
  const { list, failed } = useTools()
  const { state } = useBina()
  if (page.kind === 'history') return <HistoryPage nav={nav} />
  if (page.kind === 'run') {
    if (state.runs[page.id]?.tool === CLAUDE) return <ClaudePage text="" note="" nav={nav} />
    return <RunPage id={page.id} nav={nav} />
  }
  const entry = list?.find((t) => t.name === page.name)
  if (!entry) return <NoTool nav={nav} failed={failed} loaded={list !== null} />
  return page.name === CLAUDE ? <ClaudePage text={page.text} note={page.note} nav={nav} /> : <ToolPage page={page} entry={entry} nav={nav} />
}

export function ToolSheets({ onOpen }: { onOpen: () => void }) {
  const [pages, setPages] = useState<Page[]>([])
  const { state } = useBina()
  const tools = useTools().list
  const keys = useRef(0)
  const section = useRef<HTMLElement>(null)
  const made = useCallback((p: NewPage): Page => ({ ...p, key: ++keys.current, at: Date.now() }), [])
  const open = useCallback((p: NewPage, push: boolean) => {
    onOpen()
    setPages((list) => (push && list.length ? [...list, made(p)] : [made(p)]))
  }, [made, onOpen])
  useEffect(() => listen('bina:tool', (d) => {
    const o = typeof d === 'string' ? { name: d } : d
    open(toolPage(o), !!o.push)
  }), [open])
  useEffect(() => listen('bina:run', (d) => {
    const o = typeof d === 'string' ? { id: d } : d
    open({ kind: 'run', id: o.id }, !!o.push)
  }), [open])
  useEffect(() => listen('bina:runs', () => open({ kind: 'history' }, false)), [open])

  /** A card he walked away from: what the model filled in waits for him ("מחכה לך"); what he typed himself is dropped,
   *  like every dialog he closes. */
  const left = (gone: Page[]) => {
    for (const p of gone) {
      const r = p.kind === 'run' ? state.runs[p.id] : undefined
      if (r?.state === 'confirm' && tools?.find((t) => t.name === r.tool)?.mode !== 'model') api.cancelRun(r.id).catch(() => {})
    }
  }
  const pop = () => { left(pages.slice(-1)); setPages(pages.slice(0, -1)) }
  const close = () => { left(pages); setPages([]) }
  // what's on the schedule or in Settings is on another screen: the sheet gives way
  useEffect(() => listen('bina:tasks', () => setPages([])), [])

  const top = pages.at(-1)
  const shown = !!top
  useBack(shown, pop)
  useEffect(() => {
    if (!shown) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); back() } }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [shown])
  useLayoutEffect(() => {
    const s = section.current
    if (!s || !top) return
    s.scrollTop = 0
    if (!s.contains(document.activeElement)) s.focus({ preventScroll: true })
  }, [top])

  const nav: Nav = {
    replace: (p) => setPages((list) => [...list.slice(0, -1), made(p)]),
    push: (p) => setPages((list) => [...list, made(p)]),
    back: pop, close, deep: pages.length > 1,
  }
  return <AnimatePresence>
    {top && <motion.div key="scrim" className="sheet-scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={close} />}
    {top && <motion.section key="sheet" ref={section} className="sheet tool-sheet" role="dialog" aria-modal aria-label="כלי" tabIndex={-1}
      initial={{ y: '100%' }} animate={{ y: 0 }} exit={{ y: '100%' }} transition={{ type: 'spring', bounce: 0, duration: 0.4 }}>
      <motion.div key={top.key} className="tool-page" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.18 }}>
        <PageBody page={top} nav={nav} />
      </motion.div>
    </motion.section>}
  </AnimatePresence>
}
