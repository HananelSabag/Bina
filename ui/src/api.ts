// Talking to the core: pairing, REST calls and the WebSocket connection.
//
// A device pairs once by redeeming a one-time code (from the QR, or `uv run bina pair`) for its
// own token, kept in this browser. The UI is normally served by the core itself (same origin).
// The Android app (Capacitor) loads the UI from inside the APK instead, so it also stores the
// core's address.

import { registerPlugin } from '@capacitor/core'
import type {
  BinaInbox, CalendarDay, CalendarEvent, ClientEvent, Contact, ControlBrain, ControlCall, ControlEmbeddings, ControlEvals, ControlGpu, ControlSecurity, ControlStep, ControlTask, ControlTool, Conversation,
  ConversationSummary, Device, FileInfo, MadeFile, Memory, MemorySuggestion, Note, Pairing, Reminder, SearchResults,
  ServerEvent, Status, SystemInfo, ToolRun,
} from './protocol'

/** The app's own plugin for opening other apps (OutsidePlugin.java). */
export const Outside = registerPlugin<{
  whatsapp(o: { url: string }): Promise<void>
  open(o: { url?: string; package?: string }): Promise<void>
  run(o: { action: Record<string, unknown> }): Promise<void>
  /** Is the phone on a network, and is a VPN (Tailscale) up? (an APK from before 2.12 doesn't have it) */
  network(): Promise<{ online: boolean; vpn: boolean; wifi: boolean }>
}>('Outside')

/** True inside the Android app (Capacitor), where the UI is bundled and the core is elsewhere. */
export const isNativeApp = !!(globalThis as { Capacitor?: { isNativePlatform?: () => boolean } }).Capacitor?.isNativePlatform?.()

const TOKEN_KEY = 'bina.token'
const SERVER_KEY = 'bina.server'
const CODE_KEY = 'bina.pending-code'

function read(key: string): string | null {
  try { return localStorage.getItem(key) } catch { return null }
}
function write(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch { /* private mode */ }
}

/** `#code=<one-time code>` in the address bar (from the QR) starts pairing; it's removed right away. */
export function takePairingFromUrl(): void {
  const hash = new URLSearchParams(location.hash.slice(1))
  const code = hash.get('code')
  if (!code) return
  write(CODE_KEY, code)
  history.replaceState(null, '', location.pathname + location.search)
}

/** A readable name for this device, shown in the devices list ("Android · Chrome"). */
export function deviceName(): string {
  const ua = navigator.userAgent
  const os = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iPhone' : /Windows/.test(ua) ? 'Windows'
    : /Mac OS/.test(ua) ? 'Mac' : /Linux/.test(ua) ? 'Linux' : 'device'
  const app = isNativeApp ? 'Bina app' : /Edg\//.test(ua) ? 'Edge' : /Chrome\//.test(ua) ? 'Chrome' : /Firefox\//.test(ua) ? 'Firefox'
    : /Safari\//.test(ua) ? 'Safari' : 'browser'
  return `${os} · ${app}`
}

export const auth = {
  get token() { return read(TOKEN_KEY) },
  get server() { return read(SERVER_KEY) ?? '' },
  get pendingCode() { return read(CODE_KEY) },
  setServer(server: string) { write(SERVER_KEY, server.trim().replace(/\/$/, '') || null) },
  forget() { write(TOKEN_KEY, null) },

  /** Redeem a one-time code for this device's own token. */
  async pair(code: string): Promise<void> {
    write(CODE_KEY, null)
    const res = await fetch(`${auth.server}/api/pair`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, name: deviceName() }),
    })
    const body = await res.json().catch(() => null)
    if (!res.ok) throw new Error(body?.detail ?? `HTTP ${res.status}`)
    write(TOKEN_KEY, body.token)
  },

  /** The app opened on the computer Bina runs on (the Windows app, a browser at 127.0.0.1): no code. */
  get onThisComputer() {
    return !isNativeApp && !auth.server && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
  },
  async pairThisComputer(): Promise<void> {
    const res = await fetch('/api/pair/this-computer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: `${deviceName()} · המחשב הזה` }),
    })
    const body = await res.json().catch(() => null)
    if (!res.ok) throw new Error(body?.detail ?? `HTTP ${res.status}`)
    write(TOKEN_KEY, body.token)
  },
}

