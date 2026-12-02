// App state: one reducer fed by WebSocket events and REST results, exposed through a context.
// Every device sees the same truth because the core broadcasts every event to every client.

import { useCallback, useEffect, useMemo, useReducer, useRef, type ReactNode } from 'react'
import { api, type ConnectionState, isNativeApp, Outside, Socket, Unauthorized } from './api'
import { notifyApproval, startReminderActions, syncReminders } from './notify'
import { emit, listen } from './bus'
import { startPush } from './push'
import { speak } from './speak'
import { type Bina, type SendResult, Ctx } from './context'
import type { Approval, Conversation, ConversationSummary, Message, ModelStatus, Profile, Reminder, ServerEvent, ToolRun } from './protocol'
import { isTaskChat } from './taskChat'

export interface Draft {
  content: string
  reasoning: string
  progress?: { done: number; total: number } // the model reading the conversation, before it writes
  writing?: { title: string; chars: number } // a tool call being written (its arguments aren't shown)
}

export interface State {
  connection: ConnectionState
  model: ModelStatus | null
  profiles: Profile[]
  defaultProfile: string
  conversations: ConversationSummary[]
  currentId: string | null
  navigation: 'idle' | 'opening' | 'failed'
  chatReceipts: boolean
  messages: Message[]
  drafts: Record<string, Draft> // conversation_id -> answer being streamed
  errors: Record<string, string> // conversation_id ('' = global) -> last error
  pendingRef: string | null // a new conversation was started here; its id arrives with this ref
  approvals: Record<string, Approval> // waiting for the user, in any conversation
  alerts: Reminder[] // reminders that went off and nobody has dismissed yet
  suggestions: number | null // memory suggestions waiting for the user (Settings → memory); null until 'ready'
  reminderTick: number // goes up on every reminder event: lists of reminders reload on it
  runs: Record<string, ToolRun> // tools run from the app: what's open, and what this device has looked at
  runsTick: number // goes up when a run ends or is deleted: the history reloads on it
}

type Action =
  | { type: 'connection'; state: ConnectionState }
  | { type: 'event'; event: ServerEvent }
  | { type: 'profiles'; profiles: Profile[]; defaultProfile: string }
  | { type: 'conversations'; list: ConversationSummary[] }
  | { type: 'open' | 'restore'; id: string | null; title?: string; messages: Message[]; draft?: Draft | null; approval?: Approval | null }
  | { type: 'openStarted' }
  | { type: 'openFailed' }
  | { type: 'pendingNew'; ref: string }
  | { type: 'unconfirmedNew'; ref: string }
  | { type: 'clearError'; id: string }
  | { type: 'run'; run: ToolRun }
  | { type: 'runSeen'; id: string }

const initial: State = {
  connection: 'connecting', model: null, profiles: [], defaultProfile: 'smart', conversations: [],
  currentId: null, navigation: 'idle', chatReceipts: false, messages: [], drafts: {}, errors: {}, pendingRef: null,
  approvals: {}, alerts: [], suggestions: null, reminderTick: 0, runs: {}, runsTick: 0,
}

/** Keep the fuller, newer copy: a late event or a short list row never takes away what's on screen. */
function putRun(runs: Record<string, ToolRun>, r: ToolRun): Record<string, ToolRun> {
  const had = runs[r.id]
  if (had && (had.updated_at > r.updated_at || (had.updated_at === r.updated_at && r.brief && !had.brief))) return runs
  return { ...runs, [r.id]: r }
}

/** The core's list of what's open: anything here that it doesn't list any more has been read or dropped elsewhere. */
function syncRuns(runs: Record<string, ToolRun>, open: ToolRun[]): Record<string, ToolRun> {
  const listed = new Set(open.map((r) => r.id))
  const kept = Object.fromEntries(Object.entries(runs)
    .filter(([id, r]) => listed.has(id) || ((r.state === 'done' || r.state === 'failed') && r.seen && !r.brief)))
  return open.reduce(putRun, kept)
}

const addMessage = (s: State, id: string, m: Message): Message[] =>
  s.currentId === id && !s.messages.some((x) => x.id === m.id) ? [...s.messages, m] : s.messages

function upsertConversation(list: ConversationSummary[], c: Partial<ConversationSummary> & { id: string }) {
  const i = list.findIndex((x) => x.id === c.id)
  if (i === -1) {
    const now = Date.now() / 1000
    return [{ title: '', created_at: now, updated_at: now, preview: null, ...c }, ...list]
  }
  const copy = list.slice()
  copy[i] = { ...copy[i], ...c }
  return copy
}

