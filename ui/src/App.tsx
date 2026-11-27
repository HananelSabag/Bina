// App shell: pairing gate, layout (sidebar on desktop, drawer on the phone), theme, dialogs.

import { AnimatePresence, motion } from 'motion/react'
import { Component, lazy, type ReactNode, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, auth, isNativeApp, Unauthorized } from './api'
import { useBack } from './back'
import { emit, listen, taskTarget, type TaskTarget } from './bus'
import { AlertBanner } from './AlertBanner'
import { Chat } from './Chat'
import { LiveCam } from './LiveCam'
import { useBina } from './context'
import { clearLocalReminders } from './notify'
import { IconPhone, IconTrash, IconX } from './icons'
import { useModalFocus } from './modal'
import type { Device, Pairing } from './protocol'
import { SETUP_KEY } from './settingsStorage'
import { Sidebar } from './Sidebar'
import { BinaProvider } from './state'
import { Tasks } from './Tasks'
import { isTaskChat, type TaskBrief } from './taskChat'
import './workspaces.css'

const ControlRoom = lazy(() => import('./Control').then(({ ControlRoom }) => ({ default: ControlRoom })))
const InboxDialog = lazy(() => import('./Inbox').then(({ InboxDialog }) => ({ default: InboxDialog })))
const SearchDialog = lazy(() => import('./Search').then(({ SearchDialog }) => ({ default: SearchDialog })))
const SettingsDialog = lazy(() => import('./Settings').then(({ SettingsDialog }) => ({ default: SettingsDialog })))

interface ScreenProps { title: string; onClose: () => void }

function ScreenStatus({ title, onClose, failed }: ScreenProps & { failed?: boolean }) {
  const { ref, present } = useModalFocus(onClose)
  useBack(present, onClose)
  return <>
    <div className="scrim" />
    <div className="dialog-wrap" inert={!present} onClick={onClose}>
      <div ref={ref} tabIndex={-1} className="dialog glass" role="dialog" aria-modal aria-label={title}
        onClick={(e) => e.stopPropagation()}>
        <div className="dialog-head">
          <h2>{title}</h2>
          <button data-modal-focus className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button>
        </div>
        <p role={failed ? 'alert' : 'status'}>{failed ? 'טעינת המסך נכשלה. אפשר לרענן את האפליקציה ולנסות שוב.' : 'טוענת את המסך…'}</p>
      </div>
    </div>
  </>
}

class DeferredScreen extends Component<ScreenProps & { children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }

  render() {
    const { title, onClose, children } = this.props
    if (this.state.failed) return <ScreenStatus title={title} onClose={onClose} failed />
    return <Suspense fallback={<ScreenStatus title={title} onClose={onClose} />}>{children}</Suspense>
  }
}

/** The Android app opens Settings once by itself, so the phone's permissions are asked up front. */
function firstRun(): boolean {
  try { return isNativeApp && !localStorage.getItem(SETUP_KEY) } catch { return false }
}

type Theme = 'dark' | 'light'

function useTheme(): [Theme, () => void] {
  const initial = (): Theme => {
    try {
      const saved = localStorage.getItem('bina.theme')
      if (saved === 'dark' || saved === 'light') return saved
    } catch { /* storage blocked */ }
    return matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  }
  const [theme, setTheme] = useState<Theme>(initial)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    const background = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()
    if (background) document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute('content', background))
  }, [theme])
  return [theme, () => setTheme((t) => {
    const next = t === 'dark' ? 'light' : 'dark'
    try { localStorage.setItem('bina.theme', next) } catch { /* fine */ }
    return next
  })]
}

const sheet = { type: 'spring', bounce: 0, duration: 0.35 } as const

function ago(ts: number | null, now: number): string {
  if (!ts) return ''
  const s = now / 1000 - ts
  if (s < 90) return 'עכשיו'
  if (s < 3600) return `לפני ${Math.round(s / 60)} דק׳`
  if (s < 86400) return `לפני ${Math.round(s / 3600)} שע׳`
  return new Date(ts * 1000).toLocaleDateString('he-IL')
}