export class Unauthorized extends Error {}

/** A tool the app runs directly, with no conversation (core/bina/direct.py, 30.11). */
export interface ToolEntry {
  name: string
  title: string
  group: string
  mode: 'none' | 'text' | 'model'
  field: string
  hint: string
  label: string
  level: 'read' | 'write' | 'external'
  off?: boolean // switched off in the control room
  max?: number // how long its text may be (0: no limit of its own)
  setup?: { say: string; fix: string } | null // can't work yet (the mail isn't connected), and where to set it up
}

/** The core said no, in words for the owner (`message`), with where to put it right. */
export class Refusal extends Error {
  fix: string
  detail: string
  status: number
  constructor(message: string, fix = '', detail = '', status = 0) {
    super(message)
    this.fix = fix
    this.detail = detail
    this.status = status
  }
}
/** The computer didn't answer at all. */
export class Offline extends Error {}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${auth.server}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token ?? ''}`, ...init.headers },
  }).catch(() => { throw new Offline('אין חיבור למחשב') })
  if (res.status === 401) throw new Unauthorized()
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail as string | { message: string; detail: string; fix: string } | undefined
    if (detail && typeof detail === 'object' && 'message' in detail) throw new Refusal(detail.message, detail.fix, detail.detail, res.status)
    if (typeof detail === 'string') throw new Refusal(detail, '', '', res.status)
    if (res.status >= 502 && res.status <= 504) throw new Offline('אין חיבור למחשב') // something between us answered for it
    throw new Refusal('משהו השתבש במחשב. אפשר לנסות שוב.', 'retry', `HTTP ${res.status}`, res.status)
  }
  return res.json() as Promise<T>
}

/** A core from before 2.12 (not restarted yet) has no /api/runs. */
async function runCall(path: string, init?: RequestInit): Promise<ToolRun> {
  try {
    return await call<ToolRun>(path, init)
  } catch (e) {
    if (e instanceof Refusal && (e.status === 405 || (e.status === 404 && e.message === 'Not Found'))) {
      throw new Refusal('בינה במחשב עוד בגרסה הקודמת. צריך להפעיל אותה מחדש.', '', '', e.status)
    }
    throw e
  }
}

export const api = {
  me: () => call<{ id: string; name: string }>('/api/me'),
  status: () => call<Status>('/api/status'),
  conversations: () => call<ConversationSummary[]>('/api/conversations'),
  conversation: (id: string) => call<Conversation>(`/api/conversations/${id}`),
  rename: (id: string, title: string) => call(`/api/conversations/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  remove: (id: string) => call(`/api/conversations/${id}`, { method: 'DELETE' }),
  load: (profile: string) => call(`/api/models/${profile}/load`, { method: 'POST' }),
  gameMode: (on: boolean) => call('/api/game-mode', { method: 'POST', body: JSON.stringify({ on }) }),
  pairing: () => call<Pairing>('/api/pairing', { method: 'POST' }),
  devices: () => call<Device[]>('/api/devices'),
  removeDevice: (id: string) => call(`/api/devices/${id}`, { method: 'DELETE' }),
  reminders: () => call<Reminder[]>('/api/reminders'),
  /** A reminder the user sets up themselves (a routine): saved at once, no model, no card. */
  addReminder: (body: { text: string; when: string; repeat?: string; days?: string[]; every?: number;
    hours_between?: string; until_done?: number; alarm?: boolean }) =>
    call<Reminder>('/api/reminders', { method: 'POST', body: JSON.stringify(body) }),
  /** "בוצע": it, and its "until I do it" follow-ups, stop. */
  reminderDone: (id: number) => call<{ changed: number[] }>(`/api/reminders/${id}/done`, { method: 'POST' }),
  reminderSnooze: (id: number, minutes = 10) =>
    call<Reminder>(`/api/reminders/${id}/snooze`, { method: 'POST', body: JSON.stringify({ minutes }) }),
  updateReminder: (id: number, change: { text?: string; when?: string }) =>
    call<Reminder>(`/api/reminders/${id}`, { method: 'PATCH', body: JSON.stringify(change) }),
  localReminderSupport: () => call<{ enabled: boolean }>('/api/reminders/local'),
  reportLocalReminders: (scheduled: { id: number; due_at: number }[]) =>
    call('/api/reminders/local', { method: 'PUT', body: JSON.stringify({ scheduled }) }),
  cancelReminder: (id: number) => call<Reminder>(`/api/reminders/${id}`, { method: 'DELETE' }),
  notes: () => call<Note[]>('/api/notes'),
  editNote: (id: number, text: string, title: string) =>
    call<Note>(`/api/notes/${id}`, { method: 'PATCH', body: JSON.stringify({ text, title }) }),
  deleteNote: (id: number) => call(`/api/notes/${id}`, { method: 'DELETE' }),
  profile: () => call<{ text: string; limit: number }>('/api/profile'),
  saveProfile: (text: string) => call<{ text: string; limit: number }>('/api/profile', { method: 'PUT', body: JSON.stringify({ text }) }),
  settings: () => call<{ camera: boolean; mail: string }>('/api/settings'),
  setMail: (address: string, password: string) =>
    call<{ camera: boolean; mail: string }>('/api/settings/mail', { method: 'PUT', body: JSON.stringify({ address, password }) }),
  setCameraCode: (code: string) => call<{ camera: boolean; mail: string }>('/api/settings/camera-code', { method: 'PUT', body: JSON.stringify({ code }) }),
  memories: () => call<Memory[]>('/api/memories'),
  editMemory: (id: number, text: string) => call<Memory>(`/api/memories/${id}`, { method: 'PATCH', body: JSON.stringify({ text }) }),
  deleteMemory: (id: number) => call(`/api/memories/${id}`, { method: 'DELETE' }),
  memorySuggestions: () => call<MemorySuggestion[]>('/api/memory-suggestions'),
  system: () => call<SystemInfo>('/api/system'),
  calendarDay: (day: string) => call<CalendarDay>(`/api/calendar?day=${encodeURIComponent(day)}`),
  shareCalendar: (calendar: string, events: CalendarEvent[]) =>
    call<{ ok: boolean; events: number }>('/api/calendar', { method: 'POST', body: JSON.stringify({ calendar, events }) }),
  forgetCalendar: () => call('/api/calendar', { method: 'DELETE' }),
  search: (q: string) => call<SearchResults>(`/api/search?q=${encodeURIComponent(q)}`),
  decideSuggestion: (id: number, accept: boolean, text?: string) =>
    call<{ pending: number }>(`/api/memory-suggestions/${id}`, { method: 'POST', body: JSON.stringify({ accept, ...(text ? { text } : {}) }) }),

  /** Send a file to the computer (saved in Bina's inbox). XHR rather than fetch: it reports upload progress. */
  upload(file: File, onProgress: (fraction: number) => void): { done: Promise<FileInfo>; abort: () => void } {
    const xhr = new XMLHttpRequest()
    const done = new Promise<FileInfo>((resolve, reject) => {
      xhr.open('POST', `${auth.server}/api/files?name=${encodeURIComponent(file.name || 'file')}`)
      xhr.setRequestHeader('Authorization', `Bearer ${auth.token ?? ''}`)
      xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream')
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total) }
      xhr.onload = () => {
        if (xhr.status === 401) { reject(new Unauthorized()); return }
        let body: { detail?: string } & Partial<FileInfo> = {}
        try { body = JSON.parse(xhr.responseText) } catch { /* not JSON */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as FileInfo)
        else reject(new Error(body.detail ?? `HTTP ${xhr.status}`))
      }
      xhr.onerror = () => reject(new Error('אין חיבור למחשב'))
      xhr.onabort = () => reject(new Error('בוטל'))
      xhr.send(file)
    })
    return { done, abort: () => xhr.abort() }
  },

  /** The file's bytes as a local URL, for thumbnails (an <img> can't send the device token). */
  async fileUrl(id: string): Promise<string> {
    const res = await fetch(`${auth.server}/api/files/${id}`, { headers: { Authorization: `Bearer ${auth.token ?? ''}` } })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return URL.createObjectURL(await res.blob())
  },

  /** Push (core/bina/push.py): this phone's Firebase token, and whether the core can push. */
  pushToken: (token: string) => call<{ enabled: boolean }>('/api/push/token', { method: 'POST', body: JSON.stringify({ token }) }),
  pushState: () => call<{ enabled: boolean; phones: string[] }>('/api/push'),

  inbox: () => call<BinaInbox>('/api/bina'),
  setAllowed: (id: number, allowed: string[]) =>
    call<BinaInbox>(`/api/bina/planned/${id}/allowed`, { method: 'PUT', body: JSON.stringify({ allowed }) }),
  tools: () => call<ToolEntry[]>('/api/tools?all=1'),
  runs: (tool = '', limit = 40) => call<ToolRun[]>(`/api/runs?limit=${limit}${tool ? `&tool=${encodeURIComponent(tool)}` : ''}`),
  run: (id: string) => runCall(`/api/runs/${id}`),
  /** Start a tool: his own words, or the exact arguments he chose (a form, one result of another run). */
  startRun: (tool: string, o: { text?: string; args?: Record<string, unknown>; fresh?: boolean; parent?: string }) =>
    runCall('/api/runs', { method: 'POST', body: JSON.stringify({ tool, ...o }) }),
  confirmRun: (id: string, code = '') => runCall(`/api/runs/${id}/confirm`, { method: 'POST', body: JSON.stringify({ code }) }),
  cancelRun: (id: string) => runCall(`/api/runs/${id}/cancel`, { method: 'POST' }),
  seenRun: (id: string) => runCall(`/api/runs/${id}/seen`, { method: 'POST' }),
  deleteRun: (id: string) => call(`/api/runs/${id}`, { method: 'DELETE' }),
  clearRuns: () => call('/api/runs', { method: 'DELETE' }),
  contacts: () => call<Contact[]>('/api/contacts'),
  addContact: (name: string, phone: string) =>
    call<Contact[]>('/api/contacts', { method: 'POST', body: JSON.stringify({ name, phone }) }),
  editContact: (id: number, name: string, phone: string) =>
    call<Contact[]>(`/api/contacts/${id}`, { method: 'PATCH', body: JSON.stringify({ name, phone }) }),
  deleteContact: (id: number) => call<Contact[]>(`/api/contacts/${id}`, { method: 'DELETE' }),

  /** The control room (block D). */
  control: {
    brain: () => call<ControlBrain>('/api/control/brain'),
    activity: (days = 1) => call<ControlStep[]>(`/api/control/activity?days=${days}`),
    tools: () => call<ControlTool[]>('/api/control/tools'),
    setTool: (name: string, enabled: boolean) =>
      call<ControlTool[]>(`/api/control/tools/${name}`, { method: 'PUT', body: JSON.stringify({ enabled }) }),
    made: () => call<MadeFile[]>('/api/control/made'),
    security: () => call<ControlSecurity>('/api/control/security'),
    setNetwork: (home_network: boolean) =>
      call<ControlSecurity>('/api/control/network', { method: 'PUT', body: JSON.stringify({ home_network }) }),
    evals: () => call<ControlEvals>('/api/control/evals'),
    runEvals: () => call<{ runner: ControlEvals['runner'] }>('/api/control/evals/run', { method: 'POST' }),
    calls: (limit = 40) => call<ControlCall[]>(`/api/control/calls?limit=${limit}`),
    tasks: () => call<ControlTask[]>('/api/control/tasks'),
    embeddings: () => call<ControlEmbeddings>('/api/control/embeddings'),
    gpu: () => call<ControlGpu>('/api/control/gpu'),
    setGames: (games: string[]) => call<ControlGpu>('/api/control/games', { method: 'PUT', body: JSON.stringify({ games }) }),
    downloadEmbeddings: () => call<ControlEmbeddings>('/api/control/embeddings/download', { method: 'POST' }),
    addTask: (t: { title: string; instructions: string; when: string; repeat: string; days?: string[]; every?: number;
      hours_between?: string; may_use?: string[] }) =>
      call<ControlTask[]>('/api/control/tasks', { method: 'POST', body: JSON.stringify(t) }),
    runTask: (id: number) => call<{ started: number }>(`/api/control/tasks/${id}/run`, { method: 'POST' }),
  },

  /** Where a page Bina made opens: a single-use address (an iframe can't send the device token),
   *  served with its own policy that boxes it in (core/bina/tools/pages.py). */
  async pageUrl(id: string): Promise<string> {
    const { url } = await call<{ url: string }>(`/api/files/${id}/page-link`, { method: 'POST' })
    return `${auth.server}${url}`
  },

  /** Open a link outside the app (WhatsApp, the browser). In the Android app the system hands it to
   *  the right app (wa.me → WhatsApp); in a browser, a new tab. */
  /** A link in another app. In the Android app WhatsApp opens on the chat with the text (26.11: a wa.me link
   *  went through the browser first), anything else in the app that handles it. */
  openOutside(url: string): void {
    if (!isNativeApp) { window.open(url, '_blank', 'noopener'); return }
    const opening = url.startsWith('https://wa.me/') ? Outside.whatsapp({ url }) : Outside.open({ url })
    opening.catch(() => window.location.assign(url))
  },

  /** Save a file from the computer on this device. In the Android app the link opens in the phone's
   *  browser, which downloads it into Downloads; in a browser, a plain download. */
  async download(id: string): Promise<void> {
    const { url } = await call<{ url: string }>(`/api/files/${id}/link`, { method: 'POST' })
    const full = `${auth.server || location.origin}${url}`
    if (isNativeApp) { window.location.assign(full); return }
    const a = document.createElement('a')
    a.href = full
    a.download = ''
    document.body.appendChild(a)
    a.click()
    a.remove()
  },
}

