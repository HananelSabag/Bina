// What a tool brought back, in a view made for that kind of thing (2.12): a forecast is a forecast, a file can be
// opened and downloaded from its row, a saved reminder leads to its place in the schedule. Anything without a view of
// its own shows its text.

import { type ReactNode, useEffect, useState } from 'react'
import { api } from './api'
import { emit } from './bus'
import { BinaText, DownloadCard, PageCard } from './Chat'
import { IconAlert, IconCheck, IconDownload, IconFile, IconFolder, IconGlobe, IconImage } from './icons'
import type { FileHit, MemoryItem, NoteItem, Reminder, SearchHit, ToolData, ToolRun } from './protocol'
import { agenda, ago, atDate, dayWord, sizeWords } from './runText'
import { refusalOf, runToEnd } from './runs'
import './outcome.css'

type Of<K extends ToolData['kind']> = Extract<ToolData, { kind: K }>

/** A long text: the beginning, and the rest on a tap (no scrolling box inside a scrolling sheet). */
function LongText({ text, mono, total }: { text: string; mono?: boolean; total?: number }) {
  const [open, setOpen] = useState(false)
  const long = text.length > 900 || text.split('\n').length > 16
  return <>
    <pre className={`out-text${mono ? ' mono' : ''}${long && !open ? ' cut' : ''}`} dir={mono ? 'ltr' : 'auto'}>{text}</pre>
    {long && <button type="button" className="tool-link" onClick={() => setOpen(!open)}>{open ? 'לקצר' : 'להציג הכל'}</button>}
    {open && total !== undefined && total > text.length && <p className="tool-quiet">מוצגים {text.length.toLocaleString('he-IL')} התווים הראשונים מתוך {total.toLocaleString('he-IL')}.</p>}
  </>
}

function Failed({ children }: { children: ReactNode }) {
  return children ? <p className="tool-error" role="alert">{children}</p> : null
}

const isWeb = (url: string) => /^https?:\/\//i.test(url)
const hostOf = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, '') } catch { return '' } }

// ---------- his own words: notes and memories ----------

interface Item { id: number; title: string; text: string; at: number }
type Kind = 'note' | 'memory'

/** What's in the bank now: a result opened later must not offer what was deleted meanwhile, or old words. */
function useCurrent(kind: Kind): Map<number, Item> | null {
  const [now, setNow] = useState<Map<number, Item> | null>(null)
  useEffect(() => {
    let live = true
    const load = kind === 'note'
      ? api.notes().then((rows) => rows.map((n) => ({ id: n.id, title: n.title, text: n.text, at: n.updated_at })))
      : api.memories().then((rows) => rows.map((m) => ({ id: m.id, title: '', text: m.text, at: m.updated_at })))
    load.then((rows) => { if (live) setNow(new Map(rows.map((r) => [r.id, r]))) }, () => {})
    return () => { live = false }
  }, [kind])
  return now
}

function OwnWords({ kind, item: first, current, alone }: { kind: Kind; item: Item; current: Map<number, Item> | null; alone?: boolean }) {
  const [changed, setChanged] = useState<Item | null>(null)
  const [deleted, setDeleted] = useState(false)
  const [mode, setMode] = useState<'view' | 'edit' | 'delete'>('view')
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const item = changed ?? current?.get(first.id) ?? first
  const what = kind === 'note' ? 'ההערה' : 'הזיכרון'
  if (deleted || (current && !changed && !current.has(first.id))) return <div className="out-item gone"><p dir="auto">{item.text}</p><small>{kind === 'note' ? 'נמחקה' : 'נמחק'}</small></div>

  const act = (work: Promise<Item | null>) => {
    setBusy(true); setError('')
    work.then((next) => { if (next) setChanged(next); else setDeleted(true); setMode('view') }, (e: unknown) => setError(refusalOf(e).message)).finally(() => setBusy(false))
  }
  const save = () => act(kind === 'note'
    ? api.editNote(item.id, draft.trim(), item.title).then((n) => ({ id: n.id, title: n.title, text: n.text, at: n.updated_at }))
    : api.editMemory(item.id, draft.trim()).then((m) => ({ id: m.id, title: '', text: m.text, at: m.updated_at })))
  const remove = () => act((kind === 'note' ? api.deleteNote(item.id) : api.deleteMemory(item.id)).then(() => null))

  return <div className={`out-item${alone ? ' alone' : ''}`}>
    {item.title && <b dir="auto">{item.title}</b>}
    {mode === 'edit'
      ? <textarea className="tool-input" dir="auto" rows={3} value={draft} disabled={busy} autoFocus onChange={(e) => setDraft(e.target.value)} aria-label={`עריכת ${what}`} />
      : <p dir="auto">{item.text}</p>}
    <Failed>{error}</Failed>
    <div className="out-acts">
      {mode === 'edit' ? <>
        <button type="button" className="tool-chip" disabled={busy || !draft.trim()} onClick={save}>שמירה</button>
        <button type="button" className="tool-chip quiet" disabled={busy} onClick={() => setMode('view')}>ביטול</button>
      </> : mode === 'delete' ? <>
        <span>למחוק את {what}?</span>
        <button type="button" className="tool-chip" disabled={busy} onClick={remove}>כן, למחוק</button>
        <button type="button" className="tool-chip quiet" disabled={busy} onClick={() => setMode('view')}>להשאיר</button>
      </> : <>
        <button type="button" className="tool-chip" onClick={() => { setDraft(item.text); setMode('edit') }}>עריכה</button>
        <button type="button" className="tool-chip quiet" onClick={() => setMode('delete')}>מחיקה</button>
        {!alone && <small>{ago(item.at)}</small>}
      </>}
    </div>
  </div>
}

