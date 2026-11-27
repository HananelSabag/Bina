// The conversation column: conversation header, scrollable thread, and composer.

import { AnimatePresence, motion } from 'motion/react'
import { type ChangeEvent, memo, type MouseEvent, type ReactNode, type SetStateAction, type SVGProps, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Approval, FileInfo, Message, ModelStatus, ToolCall } from './protocol'
import { api } from './api'
import { useBack } from './back'
import { nowSpeaking, onSpeaking, speak, stopSpeaking } from './speak'
import { emit, listen } from './bus'
import { useCompactView } from './compact'
import { type SendResult, useBina } from './context'
import type { Draft } from './state'
import { isTaskChat, scheduledTaskTitle, type TaskBrief, taskDisplayText, taskPrompt, repeatName } from './taskChat'
import { displayModel, textDir } from './text'
import {
  IconAlert, IconBell, IconBrain, IconCalendar, IconCamera, IconCheck, IconChevron, IconCopy, IconDownload, IconFile, IconFolder, IconGame,
  IconClip, IconGlobe, IconHeart, IconImage, IconSpeaker, IconMenu, IconMic, IconNote, IconPlay, IconSend, IconShield, IconSpark, IconStop, IconTerminal, IconX,
} from './icons'
import { dictate, voiceAvailable } from './voice'

const spring = { type: 'spring', bounce: 0, duration: 0.35 } as const

/** Whole seconds since this component mounted, ticking once a second. Mount it where a wait starts. */
function useSeconds(): number {
  const [t0] = useState(() => Date.now())
  const [now, setNow] = useState(t0)
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  return Math.max(0, Math.floor((now - t0) / 1000))
}

function duration(seconds: number): string {
  const t = Math.round(seconds)
  return t < 60 ? `${t} שנ׳` : `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')} דק׳`
}

/** A live "how long so far", so a long wait reads as work, not as a hang. */
function Seconds() {
  const s = useSeconds()
  return s >= 1 ? <span className="secs">{duration(s)}</span> : null
}

function Waiting({ children }: { children: ReactNode }) {
  return <div className="waiting" role="status"><span className="dot loading" /><span>{children}</span><Seconds /></div>
}

/** Seconds until a unix time, ticking once a second. */
function useRemaining(until: number): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  return Math.max(0, Math.round(until - now / 1000))
}

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

/** When a message was written: "14:32", "אתמול 14:32", or "3.11 14:32". */
function sentAt(ts: number): string {
  const d = new Date(ts * 1000)
  const time = d.toLocaleTimeString('he-IL', { hour: '2-digit', minute: '2-digit' })
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const days = Math.round((day(new Date()) - day(d)) / 86_400_000)
  return days === 0 ? time : days === 1 ? `אתמול ${time}` : `${d.getDate()}.${d.getMonth() + 1} ${time}`
}


// ---------- top bar ----------

function modelLabel(m: ModelStatus | null) {
  if (!m) return { dot: '', text: '…', sub: '' }
  if (m.game_mode) return { dot: 'game', text: 'game mode', sub: m.detail?.startsWith('game mode: ') ? m.detail.slice(11) : 'GPU free' }
  // smart game mode (gpuwatch.py): another process holds the card, so Bina waits instead of loading on top
  if (m.state === 'off' && m.detail?.startsWith('הכרטיס תפוס')) return { dot: 'game', text: 'הכרטיס תפוס', sub: 'מחכה' }
  switch (m.state) {
    case 'ready': return { dot: 'ready', text: displayModel(m.profile ?? ''), sub: 'ready' }
    case 'loading': return { dot: 'loading', text: displayModel(m.profile ?? ''), sub: 'loading…' }
    case 'error': return { dot: 'error', text: displayModel(m.profile ?? 'model'), sub: 'error' }
    default: return { dot: '', text: 'no model', sub: 'off' }
  }
}

export function ModelChoices({ onPick }: { onPick?: () => void }) {
  const { state, loadProfile, setGameMode, profile, think, setThink } = useBina()
  const m = state.model
  const descr: Record<string, string> = {
    smart: 'Qwen3.6 35B MoE · smart, ~18 tok/s', fast: 'Qwen3.5 4B · fast, ~77 tok/s',
    gemma: 'Gemma 4 E4B · פנינה: עברית טובה, קלילה',
    'fast-tuned': 'fast + LoRA שלמד מ-smart · ניסוי',
  }
  return (
    <>
        <div className="menu-label">מודל (אחד נכנס ל-GPU בכל רגע)</div>
        {state.profiles.map((p) => (
          <button key={p.name} className="menu-item" role={onPick ? 'menuitemradio' : undefined}
            aria-checked={onPick ? profile === p.name : undefined} aria-pressed={!onPick ? profile === p.name : undefined}
            onClick={() => { void loadProfile(p.name); onPick?.() }}>
            <span><span dir="ltr">{displayModel(p.name)}</span><span className="sub">{descr[p.name] ?? p.file}</span></span>
            {profile === p.name && <IconCheck className="check" width={18} height={18} />}
          </button>
        ))}
        <div className="menu-sep" />
        {/* both models can think: one switch for whichever answers (it was a chip in the composer) */}
        <button className="menu-item" role={onPick ? 'menuitemcheckbox' : undefined} aria-checked={onPick ? think : undefined}
          aria-pressed={!onPick ? think : undefined} onClick={() => { setThink(!think); onPick?.() }}>
          <IconSpark width={18} height={18} />
          <span>חשיבה<span className="sub" style={{ direction: 'rtl' }}>חושבת לפני שהיא עונה: איטי יותר, טוב לשאלות מסובכות</span></span>
          {think && <IconCheck className="check" width={18} height={18} />}
        </button>
        <div className="menu-sep" />
        <button className="menu-item" role={onPick ? 'menuitemcheckbox' : undefined} aria-checked={onPick ? !!m?.game_mode : undefined}
          aria-pressed={!onPick ? !!m?.game_mode : undefined} onClick={() => { void setGameMode(!m?.game_mode); onPick?.() }}>
          <IconGame width={18} height={18} />
          <span>{m?.game_mode ? 'לצאת מ-game mode' : 'Game mode'}<span className="sub" style={{ direction: 'rtl' }}>
            {m?.game_mode ? 'בינה תטען את המודל מחדש' : 'משחרר את ה-GPU למשחקים'}</span></span>
        </button>
        {m?.state === 'error' && m.detail && <div className="menu-label" style={{ color: 'var(--bad)' }}>{m.detail}</div>}
        {m?.state === 'off' && m.detail?.startsWith('הכרטיס תפוס') && <div className="menu-label">{m.detail}</div>}
        {m?.game_mode && m.detail?.startsWith('game mode: ') && (
          <div className="menu-label">ירדה מהכרטיס בשביל {m.detail.slice(11)}, ותחזור לבד דקה אחרי שייסגר</div>)}
    </>
  )
}