export type ConnectionState = 'connecting' | 'open' | 'closed' | 'unauthorized'

/** One WebSocket that reconnects by itself (backoff up to 10s) and re-sends the hello. */
export class Socket {
  private ws: WebSocket | null = null
  private retry = 0
  private timer: number | undefined
  private beat: number | undefined
  private probe: number | undefined
  private lastHeard = 0 // when anything last came from the core
  private stopped = false
  private onEvent: (e: ServerEvent) => void
  private onState: (s: ConnectionState) => void

  constructor(onEvent: (e: ServerEvent) => void, onState: (s: ConnectionState) => void) {
    this.onEvent = onEvent
    this.onState = onState
  }

  // 20.11: on the phone, an answer that took a while froze the app until it was closed for good.
  // In the background Android pauses the app, and the connection can die without a close event:
  // back in front, the socket still says "open" and nothing ever arrives. So: a heartbeat while in
  // front, and the moment the app is back (or the network is), a quick ping; no answer, reconnect.
  private wake = () => { this.tell(); if (document.visibilityState === 'visible') this.check() }

  // Whether Bina is on screen here: the core pushes a finished answer to the phone only when she
  // isn't on screen anywhere (core/bina/push.py). Said on every change, and again on (re)connect.
  private told: boolean | null = null
  private tell(force = false): void {
    // focus tells a desktop window behind others apart; in the phone app (a WebView, where hasFocus
    // isn't reliable) on screen is enough
    const looking = document.visibilityState === 'visible' && (isNativeApp || document.hasFocus())
    if ((force || looking !== this.told) && this.send({ type: 'presence', looking, native: isNativeApp })) this.told = looking
  }