const asItem = (x: NoteItem | MemoryItem): Item => ({ id: x.id, title: 'title' in x ? x.title : '', text: x.text, at: x.at })

function OwnList({ kind, items, alone }: { kind: Kind; items: (NoteItem | MemoryItem)[]; alone?: boolean }) {
  const current = useCurrent(kind)
  if (!items.length) return <p className="out-none">{kind === 'note' ? 'אין הערות שמתאימות.' : 'אין בזיכרון משהו שמתאים.'}</p>
  return <div className="out-list">{items.map((x) => <OwnWords key={x.id} kind={kind} item={asItem(x)} current={current} alone={alone} />)}</div>
}

// ---------- what was set for later ----------

const SET_WORD = { reminder: 'התזכורת נקבעה', message: 'ההודעה נקבעה', task: 'המשימה נקבעה' }

function Scheduled({ d }: { d: Of<'reminder'> }) {
  const [row, setRow] = useState<Reminder | 'gone' | null>(null)
  const [mode, setMode] = useState<'view' | 'ask' | 'busy' | 'off'>('view')
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api.reminders().then((rows) => { if (live) setRow(rows.find((r) => r.id === d.id) ?? 'gone') }, () => {})
    return () => { live = false }
  }, [d.id])
  const off = mode === 'off'
  const gone = row === 'gone'
  const pending = row !== null && row !== 'gone' && row.state === 'pending'
  const cancel = () => {
    setMode('busy'); setError('')
    api.cancelReminder(d.id).then(() => setMode('off'), (e: unknown) => { setError(refusalOf(e).message); setMode('ask') })
  }
  return <div className="out-set">
    <p className="out-done"><IconCheck width={20} height={20} aria-hidden />{off ? 'בוטל' : SET_WORD[d.what]}</p>
    <b dir="auto">{d.title}</b>
    <dl className="facts">
      <dt>מתי</dt><dd>{d.when}</dd>
      {d.repeat && <><dt>חוזר</dt><dd>{d.repeat}</dd></>}
      {d.to && <><dt>אל</dt><dd><bdi>{d.to}</bdi></dd></>}
    </dl>
    {d.what === 'message' && !off && <p className="tool-quiet">במועד בינה תכין את ההודעה, ותופיע התראה לשליחה ב-WhatsApp. היא לא נשלחת לבד.</p>}
    {gone && !off && <p className="tool-quiet">זה כבר לא בלו״ז: המועד עבר או שבוטל.</p>}
    <Failed>{error}</Failed>
    {!off && !gone && <div className="out-acts">
      {mode === 'ask' || mode === 'busy' ? <>
        <span>{d.repeat ? 'לבטל את כל החזרות?' : 'לבטל?'}</span>
        <button type="button" className="tool-chip" disabled={mode === 'busy'} onClick={cancel}>כן, לבטל</button>
        <button type="button" className="tool-chip quiet" disabled={mode === 'busy'} onClick={() => setMode('view')}>להשאיר</button>
      </> : <>
        <button type="button" className="tool-chip" onClick={() => emit('bina:tasks', { kind: 'reminder', id: d.id })}>לפתוח בלו״ז</button>
        {pending && <button type="button" className="tool-chip quiet" onClick={() => setMode('ask')}>לבטל</button>}
      </>}
    </div>}
  </div>
}