/** Devices: who can talk to Bina, and a one-time QR to add another one. */
function DevicesDialog({ onClose }: { onClose: () => void }) {
  const [pairing, setPairing] = useState<Pairing | null>(null)
  const [qr, setQr] = useState<{ url: string; image: string } | null>(null)
  const [devices, setDevices] = useState<Device[]>([])
  const [now, setNow] = useState(() => Date.now())
  const [error, setError] = useState('')

  const loadDevices = useCallback(() => { api.devices().then(setDevices).catch((e) => setError(String(e.message ?? e))) }, [])
  const newCode = useCallback(() => {
    api.pairing().then(setPairing).catch((e) => setError(String(e.message ?? e)))
  }, [])
  useEffect(() => { loadDevices(); newCode() }, [loadDevices, newCode])
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [])
  useEffect(() => { const t = setInterval(loadDevices, 5000); return () => clearInterval(t) }, [loadDevices]) // a new phone shows up live
  const pairingUrl = pairing?.urls[0]
  useEffect(() => {
    if (!pairingUrl || !pairing?.lan) return
    let active = true
    void import('qrcode').then(({ default: qrCode }) => qrCode.toDataURL(pairingUrl, {
      margin: 1, width: 420, color: { dark: '#14100a', light: '#ffffff' },
    })).then((image) => {
      if (active) setQr({ url: pairingUrl, image })
    }).catch(() => { /* The manual code remains available. */ })
    return () => { active = false }
  }, [pairingUrl, pairing?.lan])

  useBack(true, onClose)
  const left = pairing ? Math.max(0, Math.round(pairing.expires_at - now / 1000)) : 0
  const expired = !!pairing && left === 0

  return (
    <>
      <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
      <div className="dialog-wrap" onClick={onClose}>
        <motion.div className="dialog glass" role="dialog" aria-modal aria-labelledby="dev-title" onClick={(e) => e.stopPropagation()}
          initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }} transition={sheet}>
          <div className="dialog-head">
            <h2 id="dev-title">מכשירים</h2>
            <button className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button>
          </div>
          <p>רק מכשירים שחוברו כאן יכולים לדבר עם בינה. לכל אחד מפתח משלו, ואפשר לנתק כל אחד בנפרד.</p>

          <div className="devices">
            {devices.map((d) => (
              <div key={d.id} className="device">
                <span className={`dot ${d.online ? 'ready' : ''}`} />
                <div className="device-info">
                  <div>{d.name}{d.current && <span className="tag">המכשיר הזה</span>}</div>
                  <div className="sub" dir="ltr">{d.last_ip ?? ''}{d.last_seen ? ` · ${ago(d.last_seen, now)}` : ''}</div>
                </div>
                {!d.current && (
                  <button className="icon-btn" aria-label={`ניתוק ${d.name}`} onClick={() => {
                    if (confirm(`לנתק את "${d.name}"? הוא יצטרך חיבור מחדש.`)) void api.removeDevice(d.id).then(loadDevices)
                  }}><IconTrash /></button>
                )}
              </div>
            ))}
          </div>

          <h3 className="dialog-h3"><IconPhone width={16} height={16} />חיבור מכשיר חדש</h3>
          {!pairing ? <p>{error || 'רגע…'}</p> : (
            <>
              {pairing.lan && qr && qr.url === pairingUrl && !expired ? (
                <>
                  <p>{pairing.home_network === false
                    ? 'בינה סגורה לרשת הביתית: מכשיר חדש מתחבר דרך Tailscale בלבד. מפעילים Tailscale בטלפון וסורקים את הקוד במצלמה.'
                    : 'הטלפון צריך להיות באותה רשת Wi-Fi. סרקו את הקוד במצלמה.'} הקוד עובד פעם אחת, ל-10 דקות.</p>
                  <div className="qr"><img src={qr.image} alt="QR לחיבור מכשיר" /></div>
                </>
              ) : !pairing.lan ? (
                <p>כרגע בינה מאזינה רק למחשב הזה. כדי לחבר טלפון מפעילים אותה עם <code>uv run bina up --lan</code>. בהפעלה הראשונה Windows ישאל אם לאפשר גישה ברשת: מאשרים רק "רשת פרטית".</p>
              ) : null}
              <div className="pair-code" dir="ltr">{pairing.code.replace(/(.{5})/, '$1-')}</div>
              <div className="url">{expired ? 'פג תוקף' : `בתוקף עוד ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`}{pairing.urls[0] ? ` · ${pairing.urls[0].replace(/#.*/, '')}` : ''}</div>
            </>
          )}
          <div className="btn-row">
            {expired && <button className="btn" onClick={newCode}>קוד חדש</button>}
            <button className="btn" onClick={onClose}>סגירה</button>
          </div>
        </motion.div>
      </div>
    </>
  )
}