function TopBar({ title, onMenu, onTasks, onClose }: { title: string; onMenu?: () => void; onTasks?: () => void; onClose?: () => void }) {
  const { state, think } = useBina()
  const [menu, setMenu] = useState(false)
  const label = modelLabel(state.model)
  return (
    <header className={`topbar glass${menu ? ' model-menu-open' : ''}`}>
      {onClose ? <button type="button" className="topbar-back" onClick={onClose}><IconChevron aria-hidden width={17} height={17} />למשימות</button>
        : onMenu && <button type="button" className="icon-btn only-mobile topbar-menu" aria-label="תפריט ניווט" onClick={onMenu}><IconMenu /></button>}
      <h1 className="title" dir="auto" title={title}>{title}</h1>
      <div className="topbar-model">
        <button type="button" className={`pill ${label.dot === 'loading' ? 'busy' : ''}`} onClick={() => setMenu((v) => !v)}
          aria-label={`בחירת מודל · ${label.text} · ${label.sub}`} aria-haspopup="menu" aria-expanded={menu}>
          <span className={`dot ${label.dot}`} aria-hidden /><bdi className="model-name">{label.text}</bdi>
          {think && <span className="pill-think" title="חשיבה פעילה"><IconSpark width={13} height={13} aria-hidden /><span className="sr-only">חשיבה פעילה</span></span>}
          <IconChevron width={14} height={14} aria-hidden className="model-chevron" />
        </button>
        {/* the backdrop outside AnimatePresence: gone the moment the menu closes, not after its animation */}
        {menu && <div className="scrim" style={{ background: 'transparent' }} onClick={() => setMenu(false)} />}
        <AnimatePresence>{menu && <ModelMenu onClose={() => setMenu(false)} />}</AnimatePresence>
      </div>
      {onTasks && <button type="button" className="topbar-tasks only-mobile" onClick={onTasks}><IconCalendar aria-hidden width={17} height={17} />משימות</button>}
    </header>
  )
}

function ModelMenu({ onClose }: { onClose: () => void }) {
  useBack(true, onClose)
  return <motion.div className="menu glass" role="menu" initial={{ opacity: 0, scale: 0.96, y: -6 }}
    animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96, y: -6 }} transition={spring}
    style={{ transformOrigin: 'top left' }}><ModelChoices onPick={onClose} /></motion.div>
}

// ---------- messages ----------

const BinaText = memo(function BinaText({ text }: { text: string }) {
  return <Markdown remarkPlugins={[remarkGfm]} components={{
    a: (p) => <a {...p} target="_blank" rel="noreferrer" />,
    // an image in an answer would load from its address the moment it shows, with no tap: a way to
    // carry what's in the conversation out in the address (outside content can ask for exactly that).
    // Bina never has a reason to embed one, so it's a link the user may tap instead.
    img: ({ src, alt }) => (typeof src === 'string' && /^https?:/i.test(src)
      ? <a href={src} target="_blank" rel="noreferrer">{alt || 'תמונה'}</a> : <span>{alt}</span>),
  }}>{text}</Markdown>
})

function Reasoning({ text, live, seconds, compact }: { text: string; live?: boolean; seconds?: number; compact?: boolean }) {
  if (!text) return null
  return (
    <details className="reasoning" open={live && !compact}>
      <summary><IconBrain width={15} height={15} />
        {live ? <>חושבת…<Seconds /></> : seconds ? `חשבה ${duration(seconds)}` : 'הדרך שבה חשבה'}</summary>
      <div className="body">{text}</div>
    </details>
  )
}

/** Clipboard API needs a secure origin; the phone on the LAN is plain http, so fall back. */
async function copyText(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text)
  const t = document.createElement('textarea')
  t.value = text
  t.style.position = 'fixed'
  t.style.opacity = '0'
  document.body.appendChild(t)
  t.select()
  document.execCommand('copy')
  t.remove()
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false)
  return (
    <button className="copy" aria-label="העתקה" onClick={() => {
      void copyText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1400) })
    }}>
      {done ? <IconCheck width={14} height={14} /> : <IconCopy width={14} height={14} />}{done ? 'הועתק' : 'העתקה'}
    </button>
  )
}

/** Keep playback discoverable and explain when this device has no usable local voice. */
function MessageActions({ m }: { m: Message }) {
  const [on, setOn] = useState(() => nowSpeaking() === m.id)
  const [feedback, setFeedback] = useState<string | null>(null)
  useEffect(() => onSpeaking((id) => setOn(id === m.id)), [m.id])
  if (!m.content) return null
  return (
    <><div className="message-actions"><button className="copy" aria-label={on ? 'עצירת ההקראה' : 'השמעה'} onClick={() => {
      setFeedback(null)
      if (on) void stopSpeaking()
      else void speak(m.id, m.content).then(setFeedback)
    }}>
      {on ? <IconStop width={14} height={14} /> : <IconSpeaker width={14} height={14} />}{on ? 'עצירה' : 'השמעה'}
    </button><CopyButton text={m.content} /></div>
      {feedback && <span className="speech-feedback" role="status">{feedback}</span>}</>
  )
}

function Meta({ m }: { m: Message }) {
  const s = m.meta
  return (
    <div className="meta">
      <MessageActions m={m} />
      <span className="when" title={new Date(m.created_at * 1000).toLocaleString('he-IL')}>{sentAt(m.created_at)}</span>
      {s.finish_reason === 'length' && <span className="stopped">התשובה נקטעה</span>}
    </div>
  )
}

// ---------- tools and approvals ----------

function ToolIcon({ name, ...p }: { name?: string } & SVGProps<SVGSVGElement>) {
  if (name?.includes('reminder') || name === 'schedule_task') return <IconBell {...p} />
  if (name === 'share_file') return <IconDownload {...p} />
  if (name === 'run_command' || name === 'system_status' || name === 'take_screenshot') return <IconTerminal {...p} />
  if (name === 'camera_photo') return <IconShield {...p} />
  if (name === 'web_search' || name === 'fetch_page') return <IconGlobe {...p} />
  if (name && ['remember', 'recall', 'forget', 'search_conversations', 'read_conversation'].includes(name)) return <IconHeart {...p} />
  if (name?.includes('note')) return <IconNote {...p} />
  if (name?.includes('file')) return <IconFolder {...p} />
  return <IconSpark {...p} />
}