// ---------- files on the computer ----------

const UNREADABLE = /\.(mp4|mov|mkv|avi|webm|m4v|3gp|wmv|mp3|m4a|wav|ogg|opus|flac|aac|amr|zip|rar|7z|tar|gz|exe|msi|apk|dll|iso|psd|doc|xls|xlsx|ppt|pptx)$/i

function File({ f, run }: { f: FileHit; run: ToolRun }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const open = (tool: string, args: Record<string, unknown>) => {
    setBusy(tool); setError('')
    api.startRun(tool, { args, parent: run.id }).then((r) => emit('bina:run', { id: r.id, push: true }), (e: unknown) => setError(refusalOf(e).message))
      .finally(() => setBusy(''))
  }
  const get = () => {
    setBusy('share_file'); setError('')
    runToEnd('share_file', { path: f.path }, run.id).then((r) => r.file && api.download(r.file.id)).catch((e: unknown) => setError(refusalOf(e).message))
      .finally(() => setBusy(''))
  }
  const Icon = f.is_dir ? IconFolder : f.image ? IconImage : IconFile
  return <div className="out-item file">
    <div className="file-head"><Icon width={20} height={20} aria-hidden />
      <span><b dir="auto">{f.name}</b>
        <small><bdi dir="ltr">{f.folder}</bdi></small>
        <small>{!f.is_dir && <><bdi>{sizeWords(f.size)}</bdi> · </>}<bdi>{atDate(f.at)}</bdi></small></span></div>
    <Failed>{error}</Failed>
    <div className="out-acts">
      {f.is_dir
        ? <button type="button" className="tool-chip" disabled={!!busy} onClick={() => open('search_files', { query: '', folder: f.path })}>מה יש בתיקייה</button>
        : <>
          {(f.image || !UNREADABLE.test(f.name)) && <button type="button" className="tool-chip" disabled={!!busy} onClick={() => open('read_file', { path: f.path })}>{f.image ? 'להציג' : 'לקרוא'}</button>}
          <button type="button" className="tool-chip" disabled={!!busy} onClick={get}><IconDownload width={15} height={15} aria-hidden />{busy === 'share_file' ? 'מכינה…' : 'הורדה'}</button>
        </>}
    </div>
  </div>
}

function Files({ d, run }: { d: Of<'files'>; run: ToolRun }) {
  if (!d.items.length) return <p className="out-none">{d.partial ? 'לא נמצא, אבל החיפוש נעצר באמצע כי יש הרבה קבצים. שם מדויק יותר יעזור.' : 'לא נמצא קובץ כזה בתיקיות שבינה רשאית לחפש בהן.'}</p>
  return <>
    {d.some && <p className="tool-quiet">אין שם שמכיל את כל המילים. אלה מכילים חלק מהן.</p>}
    <div className="out-list">{d.items.map((f) => <File key={f.path} f={f} run={run} />)}</div>
    {d.total > d.items.length && <p className="tool-quiet">מוצגים {d.items.length} מתוך {d.total}{d.partial && '+'}. חיפוש מדויק יותר יראה אחרים.</p>}
  </>
}

// ---------- the world ----------

function Hits({ title, rows }: { title: string; rows: SearchHit[] }) {
  if (!rows.length) return null
  return <section>
    <h3 className="out-h">{title}</h3>
    <div className="out-list">{rows.map((x, i) => <div key={i} className="out-item">
      <b dir="auto">{x.title}</b>
      {hostOf(x.url) && <small><bdi dir="ltr">{hostOf(x.url)}</bdi></small>}
      {x.snippet && <p dir="auto">{x.snippet}</p>}
      {isWeb(x.url) && <div className="out-acts">
        <button type="button" className="tool-chip" onClick={() => api.openOutside(x.url)}><IconGlobe width={15} height={15} aria-hidden />לפתוח</button>
        <button type="button" className="tool-chip quiet" onClick={() => emit('bina:tool', { name: 'fetch_page', text: x.url, push: true })}>לקרוא כאן</button>
      </div>}
    </div>)}</div>
  </section>
}