/** Shown when this device isn't paired yet (or was removed): redeem a one-time code. */
function PairScreen({ onDone, rejected }: { onDone: () => void; rejected: boolean }) {
  const [code, setCode] = useState(auth.pendingCode ?? '')
  const [server, setServer] = useState(auth.server)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const needsServer = isNativeApp || !!auth.server

  const submit = useCallback(async (value: string) => {
    let c = value.trim()
    const link = c.match(/^(https?:\/\/[^/#]+)[^#]*#code=([\w-]+)/) // a whole pairing link was pasted
    if (link) { c = link[2]; if (needsServer) { auth.setServer(link[1]); setServer(link[1]) } }
    else if (needsServer) auth.setServer(server)
    if (!c) return
    setBusy(true); setError('')
    try { await auth.pair(c); onDone() } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }, [needsServer, server, onDone])

  // arrived from the QR: pair right away
  // oxlint-disable-next-line react/set-state-in-effect -- pairing from the QR link is an action on mount
  useEffect(() => { if (auth.pendingCode) void submit(auth.pendingCode) }, [submit])

  // opened on the computer Bina runs on: it connects by itself (the code is for other devices).
  // Not after this device was removed: then the user decides, with the button below.
  const here = auth.onThisComputer
  const [joining, setJoining] = useState(here && !rejected && !auth.pendingCode)
  const joinHere = useCallback(async () => {
    setJoining(true); setError('')
    try { await auth.pairThisComputer(); onDone() } catch (e) { setError(e instanceof Error ? e.message : String(e)); setJoining(false) }
  }, [onDone])
  const started = useRef(false) // once: a second run would add this computer twice
  // oxlint-disable-next-line react/set-state-in-effect -- connecting this computer is an action on mount
  useEffect(() => {
    if (here && !rejected && !auth.pendingCode && !started.current) { started.current = true; void joinHere() }
  }, [here, rejected, joinHere])

  if (joining) {
    return (
      <div className="pair-screen scene">
        <div className="dialog glass">
          <img className="mark" src="icon.svg" alt="" style={{ marginBottom: 14 }} aria-hidden />
          <h2>מתחברת למחשב הזה…</h2>
        </div>
      </div>
    )
  }

  return (
    <div className="pair-screen scene">
      <div className="dialog glass">
        <img className="mark" src="icon.svg" alt="" style={{ marginBottom: 14 }} aria-hidden />
        <h2>חיבור לבינה</h2>
        {rejected && <p>המכשיר הזה כבר לא מחובר.</p>}
        {here ? (<>
          <p>זה המחשב שבינה רצה עליו, אז הוא מתחבר בלי קוד.</p>
          <div className="btn-row" style={{ marginBottom: 18 }}>
            <button className="btn primary" onClick={() => void joinHere()}>לחבר את המחשב הזה</button>
          </div>
        </>) : (
          <p>מכשיר חדש מתחבר עם קוד חד-פעמי. איפה הקוד: בטלפון או במחשב שכבר מחוברים לבינה, בתפריט ← <b>מכשירים</b>. שם מופיע קוד (וגם QR לסריקה מהטלפון). מקלידים אותו כאן.</p>
        )}
        {needsServer && (<>
          <label className="field-label" htmlFor="srv">כתובת המחשב</label>
          <input id="srv" className="field" value={server} onChange={(e) => setServer(e.target.value)} placeholder="http://192.168.1.10:8420" inputMode="url"
            autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        </>)}
        <label className="field-label" htmlFor="code">קוד חיבור</label>
        <input id="code" className="field" value={code} onChange={(e) => setCode(e.target.value)} placeholder="ABCDE-FGHJK"
          autoCapitalize="characters" autoCorrect="off" spellCheck={false} enterKeyHint="go"
          onKeyDown={(e) => { if (e.key === 'Enter') void submit(code) }} />
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="btn-row">
          <button className="btn primary" disabled={busy} onClick={() => void submit(code)}>{busy ? 'מתחברת…' : 'התחברות'}</button>
        </div>
      </div>
    </div>
  )
}

/** The keyboard and the mouse on a computer: Ctrl+K searches, Ctrl+N starts a new conversation,
 *  and a file dragged over any part of the window can be dropped to send it. */
function Desk({ onSearch }: { onSearch: () => void }) {
  const { open } = useBina()
  const [dragging, setDragging] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return
      const k = e.key.toLowerCase()
      if (k === 'k' || k === 'ל') { e.preventDefault(); onSearch() } // ל: the same key on a Hebrew layout
      else if (k === 'n' || k === 'מ') {
        e.preventDefault()
        void open(null)
        setTimeout(() => document.getElementById('composer-input')?.focus(), 50)
      }
    }
    let depth = 0 // dragenter/leave fire for every child: count them, so the overlay doesn't flicker
    const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files')
    const enter = (e: DragEvent) => { if (hasFiles(e)) { depth++; setDragging(true) } }
    const leave = (e: DragEvent) => { if (hasFiles(e) && --depth <= 0) { depth = 0; setDragging(false) } }
    const over = (e: DragEvent) => { if (hasFiles(e)) e.preventDefault() }
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth = 0
      setDragging(false)
      if (e.dataTransfer?.files.length) emit('bina:files', Array.from(e.dataTransfer.files))
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragleave', leave)
    window.addEventListener('dragover', over)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('dragover', over)
      window.removeEventListener('drop', drop)
    }
  }, [open, onSearch])
  return (
    <AnimatePresence>
      {dragging && (
        <motion.div className="drop-zone" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}>
          <div className="drop-card glass">לשחרר כאן, והקבצים יישלחו לבינה</div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

const isTasksHash = (hash: string) => hash === '#tasks' || hash.startsWith('#tasks?')

function targetFromHash(hash: string): TaskTarget | null {
  if (!hash.startsWith('#tasks?')) return null
  const query = new URLSearchParams(hash.slice('#tasks?'.length))
  return taskTarget('run', query.get('run')) ?? taskTarget('reminder', query.get('reminder'))
}

interface TaskSession { key: number; prompt: string; conversationId?: string; brief?: TaskBrief }

function TaskWorkspace({ session, onClose }: { session: TaskSession; onClose: () => void }) {
  const { state, open } = useBina()
  const [previous] = useState(() => {
    const current = state.conversations.find((item) => item.id === state.currentId)
    return current && !isTaskChat(current.title) ? current.id : null
  })
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  useBack(true, onClose)
  useLayoutEffect(() => {
    let active = true
    void open(session.conversationId ?? null).then((ok) => { if (active) setStatus(ok ? 'ready' : 'failed') })
    return () => { active = false; void open(previous) }
  }, [open, previous, session.conversationId])

  return <div className="task-chat-surface scene">
    {status === 'ready'
      ? <Chat taskMode taskBrief={session.brief} initialText={session.prompt} initialConversationId={session.conversationId} onClose={onClose} />
      : <section className="task-chat-placeholder glass">
        <h1>שיחת משימה</h1>
        <p role={status === 'failed' ? 'alert' : 'status'}>
          {status === 'failed' ? 'שיחת המשימה לא נפתחה.' : 'פותחת שיחת משימה…'}
        </p>
        <button className="btn" type="button" onClick={onClose}>למשימות</button>
      </section>}
  </div>
}

export default function App() {
  const [theme, toggleTheme] = useTheme()
  const [paired, setPaired] = useState(() => !!auth.token && !auth.pendingCode)
  const [rejected, setRejected] = useState(false)
  const [drawer, setDrawer] = useState(false)
  useBack(drawer, () => setDrawer(false))
  const [devices, setDevices] = useState(false)
  const [settings, setSettings] = useState<false | 'open' | 'welcome' | 'memory'>(() => (firstRun() ? 'welcome' : false))

  // Forget this device's token only when the core confirms it's gone (removed in Devices), never
  // on one stray 401: a network hiccup or a restart must not log the owner out.
  const onUnauthorized = useCallback(() => {
    api.me().catch((e) => {
      if (!(e instanceof Unauthorized)) return
      auth.forget(); setRejected(true); setPaired(false)
      void clearLocalReminders().catch(() => {})
    })
  }, [])

  const [search, setSearch] = useState(false)
  const [live, setLive] = useState(false) // the laptop camera, live (LiveCam.tsx)
  useEffect(() => listen('bina:live', () => { setDrawer(false); setLive(true) }), [])
  const [inbox, setInbox] = useState(false)  // Bina's own screen; a push about her own work opens it
  useEffect(() => listen('bina:inbox', () => { setDrawer(false); setInbox(true) }), [])
  // the control room: from the sidebar, or the "חדר הבקרה" shortcut (#control)
  const [control, setControl] = useState(() => location.hash === '#control')
  const [tasks, setTasks] = useState(() => isTasksHash(location.hash))
  const [taskFocus, setTaskFocus] = useState(() => targetFromHash(location.hash))
  const [taskSession, setTaskSession] = useState<TaskSession | null>(null)
  const nextTaskSession = useRef(0)
  const closeTaskChat = useCallback(() => setTaskSession(null), [])
  const focusTasks = useCallback((target: TaskTarget | null) => {
    setSearch(false); setDevices(false); setTaskFocus(target); setTaskSession(null)
    setDrawer(false); setSettings(false); setInbox(false); setControl(false); setTasks(true)
  }, [])
  const openTasks = useCallback(() => focusTasks(null), [focusTasks])
  const openTaskChat = useCallback((prompt: string, conversationId?: string, brief?: TaskBrief) => {
    setTaskSession({ key: ++nextTaskSession.current, prompt, conversationId, brief })
  }, [])
  const openTaskFromOutside = useCallback((id: string) => {
    openTasks()
    openTaskChat('', id)
  }, [openTasks, openTaskChat])
  useEffect(() => listen('bina:task-chat', openTaskFromOutside), [openTaskFromOutside])
  const closeTasks = useCallback(() => {
    setTasks(false); setTaskFocus(null); setTaskSession(null)
    if (isTasksHash(location.hash) || location.hash === '#control') {
      history.replaceState(null, '', location.pathname + location.search)
    }
  }, [])
  useEffect(() => listen('bina:tasks', focusTasks), [focusTasks])
  useEffect(() => {
    const onHash = () => {
      if (location.hash === '#control') { setTasks(false); setTaskSession(null); setControl(true) }
      if (isTasksHash(location.hash)) focusTasks(targetFromHash(location.hash))
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [focusTasks])
  const closeControl = useCallback(() => {
    setControl(false)
    if (location.hash === '#control') history.replaceState(null, '', location.pathname + location.search)
  }, [])

  if (!paired) return <PairScreen rejected={rejected} onDone={() => { setRejected(false); setPaired(true) }} />

  return (
    <BinaProvider onUnauthorized={onUnauthorized}>
      <AlertBanner onTasks={openTasks} />
      {live && <LiveCam onClose={() => setLive(false)} />}
      {control ? <DeferredScreen title="חדר הבקרה" onClose={closeControl}>
        <ControlRoom onClose={closeControl} onTasks={openTasks} onTaskChat={openTaskFromOutside} />
      </DeferredScreen> : (<>
        <div className="app scene" hidden={tasks} inert={tasks}>
          <Sidebar onPair={() => setDevices(true)} onSettings={() => setSettings('open')} onInbox={() => setInbox(true)} theme={theme} onTheme={toggleTheme}
            onTasks={openTasks} onSearch={() => setSearch(true)} onControl={() => setControl(true)} />
          <Chat onMenu={() => setDrawer(true)} onTasks={openTasks} />
        </div>
        {!tasks && <Desk onSearch={() => setSearch(true)} />}
        {tasks && <div className="task-surface">
          <div className="task-board" hidden={!!taskSession} inert={!!taskSession}>
            <Tasks target={taskFocus} onClose={closeTasks} onAsk={openTaskChat} />
          </div>
          {taskSession && <TaskWorkspace key={taskSession.key} session={taskSession} onClose={closeTaskChat} />}
        </div>}
      </>)}
      <AnimatePresence>
        {search && <DeferredScreen key="search" title="חיפוש" onClose={() => setSearch(false)}>
          <SearchDialog onClose={() => setSearch(false)} onMemory={() => setSettings('memory')} />
        </DeferredScreen>}
      </AnimatePresence>
      <AnimatePresence>
        {drawer && (<>
          <motion.div key="scrim" className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setDrawer(false)} />
          <motion.div key="drawer" className="drawer" initial={{ x: '100%' }} animate={{ x: 0 }} exit={{ x: '100%' }} transition={sheet}
            drag="x" dragConstraints={{ left: 0, right: 0 }} dragElastic={{ left: 0, right: 0.6 }}
            onDragEnd={(_, i) => { if (i.offset.x > 80 || i.velocity.x > 400) setDrawer(false) }}>
            <Sidebar compact onPick={() => setDrawer(false)} onPair={() => { setDrawer(false); setDevices(true) }}
              onSettings={() => { setDrawer(false); setSettings('open') }} onInbox={() => { setDrawer(false); setInbox(true) }}
              onTasks={openTasks}
              theme={theme} onTheme={toggleTheme}
              onSearch={() => { setDrawer(false); setSearch(true) }} onControl={() => { setDrawer(false); setControl(true) }} />
          </motion.div>
        </>)}
        {devices && <DevicesDialog key="devices" onClose={() => setDevices(false)} />}
        {inbox && <DeferredScreen key="inbox" title="תוצאות משימות" onClose={() => setInbox(false)}>
          <InboxDialog onClose={() => setInbox(false)} onChat={openTaskFromOutside} />
        </DeferredScreen>}
        {settings && <DeferredScreen key="settings" title="הגדרות" onClose={() => setSettings(false)}>
          <SettingsDialog welcome={settings === 'welcome'} focus={settings === 'memory' ? 'memory' : undefined}
            onDevices={() => { setSettings(false); setDevices(true) }}
            theme={theme} onTheme={toggleTheme}
            onClose={() => setSettings(false)} />
        </DeferredScreen>}
      </AnimatePresence>
    </BinaProvider>
  )
}