const TOOL_AUTHORIZATION = { 'read-only': 'קריאה בלבד', standing: 'באישור קבוע', quiet: 'בוצע אוטומטית' } as const

/** One tool call's outcome: a quiet row. Open it to see exactly what Bina read back. */
function ToolStep({ m }: { m: Message }) {
  const { status = 'done', title, display, name, approval, auto } = m.meta
  return (
    <details className={`tool-step ${status}`}>
      <summary>
        <ToolIcon name={name} className="tool-ic" width={15} height={15} />
        <span className="tool-title">{title ?? name}</span>
        {display && <span className="tool-display">{display}</span>}
        {status === 'done' && approval?.by && <span className="tool-by">אושר · <span dir="auto">{approval.by}</span></span>}
        {auto && <span className="tool-by">{TOOL_AUTHORIZATION[auto]}</span>}
      </summary>
      <pre className="tool-body" dir="auto">{m.content}</pre>
    </details>
  )
}

/** The calls of the latest step that have no result yet: running now, or waiting for approval. */
function pendingCalls(messages: Message[]): ToolCall[] {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]
    if (m.role === 'user') return []
    if (m.role === 'assistant') {
      const done = new Set(messages.slice(i + 1).map((x) => x.meta.tool_call_id))
      return (m.meta.tool_calls ?? []).filter((c) => !done.has(c.id))
    }
  }
  return []
}

/** bulldog, as drawn in the phase 1 sketch: what will happen (written by the core from the real
 *  arguments, not by the model), approve or not now, and how long until silence counts as no. */
