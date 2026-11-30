// One tool, run straight from the app (30.11): say what you need, see exactly what will run when it matters, get the
// output. No conversation. Claude keeps a short thread of its own here: the owner's words go to Claude as-is.

import { motion } from 'motion/react'
import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { api, type ToolEntry, type ToolOut, type ToolPrep } from './api'
import { useBack } from './back'
import { emit } from './bus'
import { BinaText, PageCard, Thumb } from './Chat'
import { IconAlert, IconDownload, IconX } from './icons'
import { Rosette } from './Rosette'
import { addShortcut, type ClaudeTurn, EMPTY_OK, loadThread, pushRecent, RECEIPT_ONLY, saveThread } from './tools'
import './tools.css'

type Phase = 'input' | 'preparing' | 'confirm' | 'running' | 'done' | 'error'
const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

function Output({ name, out }: { name: string; out: ToolOut }) {
  const f = out.file
  const mime = f?.mime ?? ''
  return (
    <div className="tool-out">
      {out.display && <p className="tool-out-line">{out.display}</p>}
      {f && (mime.startsWith('image/') ? <Thumb f={f} /> : mime === 'text/html' ? <PageCard f={f} /> :
        <button type="button" className="tool-file" onClick={() => void api.download(f.id)}><IconDownload width={18} height={18} aria-hidden />{f.name}</button>)}
      {!RECEIPT_ONLY.has(name) && out.text && (name === 'run_command'
        ? <pre className="tool-out-text mono" dir="ltr">{out.text}</pre>
        : <pre className="tool-out-text" dir="auto">{out.text}</pre>)}
    </div>
  )
}

/** Where an output can go next, with no model deciding (Alfred's universal actions, 30.11): its text becomes the
 *  next tool's input. */
const SEND_TO: { name: string; label: string }[] = [
  { name: 'ask_claude', label: 'ל-Claude' }, { name: 'add_note', label: 'להערה' }, { name: 'remember', label: 'לזיכרון' },
]