function reduce(s: State, a: Action): State {
  switch (a.type) {
    case 'connection': return { ...s, connection: a.state }
    case 'profiles': return { ...s, profiles: a.profiles, defaultProfile: a.defaultProfile }
    case 'conversations': return { ...s, conversations: a.list }
    case 'openStarted': return { ...s, navigation: 'opening', pendingRef: null }
    case 'openFailed': return { ...s, navigation: 'failed' }
    case 'restore':
    case 'open': {
      if (a.type === 'restore' && (s.currentId !== a.id || s.navigation === 'opening')) return s
      const drafts = { ...s.drafts }
      // a conversation that is mid-answer: start from everything written so far, not from empty.
      // One that isn't (any more): no draft. 20.11: an answer that ended while the phone was in the
      // background left its draft behind, and the app showed "writing…" and a stop button forever.
      if (a.id && a.draft) drafts[a.id] = a.draft
      else if (a.id) delete drafts[a.id]
      const approvals = a.approval ? { ...s.approvals, [a.approval.id]: a.approval } : s.approvals
      const conversations = a.id && a.title && !s.conversations.some((c) => c.id === a.id && c.title)
        ? upsertConversation(s.conversations, { id: a.id, title: a.title }) : s.conversations
      return { ...s, conversations, currentId: a.id, messages: a.messages, drafts, approvals, pendingRef: null,
        navigation: a.type === 'open' ? 'idle' : s.navigation }
    }
    case 'pendingNew': return { ...s, pendingRef: a.ref }
    case 'unconfirmedNew':
      if (s.pendingRef !== a.ref) return s
      return { ...s, pendingRef: null, errors: { ...s.errors,
        '': 'החיבור נקטע לפני שהתקבל אישור לשליחה. אפשר לבדוק ברשימת השיחות אם הבקשה התקבלה.' } }
    case 'run': return { ...s, runs: putRun(s.runs, a.run) }
    case 'runSeen': return s.runs[a.id] ? { ...s, runs: { ...s.runs, [a.id]: { ...s.runs[a.id], seen: true } } } : s
    case 'clearError': { const errors = { ...s.errors }; delete errors[a.id]; return { ...s, errors } }
    case 'event': return onEvent(s, a.event)
  }
}