  start(): void {
    this.stopped = false
    document.addEventListener('visibilitychange', this.wake)
    window.addEventListener('online', this.wake)
    window.addEventListener('focus', this.wake)
    window.addEventListener('blur', this.wake)
    this.open()
  }

  stop(): void {
    this.stopped = true
    document.removeEventListener('visibilitychange', this.wake)
    window.removeEventListener('online', this.wake)
    window.removeEventListener('focus', this.wake)
    window.removeEventListener('blur', this.wake)
    clearTimeout(this.timer)
    clearTimeout(this.probe)
    clearInterval(this.beat)
    this.ws?.close()
  }

  send(e: ClientEvent): boolean {
    if (this.ws?.readyState !== WebSocket.OPEN) return false
    this.ws.send(JSON.stringify(e))
    return true
  }

  /** The owner asked: now, not after the back-off. */
  retryNow(): void { if (!this.stopped) this.reconnect() }

  /** Is the connection really alive? Ping, and reconnect at once if nothing comes back soon. */
  private check(): void {
    if (this.stopped) return
    const ws = this.ws
    if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) { this.reconnect(); return }
    if (ws.readyState !== WebSocket.OPEN) return // connecting: it will say
    const asked = Date.now()
    try { ws.send('{"type":"ping"}') } catch { this.reconnect(); return }
    clearTimeout(this.probe)
    this.probe = window.setTimeout(() => { if (this.ws === ws && this.lastHeard < asked) this.reconnect() }, 3500)
  }

  /** Drop this connection (dead or not) and open a new one now, not after a back-off. */
  private reconnect(): void {
    const old = this.ws
    this.ws = null // its close event is ignored: the new socket is the one that counts
    old?.close()
    clearTimeout(this.timer)
    clearInterval(this.beat)
    this.retry = 0
    this.open()
  }

  private open(): void {
    const base = auth.server || location.origin
    const url = base.replace(/^http/, 'ws') + '/ws'
    this.onState('connecting')
    const ws = new WebSocket(url)
    this.ws = ws
    ws.onopen = () => {
      if (this.ws !== ws || this.stopped) return
      ws.send(JSON.stringify({ type: 'hello', token: auth.token ?? '' }))
      clearInterval(this.beat)
      // while in front: a ping every 20 s, and a connection silent for 45 s is a dead one
      this.beat = window.setInterval(() => {
        if (this.ws !== ws || document.visibilityState !== 'visible') return
        if (Date.now() - this.lastHeard > 45_000) this.reconnect()
        else if (ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}')
      }, 20_000)
    }
    ws.onmessage = (m) => {
      if (this.ws !== ws || this.stopped) return
      this.lastHeard = Date.now()
      const e = JSON.parse(m.data) as ServerEvent
      if (e.type === 'ready') { this.retry = 0; this.tell(true); this.onState('open') }
      this.onEvent(e)
    }
    ws.onclose = (c) => {
      if (this.ws !== ws || this.stopped) return
      clearInterval(this.beat)
      if (c.code === 4401) { this.onState('unauthorized'); return }
      this.onState('closed')
      const delay = Math.min(10_000, 500 * 2 ** this.retry++)
      this.timer = window.setTimeout(() => this.open(), delay)
    }
  }
}