function Weather({ d }: { d: Of<'weather'> }) {
  return <>
    <div className="out-now"><span className="out-temp">{Math.round(d.now.temp)}°</span>
      <span><b dir="auto">{d.place}</b><small>{d.now.text}</small></span></div>
    <p className="tool-quiet">מרגיש כמו {Math.round(d.now.feels)}° · לחות {Math.round(d.now.humidity)}% · רוח {Math.round(d.now.wind)} קמ״ש</p>
    <div className="out-days">{d.days.map((x) => <div key={x.date}>
      <b>{dayWord(x.date)}</b><span>{x.text}</span>
      <span className="out-rain">{x.rain ? `${x.rain}% גשם` : ''}</span>
      <span className="out-range"><bdi dir="ltr">{Math.round(x.min)}°–{Math.round(x.max)}°</bdi></span>
    </div>)}</div>
  </>
}

function Page({ d }: { d: Of<'page'> }) {
  return <>
    <div className="out-title"><b dir="auto">{d.title}</b><small><bdi dir="ltr">{d.host}</bdi></small></div>
    <LongText text={d.text} total={d.total} />
    {isWeb(d.url) && <div className="out-acts"><button type="button" className="tool-chip" onClick={() => api.openOutside(d.url)}><IconGlobe width={15} height={15} aria-hidden />לפתוח בדפדפן</button></div>}
  </>
}

function Agenda({ d }: { d: Of<'calendar'> }) {
  const days = agenda(d)
  const [opened] = useState(() => Date.now() / 1000)
  const stale = opened - d.synced_at > 86_400
  return <>
    {!days.length && <p className="out-none">היומן ריק ב-{d.days} הימים הקרובים.</p>}
    {days.map((x) => <section key={x.day}>
      <h3 className="out-h">{dayWord(x.day)}</h3>
      <div className="out-agenda">{x.events.map((e, i) => <div key={i}><time>{e.time}</time>
        <span><b dir="auto">{e.title}</b>{e.location && <small dir="auto">{e.location}</small>}</span></div>)}</div>
    </section>)}
    <p className={stale ? 'out-warn' : 'tool-quiet'}>{stale && <IconAlert width={15} height={15} aria-hidden />}נכון ל{ago(d.synced_at)}.{stale && ' היומן מתעדכן כשפותחים את בינה בטלפון.'}</p>
  </>
}

function Mails({ d, run }: { d: Of<'mails'>; run: ToolRun }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  if (!d.items.length) return <p className="out-none">אין מיילים שמתאימים.</p>
  return <><Failed>{error}</Failed><div className="out-list">{d.items.map((m) => <button type="button" key={m.id} className="out-item tap" disabled={!!busy} onClick={() => {
    setBusy(m.id); setError('')
    api.startRun('email_read', { args: { id: m.id }, parent: run.id })
      .then((r) => emit('bina:run', { id: r.id, push: true }), (e: unknown) => setError(refusalOf(e).message)).finally(() => setBusy(''))
  }}>
    <b dir="auto">{m.subject || 'בלי נושא'}</b>
    <small><bdi>{m.from}</bdi> · <bdi>{m.date}</bdi></small>
    {m.text && <p dir="auto" className="two-lines">{m.text}</p>}
    {m.attachments.length > 0 && <small>מצורפים: <bdi>{m.attachments.join(', ')}</bdi></small>}
  </button>)}</div></>
}

function Mail({ d }: { d: Of<'mail'> }) {
  return <>
    <div className="out-title"><b dir="auto">{d.subject || 'בלי נושא'}</b>
      <small>מאת <bdi>{d.from}</bdi></small><small><bdi>{d.date}</bdi></small></div>
    <LongText text={d.text} total={d.total} />
    {d.attachments.length > 0 && <p className="tool-quiet">מצורפים: <bdi>{d.attachments.join(', ')}</bdi></p>}
  </>
}

// ---------- the computer ----------

const gb = (mib: number) => (mib / 1024).toFixed(1)