export function ToolSheet({ entry, onClose, initialText = '', auto = false }: {
  entry: ToolEntry; onClose: () => void; initialText?: string; auto?: boolean
}) {
  const claude = entry.name === 'ask_claude'
  const [text, setText] = useState(initialText)
  const [saved, setSaved] = useState(false)
  const [phase, setPhase] = useState<Phase>('input')
  const [prep, setPrep] = useState<ToolPrep | null>(null)
  const [code, setCode] = useState('')
  const [out, setOut] = useState<ToolOut | null>(null)
  const [error, setError] = useState('')
  const [thread, setThread] = useState<ClaudeTurn[]>(() => (claude ? loadThread() : []))
  const [fresh, setFresh] = useState(false)
  const id = useId()
  const end = useRef<HTMLDivElement>(null)
  useBack(true, onClose)
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [thread.length, phase])

  const needsWords = entry.mode === 'model' || (entry.mode === 'text' && !EMPTY_OK.has(entry.name))
  const busy = phase === 'preparing' || phase === 'running'

  async function run(args: Record<string, unknown>) {
    setPhase('running')
    try {
      // an empty thread on screen means a new conversation with Claude, even if the sheet was closed in between
      const o = await api.toolRun(entry.name, args, code, claude && (fresh || thread.length === 0))
      if (!entry.name.startsWith('camera')) pushRecent({ name: entry.name, text: text.trim(), title: entry.title })
      if (claude) {
        const next = [...loadThread(), { q: text.trim(), a: o.text, at: Date.now() }]
        setThread(next); saveThread(next); setText(''); setFresh(false); setPhase('input')
      } else {
        setOut(o); setPhase('done')
      }
    } catch (e) { setError(message(e)); setPhase('error') }
  }

  async function go(e?: FormEvent) {
    e?.preventDefault()
    if (busy || (needsWords && !text.trim())) return
    setError(''); setOut(null); setPhase('preparing')
    try {
      const p = await api.toolPrepare(entry.name, text)
      setPrep(p)
      if (p.confirm) setPhase('confirm')
      else await run(p.args)
    } catch (err) { setError(message(err)); setPhase('error') }
  }

  // a shortcut or "שוב" opens the sheet already filled in and runs it (cards still wait for the owner's tap)
  const started = useRef(false)
  useEffect(() => {
    if (!auto || started.current) return
    started.current = true
    void go()
  })

  const working = phase === 'preparing'
    ? (entry.mode === 'model' ? 'בינה ממלאת את הכלי…' : 'רגע…')
    : claude ? 'Claude חושב…' : 'רץ…'

  return <>
    <motion.div className="sheet-scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={busy ? undefined : onClose} />
    <motion.section className="sheet tool-sheet" role="dialog" aria-modal aria-labelledby={id}
      initial={{ y: '100%' }} animate={{ y: 0 }} exit={{ y: '100%' }} transition={{ type: 'spring', bounce: 0, duration: 0.4 }}>
      <div className="sheet-head"><h2 id={id}>{entry.title}</h2>
        <button type="button" className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button></div>
      {entry.mode === 'model' && <p className="tool-quiet">בינה ממלאת את הפרטים מהתיאור, ומראה לך מה ייקבע לפני שזה נשמר.</p>}

      {claude && <div className="claude-thread">
        {thread.length === 0 && <p className="tool-quiet">ישר אליך מ-Claude, בלי בינה באמצע. כל שאלה יורדת מהמכסה השבועית שלך.</p>}
        {thread.map((t) => <div key={t.at} className="claude-turn">
          <p className="claude-q" dir="auto">{t.q}</p>
          <div className="claude-a"><BinaText text={t.a} /></div>
        </div>)}
        {thread.length > 0 && <button type="button" className="tool-link" disabled={busy}
          onClick={() => { setThread([]); saveThread([]); setFresh(true) }}>שיחה חדשה עם Claude</button>}
      </div>}

      {phase === 'confirm' && prep?.card ? (
        <div className="tool-card" role="group" aria-label="מה ירוץ">
          {prep.card.lines.map((line, i) => <p key={i} dir="auto">{line}</p>)}
          {prep.card.code && <pre dir="auto">{prep.card.code}</pre>}
          {prep.card.danger && <p className="tool-danger"><IconAlert width={16} height={16} aria-hidden />{prep.card.danger}</p>}
          {prep.card.needs_code && <input className="tool-pin" type="password" inputMode="numeric" autoComplete="off" autoFocus
            value={code} onChange={(e) => setCode(e.target.value)} placeholder="הקוד האישי שלך" aria-label="הקוד האישי" />}
          <div className="tool-acts">
            <button type="button" className="tool-go" disabled={prep.card.needs_code && !code} onClick={() => void run(prep.args)}>אישור</button>
            <button type="button" className="tool-ghost" onClick={() => setPhase('input')}>ביטול</button>
          </div>
        </div>
      ) : phase === 'done' && out ? (
        <>
          <Output name={entry.name} out={out} />
          {!RECEIPT_ONLY.has(entry.name) && out.text.trim() && <div className="tool-send" aria-label="להעביר את הפלט">
            <span>להעביר</span>
            {/* outside content (a page, news, mail) goes on only to Claude: never saved as his own note or memory */}
            {SEND_TO.filter((s) => s.name !== entry.name && (!out.untrusted || s.name === 'ask_claude')).map((s) => (
              <button type="button" key={s.name} className="tool-chip"
                onClick={() => emit('bina:tool', { name: s.name, text: out.text.slice(0, 3800) })}>{s.label}</button>
            ))}
          </div>}
          <div className="tool-acts">
            <button type="button" className="tool-go" onClick={() => setPhase('input')}>עוד פעם</button>
            {!entry.name.startsWith('camera') && <button type="button" className="tool-ghost" disabled={saved} onClick={() => {
              addShortcut({ name: entry.name, text: text.trim(), title: text.trim() ? `${entry.title}: ${text.trim().slice(0, 28)}` : entry.title })
              setSaved(true)
            }}>{saved ? 'נשמר כקיצור' : 'שמירה כקיצור'}</button>}
            <button type="button" className="tool-ghost" onClick={onClose}>סגירה</button>
          </div>
        </>
      ) : (
        <form className="tool-form" onSubmit={(e) => void go(e)}>
          {entry.mode !== 'none' && <textarea className="tool-input" dir="auto" rows={entry.mode === 'model' || claude ? 3 : 1}
            value={text} onChange={(e) => setText(e.target.value)} placeholder={entry.hint} aria-label={entry.title} disabled={busy}
            autoFocus onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey || (!claude && entry.mode === 'text'))) { e.preventDefault(); void go() } }} />}
          {busy ? <p className="tool-working"><Rosette state="thinking" size={28} />{working}</p>
            : <button type="submit" className="tool-go wide" disabled={needsWords && !text.trim()}>{entry.label}</button>}
          {phase === 'error' && <p className="tool-error" role="alert">{error}</p>}
        </form>
      )}
      <div ref={end} />
    </motion.section>
  </>
}