function ApprovalCard({ a }: { a: Approval }) {
  const { answerApproval } = useBina()
  const [sent, setSent] = useState(false)
  const [code, setCode] = useState('')
  const left = useRemaining(a.expires_at)
  const reply = (yes: boolean) => { if (answerApproval(a.id, yes, yes && a.needs_code ? code : undefined)) setSent(true) }
  return (
    <motion.div className="approval glass" role="group" aria-label={`בקשת אישור: ${a.title}`}
      initial={{ opacity: 0, y: 10, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={spring}>
      <div className="approval-h"><IconShield width={15} height={15} />בינה מבקשת אישור</div>
      <div className="approval-what"><ToolIcon name={a.tool} width={18} height={18} /><span>{a.title}</span></div>
      {a.lines.map((line, i) => <div key={i} className="approval-line" dir="auto">{line}</div>)}
      {a.code && <pre className="approval-code" dir="auto">{a.code}</pre>}
      {a.danger && <div className="approval-warn danger"><IconAlert width={15} height={15} /><span>{a.danger}</span></div>}
      {a.warning && <div className="approval-warn"><IconAlert width={15} height={15} /><span>{a.warning}</span></div>}
      {a.needs_code && (
        <input className="field approval-pin" type="password" inputMode="numeric" autoComplete="off" value={code}
          onChange={(e) => setCode(e.target.value)} placeholder="הקוד האישי שלך" aria-label="הקוד האישי" disabled={sent}
          onKeyDown={(e) => { if (e.key === 'Enter' && code) reply(true) }} />
      )}
      <div className="approval-acts">
        <button className="btn primary" disabled={sent || (a.needs_code && !code)} onClick={() => reply(true)}>אישור</button>
        <button className="btn" disabled={sent} onClick={() => reply(false)}>לא עכשיו</button>
      </div>
      <div className="approval-foot">{sent ? 'נשלח…' : `בלי תשובה הבקשה תבוטל בעוד ${mmss(left)}`}</div>
    </motion.div>
  )
}

/** Keep routine reminders and drafts on the Tasks page, leaving the conversation readable. */
function Banners({ loading, hasDraft, taskMode, onTasks }: { loading: string | null; hasDraft: boolean; taskMode: boolean; onTasks?: () => void }) {
  const { state, open } = useBina()
  const elsewhere = taskMode ? [] : Object.values(state.approvals).filter((a) => a.conversation_id !== state.currentId)
  const first = elsewhere[0]
  const taskApproval = first && isTaskChat(state.conversations.find((item) => item.id === first.conversation_id)?.title ?? '')
  return (
    <div className="banners">
      {state.connection !== 'open' ? (
        <div className="offline glass" role="status"><span className="dot loading" />
          {state.connection === 'connecting' ? 'מתחברת לבינה…' : 'אין חיבור למחשב. מנסה שוב…'}</div>
      ) : loading !== null && !hasDraft ? (
        <div className="offline glass" role="status"><span className="dot loading" />
          טוענת את <span dir="ltr">{displayModel(loading)}</span> לזיכרון…<Seconds /></div>
      ) : null}
      {state.navigation === 'opening' && <div className="offline glass" role="status"><span className="dot loading" /> פותחת שיחה…</div>}
      {state.navigation === 'failed' && <div className="offline glass" role="alert">השיחה לא נפתחה. אפשר לבחור בה שוב.</div>}
      {first && <button className="approval-shortcut glass" onClick={() => {
        if (taskApproval) onTasks?.()
        else void open(first.conversation_id)
      }}>
        <IconShield width={16} height={16} />
        {elsewhere.length === 1 ? 'אישור אחד מחכה לך' : `${elsewhere.length} אישורים מחכים לך`}
      </button>}
    </div>
  )
}

// ---------- files ----------

const sizeText = (n: number) => n < 1024 ? `${n} B` : n < 2 ** 20 ? `${Math.round(n / 1024)} KB` : `${(n / 2 ** 20).toFixed(1)} MB`
const isImage = (f: { mime?: string; type?: string }) => (f.mime ?? f.type ?? '').startsWith('image/')
const isVideo = (f: { mime?: string; type?: string }) => (f.mime ?? f.type ?? '').startsWith('video/')
const isMedia = (f: { mime?: string; type?: string }) => isImage(f) || isVideo(f)

/** A sent image, fetched with the device token (an <img> alone can't send it). */
export function Thumb({ f }: { f: FileInfo }) {
  const [src, setSrc] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  useEffect(() => {
    let url: string | null = null
    let live = true
    api.fileUrl(f.id).then((u) => { url = u; if (live) setSrc(u); else URL.revokeObjectURL(u) }).catch(() => {})
    return () => { live = false; if (url) URL.revokeObjectURL(url) }
  }, [f.id])
  if (!src) return <div className="thumb empty" aria-label={f.name} />
  return (<>
    <button className="thumb-btn" onClick={() => setOpen(true)} aria-label={`פתיחה בגדול: ${f.name}`}>
      {isVideo(f) ? <video className="thumb" src={src} muted playsInline preload="metadata" /> : <img className="thumb" src={src} alt={f.name} />}
      {isVideo(f) && <span className="play-badge" aria-hidden><IconPlay width={22} height={22} /></span>}
    </button>
    {createPortal(<AnimatePresence>{open && <Viewer key="viewer" f={f} src={src} onClose={() => setOpen(false)} />}</AnimatePresence>,
      document.body)}
  </>)
}

/** An image or a video, full screen. An image fits the screen; a tap shows it at its real size, to
 *  pan around (a 2560px screenshot on a phone), and another tap fits it again. */
function Viewer({ f, src, onClose }: { f: FileInfo; src: string; onClose: () => void }) {
  useBack(true, onClose)
  const [real, setReal] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const tapped = useRef({ x: 0.5, y: 0.5 }) // where on the image the tap was, 0..1: the real size opens there
  useLayoutEffect(() => {
    const el = stage.current
    if (!real || !el) return
    el.scrollLeft = tapped.current.x * el.scrollWidth - el.clientWidth / 2
    el.scrollTop = tapped.current.y * el.scrollHeight - el.clientHeight / 2
  }, [real])
  const toggle = (e: MouseEvent<HTMLImageElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    if (!real) tapped.current = { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }
    setReal(!real)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const video = isVideo(f)
  return (
    <motion.div className="viewer" role="dialog" aria-modal aria-label={f.name}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
      <div className="viewer-bar">
        <span className="viewer-name" dir="auto">{f.name}</span>
        <button className="icon-btn" aria-label="הורדה" onClick={() => void api.download(f.id)}><IconDownload /></button>
        <button className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button>
      </div>
      <div ref={stage} className={`viewer-stage${real ? ' real' : ''}`} onClick={(e) => { if (e.target === e.currentTarget && !real) onClose() }}>
        {video ? <video className="viewer-media" src={src} controls autoPlay playsInline />
          : <motion.img className="viewer-media" src={src} alt={f.name} onClick={toggle}
              initial={{ scale: 0.96 }} animate={{ scale: 1 }} transition={spring} draggable={false} />}
      </div>
      {!video && <div className="viewer-hint">{real ? 'נגיעה מחזירה לגודל המסך' : 'נגיעה בתמונה: גודל אמיתי'}</div>}
    </motion.div>
  )
}

function FileChip({ name, size, children }: { name: string; size?: number; children?: ReactNode }) {
  return (
    <div className="file-chip">
      <IconFile width={15} height={15} />
      <span className="fname" dir="auto">{name}</span>
      {size !== undefined && <span className="fsize">{sizeText(size)}</span>}
      {children}
    </div>
  )
}

/** Files sent with a message: images as thumbnails, everything else as a chip. */
function Attachments({ files }: { files: FileInfo[] }) {
  return (
    <div className="attachments">
      {files.map((f) => isMedia(f) ? <Thumb key={f.id} f={f} /> : <FileChip key={f.id} name={f.name} size={f.size} />)}
    </div>
  )
}

/** A file Bina offered from the computer (share_file): nothing moves until you tap it. */
function DownloadCard({ f }: { f: FileInfo }) {
  const [state, setState] = useState<'idle' | 'busy' | 'error'>('idle')
  const get = async () => {
    setState('busy')
    try { await api.download(f.id); setState('idle') } catch { setState('error') }
  }
  return (<>
    {isMedia(f) && f.size < 60 * 2 ** 20 && <Thumb f={f} />}
    <div className="download glass">
      <IconFile className="dl-ic" width={20} height={20} />
      <div className="dl-text"><b dir="auto">{f.name}</b><span>{state === 'error' ? 'ההורדה לא הצליחה, אפשר לנסות שוב' : sizeText(f.size)}</span></div>
      <button className="btn primary sm" disabled={state === 'busy'} onClick={() => void get()}>
        <IconDownload width={15} height={15} />הורדה
      </button>
    </div>
  </>)
}

/** "מחשבון משכנתא.html" → "מחשבון משכנתא" */
const pageTitle = (name: string) => name.replace(/\.html?$/i, '')

/** A page Bina made (make_page): a card, and a tap opens it full screen. */
export function PageCard({ f }: { f: FileInfo }) {
  const [open, setOpen] = useState(false)
  return (<>
    <div className="download glass">
      <IconSpark className="dl-ic" width={20} height={20} />
      <div className="dl-text"><b dir="auto">{pageTitle(f.name)}</b><span>דף אינטראקטיבי · {sizeText(f.size)}</span></div>
      <button className="btn primary sm" onClick={() => setOpen(true)}><IconPlay width={14} height={14} />פתיחה</button>
    </div>
    {createPortal(<AnimatePresence>{open && <PageViewer key="page" f={f} onClose={() => setOpen(false)} />}</AnimatePresence>,
      document.body)}
  </>)
}

/** The page, full screen, boxed in: sandboxed, with no network and no way to the app or its token
 *  (the frame's sandbox here, and the policy the core serves it with: core/bina/tools/pages.py). */
function PageViewer({ f, onClose }: { f: FileInfo; onClose: () => void }) {
  useBack(true, onClose)
  const [src, setSrc] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const loads = useRef(0)
  useEffect(() => {
    let live = true
    api.pageUrl(f.id).then((u) => { if (live) setSrc(u) }, (e: Error) => {
      if (live) setProblem(/isn't there/.test(e.message) ? 'הקובץ כבר לא במחשב' : 'הדף לא נפתח. אפשר לנסות שוב')
    })
    return () => { live = false }
  }, [f.id])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  // the page loaded once; a second load means it went somewhere else (a link, a script, a reload):
  // that address could carry data out, so the page is closed rather than shown somewhere unknown
  const onLoad = () => { loads.current += 1; if (loads.current > 1) { setSrc(null); setProblem('הדף ניסה לעבור לכתובת אחרת, ולכן נסגר') } }
  return (
    <motion.div className="viewer" role="dialog" aria-modal aria-label={pageTitle(f.name)}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
      <div className="viewer-bar">
        <span className="viewer-name" dir="auto">{pageTitle(f.name)}</span>
        <button className="icon-btn" aria-label="הורדה" onClick={() => void api.download(f.id)}><IconDownload /></button>
        <button className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button>
      </div>
      <div className="viewer-stage page">
        {src !== null
          ? <iframe className="page-frame" title={pageTitle(f.name)} sandbox="allow-scripts" src={src}
              referrerPolicy="no-referrer" onLoad={onLoad} />
          : <div className="page-note" role="status">{problem || <span className="dot loading" />}</div>}
      </div>
    </motion.div>
  )
}

// ---------- messages ----------

const MessageView = memo(function MessageView({ m, stopped }: { m: Message; stopped?: boolean }) {
  if (m.role === 'user') {
    const text = taskDisplayText(m.content)
    return (
      <div className="msg-user-wrap">
        {m.meta.attachments?.length ? <Attachments files={m.meta.attachments} /> : null}
        {m.meta.task_title && <div className="task-tag"><IconBell width={12} height={12} />משימה קבועה · {m.meta.task_title}</div>}
        {text && <div className="msg-user" dir={textDir(text)}>{text}</div>}
        <span className="msg-time" title={new Date(m.created_at * 1000).toLocaleString('he-IL')}>{sentAt(m.created_at)}</span>
        {m.meta.recalled?.length ? (
          <div className="recalled" title={m.meta.recalled.map((r) => r.text).join('\n')}>
            <IconHeart width={13} height={13} />
            <span dir="auto">נזכרה: {m.meta.recalled.map((r) => r.text).join(' · ')}</span>
          </div>
        ) : null}
      </div>
    )
  }
  if (m.role === 'tool') {
    return <><ToolStep m={m} /><ToolArtifact m={m} /></>
  }
  const step = !!m.meta.tool_calls?.length // a step that asked for tools: its words, if any, then the tool rows
  return (
    <div className="msg-wrap">
      <Reasoning text={m.reasoning} seconds={m.meta.think_s} />
      {!m.content && m.meta.finish_reason === 'length' && !step
        ? <div className="note">בינה הגיעה לגבול האורך לפני שכתבה תשובה. אפשר לשאול שוב, אולי בלי חשיבה.</div>
        : (m.content || !step) && <div className="msg-bina" dir={textDir(m.content)}><BinaText text={m.content || (stopped ? '…' : '')} /></div>}
      {m.meta.unverified_claim && (
        <div className="note claim"><IconAlert width={14} height={14} />בינה כתבה שעשתה משהו, אבל שום כלי לא הופעל, כנראה שזה לא קרה. אפשר לבקש שוב.</div>
      )}
      {!step && <Meta m={m} />}
    </div>
  )
})

function ToolArtifact({ m }: { m: Message }) {
  const f = m.meta.status === 'done' ? m.meta.file : undefined
  return f ? m.meta.name === 'make_page' ? <PageCard f={f} /> : <DownloadCard f={f} /> : null
}

function MessageGroup({ group, compact }: { group: Message[]; compact: boolean }) {
  if (!compact || !group.some((m) => m.role === 'tool')) return group.map((m) => <MessageView key={m.id} m={m} />)
  const results = group.filter((m) => m.role === 'tool')
  const succeeded = results.filter((m) => (m.meta.status ?? 'done') === 'done')
  const other = results.filter((m) => (m.meta.status ?? 'done') !== 'done')
  const explanation = group.filter((m) => m.role !== 'tool' && !m.meta.unverified_claim && (m.content || m.reasoning))
  return <>
    {(succeeded.length > 0 || explanation.length > 0) && <details className="compact-trace">
      <summary>שלבי הפעולה{succeeded.length ? ` · ${succeeded.length}` : ''}</summary>
      <div className="msg-group">
        {explanation.map((m) => <MessageView key={m.id} m={m} />)}
        {succeeded.map((m) => <ToolStep key={m.id} m={m} />)}
      </div>
    </details>}
    {group.filter((m) => m.role !== 'tool' && m.meta.unverified_claim).map((m) => <MessageView key={m.id} m={m} />)}
    {other.map((m) => <ToolStep key={m.id} m={m} />)}
    {succeeded.filter((m) => m.meta.file).map((m) => <ToolArtifact key={m.id} m={m} />)}
  </>
}

/** A step and the results of its calls read as one block in the thread. */
function groupSteps(messages: Message[]): Message[][] {
  const out: Message[][] = []
  for (const m of messages) {
    const last = out[out.length - 1]
    if (m.role === 'tool' && last && (last[0].meta.tool_calls?.length || last[0].role === 'tool')) last.push(m)
    else out.push([m])
  }
  return out
}

/** The answer being written. Before the first word it says which wait this is: the model loading
 *  (after a switch), the model reading the conversation (after a switch every message is read
 *  again), or just the first words on their way. Each phase has its own clock (the key). */
function DraftView({ d, loading, compact }: { d: Draft; loading: string | null; compact: boolean }) {
  // a tool call being written (a page: minutes): what and how far, so it reads as work, not a hang
  const writing = d.writing && (
    <Waiting key="tool">כותבת: {d.writing.title} · {d.writing.chars.toLocaleString('he-IL')} תווים</Waiting>
  )
  if (!d.content && !d.reasoning) {
    const p = d.progress
    if (writing) return writing
    if (loading !== null) return <Waiting key="load">טוענת את <span dir="ltr">{loading}</span> לזיכרון…</Waiting>
    if (p && p.total >= 400 && p.done < p.total) {
      const pct = Math.round((100 * p.done) / p.total)
      return <Waiting key="read">קוראת את השיחה…{pct > 0 ? ` ${pct}%` : ''}</Waiting>
    }
    return <Waiting key="write">בינה כותבת…</Waiting>
  }
  return (
    <div>
      <Reasoning text={d.reasoning} live={!d.content && !writing} compact={compact} />
      {d.content && <div className="msg-bina streaming" dir={textDir(d.content)}><BinaText text={d.content} /></div>}
      {writing}
    </div>
  )
}

const QUICK_ACTIONS: { label: string; text: string; live?: boolean; Icon: typeof IconCamera; tone: string }[] = [
  { label: 'היומן שלי היום', text: 'מה יש לי ביומן היום?', Icon: IconCalendar, tone: 'warm' },
  { label: 'מציאת קובץ', text: 'תמצאי לי במחשב קובץ או סרטון בשם ', Icon: IconFolder, tone: 'blue' },
  { label: 'שידור חי מהמצלמה', text: '', live: true, Icon: IconCamera, tone: 'violet' },
  { label: 'בדיקת דואר', text: 'בדקי אם הגיע אליי דואר חדש.', Icon: IconNote, tone: 'mint' },
]

function greeting(hour: number): string {
  return hour < 5 ? 'לילה טוב' : hour < 12 ? 'בוקר טוב' : hour < 17 ? 'צהריים טובים' : hour < 21 ? 'ערב טוב' : 'לילה טוב'
}

const taskDate = new Intl.DateTimeFormat('he-IL', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
const taskTime = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const taskDateLabels = { create: 'מועד מבוקש', change: 'מועד נוכחי', run: 'זמן הרצה' }

function TaskSummary({ brief, scheduledTitle, awaitingApproval }: {
  brief?: TaskBrief; scheduledTitle: string; awaitingApproval: boolean
}) {
  const title = brief?.title || scheduledTitle
  if (!title && !awaitingApproval) return null
  const when = brief?.at == null ? null : new Date(brief.at * 1000)
  return <section className="task-summary" aria-label="פרטי המשימה">
    {title && <div className="task-summary-heading">
      <span className="task-summary-icon"><IconCalendar width={21} height={21} aria-hidden /></span>
      <div className="task-summary-label">
        <span>{brief?.kind ?? 'אוטומציה'}</span>
        <h2 dir="auto">{title}</h2>
      </div>
    </div>}
    {brief && <dl className="task-summary-facts">
      {when && <div><dt>{taskDateLabels[brief.intent]}</dt><dd>
        <time dateTime={when.toISOString()}>{taskDate.format(when)} · <bdi>{taskTime.format(when)}</bdi></time>
      </dd></div>}
      {brief.repeat !== undefined && <div><dt>חזרה</dt><dd>{repeatName(brief.repeat)}</dd></div>}
      {brief.recipient && <div><dt>נמען</dt><dd dir="auto">{brief.recipient}</dd></div>}
    </dl>}
    {awaitingApproval && <div className="task-summary-approval" role="status">
      <IconShield width={16} height={16} aria-hidden /> ממתינה לאישור שלך
    </div>}
  </section>
}

function Hello({ onPick }: { onPick: (s: string) => void }) {
  const [greet] = useState(() => greeting(new Date().getHours())) // decided once, not on every render
  return (
    <div className="hello hello-home">
      <section className="home-board" aria-labelledby="home-title">
        <div className="home-intro">
          <div className="home-copy">
            <p className="home-greeting">{greet}</p>
            <h2 id="home-title">מה נעשה היום?</h2>
          </div>
          <div className="home-emblem" aria-hidden="true">
            <img src="/bina-emblem.webp" alt="" width={512} height={512} fetchPriority="high" />
          </div>
        </div>
        <div className="suggestions" aria-label="פעולות מהירות">
          {QUICK_ACTIONS.map(({ label, text, live, Icon, tone }) => (
            <button type="button" className={`suggestion suggestion-${tone}`} key={label}
              onClick={() => live ? emit('bina:live', null) : onPick(text)}>
              <span className="suggestion-icon"><Icon aria-hidden width={19} height={19} /></span>
              <span>{label}</span>
              <IconChevron className="suggestion-arrow" aria-hidden width={14} height={14} />
            </button>
          ))}
        </div>
      </section>
    </div>
  )
}

// ---------- composer ----------

/** Select an attachment from the gallery, camera, or filesystem. */
function Attach({ onFiles, camera }: { onFiles: (list: FileList | null) => void; camera: boolean }) {
  const [open, setOpen] = useState(false)
  const gallery = useRef<HTMLInputElement>(null)
  const shoot = useRef<HTMLInputElement>(null)
  const any = useRef<HTMLInputElement>(null)
  useBack(open, () => setOpen(false))
  const pick = (input: { current: HTMLInputElement | null }) => { setOpen(false); input.current?.click() }
  const take = (e: ChangeEvent<HTMLInputElement>) => { onFiles(e.target.files); e.target.value = '' }
  return (
    <div className="attach">
      <input ref={gallery} type="file" accept="image/*,video/*" multiple hidden onChange={take} />
      <input ref={shoot} type="file" accept="image/*" capture="environment" hidden onChange={take} />
      <input ref={any} type="file" multiple hidden onChange={take} />
      <button type="button" className={`attach-btn ${open ? 'on' : ''}`} aria-label="צירוף תמונה או קובץ" title="צירוף קובץ" aria-haspopup="menu"
        aria-expanded={open} onClick={() => setOpen((v) => !v)}><IconClip aria-hidden /></button>
      {/* outside AnimatePresence: gone the moment the menu closes, so it never catches the next tap */}
      {open && <div className="scrim" style={{ background: 'transparent' }} onClick={() => setOpen(false)} />}
      <AnimatePresence>
        {open && (
          <motion.div className="menu attach-menu glass" role="menu" transition={spring}
            initial={{ opacity: 0, scale: 0.96, y: 6 }} animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96, y: 6 }}>
            <button className="menu-item" role="menuitem" onClick={() => pick(gallery)}><IconImage width={18} height={18} />תמונה מהגלריה</button>
            {camera && <button className="menu-item" role="menuitem" onClick={() => pick(shoot)}><IconCamera width={18} height={18} />צילום עכשיו</button>}
            <button className="menu-item" role="menuitem" onClick={() => pick(any)}><IconFile width={18} height={18} />קובץ</button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/** A file being sent from this device: uploading, ready (info), or failed. */
interface Upload { key: string; name: string; size: number; progress: number; info?: FileInfo; error?: string; abort: () => void }
type Delivery = { id: string; status: 'sending' } | { id: string; status: 'unconfirmed' | 'rejected'; message: string }
interface ComposerDraft { text: string; files: Upload[]; delivery?: Delivery }
const EMPTY_COMPOSER: ComposerDraft = { text: '', files: [] }

/** getRandomValues also works on the phone's plain HTTP connection. */
function newRequestId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
}

function Composer({ input, setText, setFiles, startDelivery, finishDelivery, followLatest, showLatest, taskMode }: {
  input: ComposerDraft; setText: (t: string) => void; setFiles: (update: SetStateAction<Upload[]>) => void
  startDelivery: (id: string) => void; finishDelivery: (id: string, result: SendResult) => void
  followLatest: () => void; showLatest: boolean; taskMode: boolean
}) {
  const { state, send, stop, think } = useBina()
  const { text, files, delivery } = input
  const ref = useRef<HTMLTextAreaElement>(null)
  const uploading = files.some((f) => !f.info && !f.error)
  const ready = files.flatMap((f) => (f.info ? [f.info.id] : []))
  const locked = delivery?.status === 'sending' || delivery?.status === 'unconfirmed'

  /** Files start uploading the moment they're picked, so sending is instant. */
  const addFiles = (list: FileList | File[] | null) => {
    if (locked || taskMode) return
    for (const file of Array.from(list ?? []).slice(0, Math.max(0, 10 - files.length))) {
      const key = Math.random().toString(36).slice(2)
      const set = (patch: Partial<Upload>) => setFiles((fs) => fs.map((f) => (f.key === key ? { ...f, ...patch } : f)))
      const up = api.upload(file, (progress) => set({ progress }))
      setFiles((fs) => [...fs, { key, name: file.name, size: file.size, progress: 0, abort: up.abort }])
      up.done.then((info) => set({ info, progress: 1 }), (err: Error) => set({ error: err.message || 'נכשל' }))
    }
  }
  const removeFile = (key: string) => {
    files.find((f) => f.key === key)?.abort()
    setFiles((fs) => fs.filter((f) => f.key !== key))
  }
  // a file dropped anywhere in the window, and text from the quick actions ("today" column)
  const add = useRef(addFiles)
  useLayoutEffect(() => { add.current = addFiles }, [addFiles])
  useEffect(() => {
    if (taskMode) return
    return listen('bina:files', (list) => { if (ref.current?.getClientRects().length) add.current(list) })
  }, [taskMode])
  useEffect(() => {
    if (taskMode) return
    return listen('bina:compose', (t) => {
      if (!ref.current?.getClientRects().length) return
      setText(t)
      requestAnimationFrame(() => { const el = ref.current; if (el) { el.focus(); el.setSelectionRange(t.length, t.length) } })
    })
  }, [setText, taskMode])

  /** Voice typing: what was said is added to the text, to fix up or send. */
  const [listening, setListening] = useState(false)
  const viaVoice = useRef(false) // this message was spoken: its answer will be read aloud
  const speak = async () => {
    setListening(true)
    void stopSpeaking() // the mic mustn't hear Bina
    try {
      const said = (await dictate()).trim()
      if (said) { setText(text.trim() ? `${text.trimEnd()} ${said}` : said); viaVoice.current = true }
      ref.current?.focus()
    } catch { /* no recognizer, or the user closed it */ } finally { setListening(false) }
  }
  const running = !!(state.currentId && state.drafts[state.currentId]) || !!state.pendingRef
  const canSend = state.connection === 'open' && state.navigation !== 'opening'

  useLayoutEffect(() => {
    const t = ref.current
    if (!t) return
    t.style.height = 'auto'
    t.style.height = `${t.scrollHeight}px`
  }, [text])

  const submit = () => {
    const v = text.trim()
    if ((!v && !ready.length) || running || uploading || !canSend || delivery?.status === 'sending') return
    const id = delivery?.id ?? newRequestId()
    const receipt = send(id, taskMode && !state.currentId ? taskPrompt(v) : v, think, ready, viaVoice.current)
    if (!receipt) return
    void stopSpeaking()
    startDelivery(id)
    followLatest()
    void receipt.then((result) => {
      finishDelivery(id, result)
      if (result.status === 'accepted') viaVoice.current = false
    })
  }
  const coarse = typeof matchMedia !== 'undefined' && matchMedia('(pointer: coarse)').matches

  return (
    <div className="composer-wrap">
      {showLatest && <div className="composer-jump">
        <button className="jump-latest" type="button" onClick={followLatest}><IconChevron width={16} height={16} aria-hidden />להודעה האחרונה</button>
      </div>}
      <div className="composer glass">
        {files.length > 0 && (
          <div className="pending-files">
            {files.map((f) => (
              <FileChip key={f.key} name={f.name} size={f.info || f.error ? f.size : undefined}>
                {!f.info && !f.error && <span className="fsize">{Math.round(f.progress * 100)}%</span>}
                {f.error && <span className="ferr">{f.error}</span>}
                <button className="fx" aria-label={`הסרת ${f.name}`} disabled={locked} onClick={() => removeFile(f.key)}><IconX width={13} height={13} /></button>
              </FileChip>
            ))}
          </div>
        )}
        {delivery && <div className="delivery-notice" role="status">
          {delivery.status === 'sending' ? 'ממתינה לאישור קבלה מהשרת…' : delivery.message}
        </div>}
        <div className="composer-row">
          {!locked && !taskMode && <Attach onFiles={addFiles} camera={coarse} />}
          <textarea id={taskMode ? 'task-composer-input' : 'composer-input'} ref={ref} rows={1} value={text} dir="auto" enterKeyHint="send"
            placeholder={taskMode ? 'מה לתאם?' : 'לבקש מבינה…'}
            readOnly={locked} maxLength={taskMode && !state.currentId ? 49_000 : 50_000}
            aria-label={taskMode ? 'בקשה לתיאום משימה' : 'הודעה לבינה'} onChange={(e) => setText(e.target.value)}
            onPaste={(e) => { if (!taskMode && e.clipboardData.files.length) { e.preventDefault(); addFiles(e.clipboardData.files) } }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !coarse && !e.nativeEvent.isComposing) { e.preventDefault(); submit() }
            }} />
          {voiceAvailable && !running && !locked && (
            <button className={`mic ${listening ? 'on' : ''}`} aria-label="הקלדה קולית" aria-pressed={listening} disabled={listening}
              onClick={() => void speak()} title="לדבר במקום להקליד">
              <IconMic />
            </button>
          )}
          {running
            ? <button className="send stop" aria-label="עצירה" onClick={() => stop()}><IconStop /></button>
            : delivery?.status === 'unconfirmed'
              ? <button className="btn sm" type="button" disabled={!canSend} onClick={submit}>לנסות שוב</button>
              : <button className="send" aria-label="שליחה" disabled={!canSend || locked}
                data-idle={(!text.trim() && !ready.length) || uploading || !canSend || locked} onClick={submit}><IconSend /></button>}
        </div>
      </div>
    </div>
  )
}

// ---------- the column ----------

export function Chat({ onMenu, onTasks, onClose, initialText = '', initialConversationId, taskMode = false, taskBrief }: {
  onMenu?: () => void; onTasks?: () => void; onClose?: () => void
  initialText?: string; initialConversationId?: string; taskMode?: boolean; taskBrief?: TaskBrief
}) {
  const { state, clearError, setGameMode, stop } = useBina()
  const compact = useCompactView()
  const [inputs, setInputs] = useState<Record<string, ComposerDraft>>(() => initialText
    ? { [initialConversationId ?? 'new']: { text: initialText, files: [] } }
    : {})
  const scroller = useRef<HTMLDivElement>(null)
  const threadContent = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  const lastScrollTop = useRef(0)
  const lastScrollInput = useRef(-Infinity)
  const id = state.currentId
  const [scrollView, setScrollView] = useState({ id, showLatest: false })
  if (scrollView.id !== id) setScrollView({ id, showLatest: false })
  const draftKey = id ?? 'new'
  const input = inputs[draftKey] ?? EMPTY_COMPOSER
  const setDraftText = useCallback((text: string) => {
    setInputs((all) => {
      const before = all[draftKey] ?? EMPTY_COMPOSER
      if (before.delivery?.status === 'sending' || before.delivery?.status === 'unconfirmed') return all
      return { ...all, [draftKey]: { ...before, text, delivery: undefined } }
    })
  }, [draftKey])
  const setDraftFiles = useCallback((update: SetStateAction<Upload[]>) => {
    setInputs((all) => {
      const before = all[draftKey] ?? EMPTY_COMPOSER
      const files = typeof update === 'function' ? update(before.files) : update
      return { ...all, [draftKey]: { ...before, files, delivery: before.delivery?.status === 'rejected' ? undefined : before.delivery } }
    })
  }, [draftKey])
  const startDelivery = useCallback((id: string) => {
    setInputs((all) => ({ ...all, [draftKey]: { ...(all[draftKey] ?? EMPTY_COMPOSER), delivery: { id, status: 'sending' } } }))
  }, [draftKey])
  const finishDelivery = useCallback((id: string, result: SendResult) => {
    setInputs((all) => {
      const before = all[draftKey]
      if (!before || before.delivery?.id !== id) return all
      return { ...all, [draftKey]: result.status === 'accepted' ? EMPTY_COMPOSER : { ...before, delivery: { id, ...result } } }
    })
  }, [draftKey])
  const draft = id ? state.drafts[id] : state.pendingRef ? { content: '', reasoning: '' } : undefined
  const errorKey = id && state.errors[id] ? id : '' // this conversation's error, else a global one
  const error = state.errors[errorKey]
  const loading = state.model?.state === 'loading' ? state.model.profile ?? '' : null
  const approval = id ? Object.values(state.approvals).find((a) => a.conversation_id === id) : undefined
  const pending = draft && id ? pendingCalls(state.messages) : []
  const groups = useMemo(() => groupSteps(state.messages), [state.messages])

  const sourceTitle = id ? state.conversations.find((c) => c.id === id)?.title ?? '' : ''
  const title = taskMode ? 'שיחת משימה' : sourceTitle || 'בינה'
  const empty = !id && !state.pendingRef && state.messages.length === 0
  const scrollToEnd = useCallback(() => {
    const el = scroller.current
    if (!el?.clientHeight) return
    el.scrollTop = el.scrollHeight
    lastScrollTop.current = el.scrollTop
  }, [])
  const followLatest = () => {
    stick.current = true
    scrollToEnd()
    setScrollView({ id, showLatest: false })
  }
  const markScrollInput = () => { lastScrollInput.current = performance.now() }

  // Opening a conversation shows its latest message, even after reading up in a different one.
  useLayoutEffect(() => {
    stick.current = true
    lastScrollInput.current = -Infinity
    scrollToEnd()
  }, [id, scrollToEnd])

  // Keep streamed updates and composer edits in view on the same render.
  useLayoutEffect(() => {
    if (stick.current) scrollToEnd()
  }, [state.messages, draft?.content, draft?.reasoning, error, approval?.id, input.text, input.files.length, scrollToEnd])

  // The composer and keyboard can resize the thread. Images and expanded content can grow later.
  // Stay at the end only while the reader is there.
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const observer = new ResizeObserver(() => {
      if (stick.current) scrollToEnd()
    })
    observer.observe(el)
    if (threadContent.current) observer.observe(threadContent.current)
    return () => observer.disconnect()
  }, [empty, scrollToEnd])

  const running = !!(id && state.drafts[id])
  useEffect(() => {
    if (!running) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented && scroller.current?.getClientRects().length) stop()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [running, stop])

  return (
    <main className={`main${taskMode ? ' task-chat' : ''}`}>
      <TopBar title={title} onMenu={onMenu} onTasks={onTasks} onClose={onClose} />
      {taskMode && <TaskSummary brief={taskBrief} scheduledTitle={scheduledTaskTitle(sourceTitle)} awaitingApproval={!!approval} />}
      <Banners loading={loading} hasDraft={!!draft} taskMode={taskMode} onTasks={onTasks} />
      <div className="thread" ref={scroller} tabIndex={0} role="region" aria-label={taskMode ? 'התכתבות על משימה' : 'הודעות השיחה'}
        onWheel={markScrollInput} onTouchMove={markScrollInput} onPointerDown={markScrollInput}
        onKeyDown={(e) => { if (['ArrowUp', 'PageUp', 'Home', ' '].includes(e.key)) markScrollInput() }}
        onScroll={(e) => {
          const el = e.currentTarget
          if (!el.clientHeight) return
          const top = el.scrollTop
          const movedUp = top < lastScrollTop.current
          lastScrollTop.current = top
          const atEnd = el.scrollHeight - top - el.clientHeight <= 32
          // Layout changes also dispatch scroll events. Pause only when the reader moved up.
          const readingHistory = movedUp && performance.now() - lastScrollInput.current < 800
          if (atEnd !== stick.current && (atEnd || readingHistory)) {
            stick.current = atEnd
            setScrollView({ id, showLatest: !atEnd })
          }
        }}>
        {empty && taskMode && !taskBrief && <div className="hello hello-task">
          <h2>מה לקבוע או לשנות?</h2>
        </div>}
        {empty && !taskMode && <Hello onPick={(text) => {
          setDraftText(text)
          requestAnimationFrame(() => {
            const composer = document.getElementById('composer-input')
            if (composer instanceof HTMLTextAreaElement) { composer.focus(); composer.setSelectionRange(text.length, text.length) }
          })
        }} />}
        {!empty && (
          <div className="thread-inner" ref={threadContent}>
            <AnimatePresence initial={false}>
              {groups.map((group) => (
                <motion.div key={group[0].id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={spring}
                  className="msg-group">
                  <MessageGroup group={group} compact={compact} />
                </motion.div>
              ))}
            </AnimatePresence>
            {draft && (approval ? <ApprovalCard key={approval.id} a={approval} />
              : pending.length ? <Waiting key={`tool-${pending[0].id}`}>{pending[0].title}…</Waiting>
              : <DraftView d={draft} loading={loading} compact={compact} />)}
            {error && (
              <div className="error-card" role="alert">
                {/* 21.11: a message from bed at night hit game mode; leaving it is one tap here, then send again */}
                <span>{state.model?.game_mode ? 'בינה במצב משחק, והמודל לא טעון. אפשר לצאת ממנו ולשלוח שוב.' : error}</span>
                {state.model?.game_mode && (
                  <button className="btn primary sm" onClick={() => { void setGameMode(false); clearError(errorKey) }}>לצאת ממצב משחק</button>
                )}
                <button aria-label="סגירה" onClick={() => clearError(errorKey)}><IconX width={16} height={16} /></button>
              </div>
            )}
          </div>
        )}
      </div>
      <Composer key={draftKey} input={input} setText={setDraftText} setFiles={setDraftFiles}
        startDelivery={startDelivery} finishDelivery={finishDelivery} followLatest={followLatest} showLatest={!empty && scrollView.showLatest} taskMode={taskMode} />
    </main>
  )
}