function System({ d }: { d: Of<'system'> }) {
  return <dl className="facts">
    <dt>מעבד</dt><dd>{d.cpu === null ? '—' : `${Math.round(d.cpu)}% בשימוש`}</dd>
    <dt>זיכרון</dt><dd>{d.mem_used} מתוך {d.mem_total} GB</dd>
    <dt>כרטיס מסך</dt><dd>{d.gpu ? `${gb(d.gpu.used_mib)} מתוך ${gb(d.gpu.total_mib)} GB · ${Math.round(d.gpu.temp_c)}° · ${d.gpu.busy}%` : 'אין נתון'}</dd>
    {d.battery && <><dt>סוללה</dt><dd>{d.battery.percent}% · {d.battery.charging ? 'מחובר לחשמל' : 'על סוללה'}</dd></>}
    {d.disks.map((x) => <Fact key={x.drive} name={<>דיסק <bdi>{x.drive}</bdi></>}>{Math.round(x.free_gb)} GB פנויים מתוך {Math.round(x.size_gb)}</Fact>)}
    <dt>הכי הרבה זיכרון</dt><dd>{d.top.slice(0, 3).map((p) => <div key={p.name}><bdi>{p.name}</bdi> {gb(p.mem_mb)} GB</div>)}</dd>
    <dt>פועל מאז</dt><dd><bdi dir="ltr">{d.boot}</bdi></dd>
  </dl>
}
function Fact({ name, children }: { name: ReactNode; children: ReactNode }) { return <><dt>{name}</dt><dd>{children}</dd></> }

function Command({ d }: { d: Of<'command'> }) {
  return <>
    {d.code !== 0 && <p className="out-warn"><IconAlert width={15} height={15} aria-hidden />הפקודה הסתיימה עם שגיאה (קוד {d.code}).</p>}
    {d.out.trim() ? <LongText text={d.out} mono total={d.total} /> : <p className="out-none">{d.code === 0 ? 'בוצע. לפקודה אין פלט.' : 'אין פלט.'}</p>}
  </>
}

/** A file's text, and where it is. */
function TextFile({ d }: { d: Of<'text'> }) {
  return <>
    <div className="out-title"><b dir="auto">{d.title}</b><small><bdi dir="ltr">{d.path}</bdi></small></div>
    <LongText text={d.text} total={d.total} />
  </>
}

function View({ d, run }: { d: ToolData; run: ToolRun }): ReactNode {
  switch (d.kind) {
    case 'note': return <OwnList kind="note" items={[d.item]} alone />
    case 'notes': return <OwnList kind="note" items={d.items} />
    case 'memory': return <OwnList kind="memory" items={[d.item]} alone />
    case 'memories': return <OwnList kind="memory" items={d.items} />
    case 'reminder': return <Scheduled d={d} />
    case 'files': return <Files d={d} run={run} />
    case 'text': return <TextFile d={d} />
    case 'search': return d.news.length + d.wiki.length === 0 ? <p className="out-none">לא נמצאו תוצאות. החיפוש הוא בחדשות ובוויקיפדיה, לא בכל הרשת.</p>
      : <><Hits title="חדשות" rows={d.news} /><Hits title="ויקיפדיה" rows={d.wiki} /></>
    case 'page': return <Page d={d} />
    case 'weather': return <Weather d={d} />
    case 'calendar': return <Agenda d={d} />
    case 'mails': return <Mails d={d} run={run} />
    case 'mail': return <Mail d={d} />
    case 'system': return <System d={d} />
    case 'command': return <Command d={d} />
    default: return run.out ? <LongText text={run.out} /> : null
  }
}

/** Kinds whose view already says what happened, so the one-line summary above it would only repeat it. */
const SAYS_IT = new Set(['reminder', 'weather', 'page', 'text', 'mail', 'system', 'command'])

export function Outcome({ run }: { run: ToolRun }) {
  const d = run.data ?? null
  const f = run.file
  const empty = d && 'items' in d && d.items.length === 0
  return <div className="outcome">
    {run.display && !empty && !(d && SAYS_IT.has(d.kind)) && !(d?.kind === 'search' && d.news.length + d.wiki.length === 0) && !(d?.kind === 'calendar' && !d.events.length)
      && <p className="out-done"><IconCheck width={20} height={20} aria-hidden />{run.display}</p>}
    {f && (f.mime === 'text/html' ? <PageCard f={f} /> : <DownloadCard f={f} />)}
    {d ? <View d={d} run={run} /> : !f && run.out && (run.tool === 'ask_claude' ? <BinaText text={run.out} /> : <LongText text={run.out} />)}
  </div>
}