function onEvent(s: State, e: ServerEvent): State {
  switch (e.type) {
    case 'ready': {
      // (re)connected: the core says what's being answered right now. Keep those drafts, drop the
      // rest (they ended while this device wasn't listening; refresh() loads how they ended)
      const drafts: Record<string, Draft> = {}
      for (const id of e.running) drafts[id] = s.drafts[id] ?? { content: '', reasoning: '' }
      const approvals = Object.fromEntries((e.approvals ?? []).map((x) => [x.id, x]))
      return { ...s, model: e.model, drafts, approvals, alerts: e.reminders ?? [], suggestions: e.memory_suggestions ?? 0,
        chatReceipts: e.chat_receipts === true, runs: syncRuns(s.runs, e.runs ?? []), runsTick: s.runsTick + 1 }
    }
    case 'tool.run': {
      const ended = e.run.finished_at !== null && s.runs[e.run.id]?.state !== e.run.state
      return { ...s, runs: putRun(s.runs, e.run), runsTick: ended ? s.runsTick + 1 : s.runsTick }
    }
    case 'tool.runs': return { ...s, runs: syncRuns(s.runs, e.runs), runsTick: s.runsTick + 1 }
    case 'memory.suggestions': return { ...s, suggestions: e.pending }
    case 'model.status': {
      const { type: _, ...model } = e
      return { ...s, model }
    }
    case 'conversation': {
      const conversations = upsertConversation(s.conversations, { id: e.id, title: e.title })
      // the conversation this device just started (another device's new chat doesn't steal focus)
      if (e.client_ref && e.client_ref === s.pendingRef) return { ...s, conversations, currentId: e.id, pendingRef: null }
      return { ...s, conversations }
    }
    case 'conversation.deleted': {
      const conversations = s.conversations.filter((c) => c.id !== e.id)
      return s.currentId === e.id ? { ...s, conversations, currentId: null, messages: [] } : { ...s, conversations }
    }
    case 'turn.start': {
      const id = e.conversation_id
      const errors = { ...s.errors }; delete errors[id]
      const conversations = upsertConversation(s.conversations, { id, updated_at: e.message.created_at, preview: e.message.content })
        .sort((a, b) => b.updated_at - a.updated_at)
      const messages = s.currentId === id ? [...s.messages.filter((m) => !m.id.startsWith('local-')), e.message] : s.messages
      return { ...s, conversations, messages, errors, drafts: { ...s.drafts, [id]: { content: '', reasoning: '' } } }
    }
    case 'turn.progress': {
      const d = s.drafts[e.conversation_id] ?? { content: '', reasoning: '' }
      return { ...s, drafts: { ...s.drafts, [e.conversation_id]: { ...d, progress: { done: e.done, total: e.total } } } }
    }
    case 'tool.progress': {
      const d = s.drafts[e.conversation_id]
      if (!d) return s // the turn already ended (a late event)
      return { ...s, drafts: { ...s.drafts, [e.conversation_id]: { ...d, writing: { title: e.title, chars: e.chars } } } }
    }
    case 'delta': {
      const d = s.drafts[e.conversation_id] ?? { content: '', reasoning: '' }
      return { ...s, drafts: { ...s.drafts, [e.conversation_id]: { ...d, [e.channel]: d[e.channel] + e.text } } }
    }
    case 'tool.call': {
      // the step that asked for tools is stored; the next step starts from an empty draft
      const drafts = { ...s.drafts, [e.conversation_id]: { content: '', reasoning: '' } }
      return { ...s, drafts, messages: addMessage(s, e.conversation_id, e.message) }
    }
    case 'tool.result': return { ...s, messages: addMessage(s, e.conversation_id, e.message) }
    case 'approval.request': return { ...s, approvals: { ...s.approvals, [e.approval.id]: e.approval } }
    case 'approval.resolved': {
      const approvals = { ...s.approvals }; delete approvals[e.id]
      return { ...s, approvals }
    }
    case 'reminder': {
      const others = s.alerts.filter((r) => r.id !== e.reminder.id)
      const actionable = e.reminder.state === 'fired' || e.reminder.state === 'draft_failed'
      return { ...s, alerts: actionable ? [...others, e.reminder] : others, reminderTick: s.reminderTick + 1 }
    }
    case 'task.status': return { ...s, reminderTick: s.reminderTick + 1 }
    case 'turn.end': {
      const drafts = { ...s.drafts }; delete drafts[e.conversation_id]
      if (!e.message) return { ...s, drafts } // stopped between steps: everything is already in the thread
      const conversations = upsertConversation(s.conversations, { id: e.conversation_id, preview: e.message.content, updated_at: e.message.created_at })
      return { ...s, drafts, messages: addMessage(s, e.conversation_id, e.message), conversations }
    }
    case 'error': {
      const mine = !!e.client_ref && e.client_ref === s.pendingRef
      // an error about another device's new conversation isn't ours to show
      const id = e.conversation_id ?? (e.client_ref && !mine ? null : '')
      if (id === null) return s
      const drafts = { ...s.drafts }; delete drafts[id]
      return { ...s, drafts, errors: { ...s.errors, [id]: e.message }, pendingRef: mine ? null : s.pendingRef }
    }
    case 'pong': return s
    // An event this build doesn't know (a newer core): ignore it. Without this the reducer
    // returned undefined and the whole app went blank (an APK is updated less often than the core).
    default: return s
  }
}



interface PendingSend {
  resolve: (result: SendResult) => void
  timer: ReturnType<typeof setTimeout>
  intent: number
  conversation: string | null
  voiced: boolean
}

const draftOf = (c: Conversation): Draft | null =>
  c.running ? { content: c.draft?.content ?? '', reasoning: c.draft?.reasoning ?? '' } : null

export function BinaProvider({ children, onUnauthorized }: { children: ReactNode; onUnauthorized: () => void }) {
  const [state, dispatch] = useReducer(reduce, initial)
  const socket = useRef<Socket | null>(null)
  const selection = useRef(0)
  const selecting = useRef(false)
  const refreshVersion = useRef(0)
  const pendingSends = useRef(new Map<string, PendingSend>())
  const voicedRequests = useRef(new Map<string, number>())
  const legacyVoice = useRef<{ conversation: string | null; request: string; intent: number } | null>(null)
  const stateRef = useRef(state)
  useEffect(() => { stateRef.current = state }, [state]) // read by refresh() after a reconnect
  const profile = state.model?.profile || state.defaultProfile
  const [think, setThink] = useReducer((_: boolean, on: boolean) => on, false)
  const openRef = useRef<(id: string) => Promise<boolean>>(async () => false)
  const push = useCallback((ask: boolean) => {
    void startPush((id) => {
      const route = (title: string) => {
        if (isTaskChat(title)) emit('bina:task-chat', id)
        else void openRef.current(id)
      }
      const summary = stateRef.current.conversations.find((item) => item.id === id)
      if (summary) route(summary.title)
      else void api.conversation(id).then((item) => route(item.title), () => void openRef.current(id))
    }, ask)
  }, [])

  /** Hand upcoming reminders to the phone's own notifications (Android app; a no-op elsewhere). */
  const syncTimer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const syncPhone = useCallback(() => {
    if (!isNativeApp) return
    clearTimeout(syncTimer.current)
    syncTimer.current = setTimeout(() => {
      api.reminders().then(syncReminders).catch(() => { /* next connect tries again */ })
    }, 300)
  }, [])

  // back in front (a tap on "set tomorrow's alarm", or just opening the app): the phone catches up
  useEffect(() => {
    startReminderActions()
    const onShow = () => { if (document.visibilityState === 'visible') { syncPhone(); push(false) } }
    document.addEventListener('visibilitychange', onShow)
    const off = listen('bina:notification-permission', onShow)
    return () => { document.removeEventListener('visibilitychange', onShow); clearTimeout(syncTimer.current); off() }
  }, [push, syncPhone])

  const refresh = useCallback(async () => {
    const request = ++refreshVersion.current
    const intent = selection.current
    const canRestore = !selecting.current
    const { currentId, pendingRef } = stateRef.current
    syncPhone()
    try {
      const [status, list] = await Promise.all([api.status(), api.conversations()])
      if (refreshVersion.current !== request) return
      dispatch({ type: 'profiles', profiles: status.profiles, defaultProfile: status.default_profile })
      dispatch({ type: 'conversations', list })
      if (!canRestore || selection.current !== intent) return
      if (currentId) {
        const c = await api.conversation(currentId)
        if (refreshVersion.current === request && selection.current === intent) {
          dispatch({ type: 'restore', id: c.id, title: c.title, messages: c.messages, draft: draftOf(c), approval: c.approval })
        }
      } else if (pendingRef) {
        // The newest conversation can belong to another device or a scheduled task.
        dispatch({ type: 'unconfirmedNew', ref: pendingRef })
      }
    } catch (err) {
      if (err instanceof Unauthorized) onUnauthorized()
    }
  }, [onUnauthorized, syncPhone])

  useEffect(() => {
    const outstanding = pendingSends.current
    const voiced = voicedRequests.current
    const s = new Socket(
      (event) => {
        if (event.type === 'chat.receipt') {
          const waiting = outstanding.get(event.request_id)
          if (!waiting) return
          clearTimeout(waiting.timer)
          outstanding.delete(event.request_id)
          if (event.accepted) {
            if (waiting.intent === selection.current) {
              if (event.replayed) void openRef.current(event.conversation_id)
              else if (!waiting.conversation) dispatch({ type: 'open', id: event.conversation_id, title: event.title, messages: [] })
              if (waiting.voiced && !event.replayed) voiced.set(event.request_id, waiting.intent)
            }
            waiting.resolve({ status: 'accepted' })
          } else {
            waiting.resolve({ status: 'rejected', message: event.message })
          }
          return
        }
        const legacy = legacyVoice.current
        if (event.type === 'conversation' && legacy && event.client_ref === legacy.request) legacy.conversation = event.id
        dispatch({ type: 'event', event })
        // Bina needs you: a short buzz on the phone (no-op on desktops)
        if (event.type === 'approval.request') {
          navigator.vibrate?.([40, 80, 40])
        }
        if (event.type === 'reminder') syncPhone() // created or cancelled: the phone's schedule follows
        // Bina's phone_action (tools/phone.py): Waze, the dialer, a timer, the flashlight... done here, answered back
        if (event.type === 'phone.action') {
          const id = event.id
          Outside.run({ action: event.action }).then(
            () => socket.current?.send({ type: 'phone.done', id, ok: true }),
            (e: unknown) => socket.current?.send({ type: 'phone.done', id, ok: false,
              error: e instanceof Error ? e.message : String(e) }))
        }
        if (event.type === 'approval.request') void notifyApproval(event.approval).catch(() => {})
        if (event.type === 'turn.end' || event.type === 'error') {
          let intent = event.request_id ? voiced.get(event.request_id) : undefined
          if (event.request_id) voiced.delete(event.request_id)
          else if (legacy && (legacy.conversation === event.conversation_id ||
            (event.type === 'error' && event.client_ref === legacy.request))) {
            intent = legacy.intent
            legacyVoice.current = null
          }
          if (intent === selection.current && event.type === 'turn.end' &&
            event.message?.content && document.visibilityState === 'visible') {
            void speak(event.message.id, event.message.content)
          }
        }
      },
      (st) => {
        dispatch({ type: 'connection', state: st })
        if (st === 'open') {
          void refresh() // (re)connected: catch up on anything missed
          push(true)
        }
        if (st === 'unauthorized') onUnauthorized()
      },
    )
    socket.current = s
    s.start()
    return () => {
      s.stop()
      for (const waiting of outstanding.values()) clearTimeout(waiting.timer)
      outstanding.clear()
      voiced.clear()
    }
  }, [refresh, onUnauthorized, push, syncPhone])

  const open = useCallback(async (id: string | null) => {
    const intent = ++selection.current
    selecting.current = !!id
    if (!id) {
      dispatch({ type: 'open', id: null, messages: [] })
      return true
    }
    dispatch({ type: 'openStarted' })
    try {
      const c = await api.conversation(id)
      if (selection.current !== intent) return false
      dispatch({ type: 'open', id: c.id, title: c.title, messages: c.messages, draft: draftOf(c), approval: c.approval })
      return true
    } catch (err) {
      if (selection.current !== intent) return false
      dispatch({ type: 'openFailed' })
      if (err instanceof Unauthorized) onUnauthorized()
      return false
    } finally {
      if (selection.current === intent) selecting.current = false
    }
  }, [onUnauthorized])
  useEffect(() => { openRef.current = open }, [open]) // a tap on a push opens its conversation

  const value = useMemo<Bina>(() => ({
    state,
    profile,
    think,
    setThink,
    send(requestId, text, think, attachments, voiced) {
      if (selecting.current || state.connection !== 'open') return null
      const conversation_id = state.currentId
      const useReceipts = state.chatReceipts
      if (useReceipts && pendingSends.current.has(requestId)) return null
      const sent = socket.current?.send({ type: 'chat.send', conversation_id, text, think, profile,
        ...(useReceipts ? { request_id: requestId } : conversation_id ? {} : { client_ref: requestId }),
        ...(attachments?.length ? { attachments } : {}) }) ?? false
      if (!sent) return null
      if (!useReceipts) {
        if (!conversation_id) dispatch({ type: 'pendingNew', ref: requestId })
        if (voiced) legacyVoice.current = { conversation: conversation_id, request: requestId, intent: selection.current }
        return Promise.resolve({ status: 'accepted' })
      }
      return new Promise((resolve) => {
        const timer = setTimeout(() => {
          pendingSends.current.delete(requestId)
          resolve({ status: 'unconfirmed', message: 'טרם התקבל אישור מהשרת. ההודעה שמורה כאן ואפשר לנסות שוב.' })
        }, 10_000)
        pendingSends.current.set(requestId, { resolve, timer, intent: selection.current, conversation: conversation_id, voiced })
      })
    },
    stop(conversationId) {
      const id = conversationId ?? state.currentId
      if (id) socket.current?.send({ type: 'chat.stop', conversation_id: id })
    },
    open,
    async remove(id) { await api.remove(id) },
    async rename(id, title) { await api.rename(id, title) },
    async setGameMode(on) { await api.gameMode(on) },
    async loadProfile(p) {
      try {
        await api.load(p)
      } catch (err) {
        if (err instanceof Unauthorized) onUnauthorized()
        // global (''), so it never touches a running answer's draft
        else dispatch({ type: 'event', event: { type: 'error', conversation_id: '', message: String((err as Error).message ?? err) } })
      }
    },
    clearError(id) { dispatch({ type: 'clearError', id }) },
    answerApproval(id, approved, code) {
      return socket.current?.send({ type: 'approval.response', id, approved, ...(code ? { code } : {}) }) ?? false
    },
    putRun(run) { dispatch({ type: 'run', run }) },
    seeRun(id) {
      dispatch({ type: 'runSeen', id }) // right away here; the core tells the other devices
      api.seenRun(id).catch(() => { /* it stays unread there, and says so on the next connect */ })
    },
    retryConnection() { socket.current?.retryNow() },
    dismissReminder(id) { socket.current?.send({ type: 'reminder.ack', id }) },
  }), [state, profile, think, open, onUnauthorized])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
