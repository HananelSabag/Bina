// The wire protocol between the UI and the Bina core. Mirrors core/bina/server.py; the full
// table is in docs/architecture.md. Keep the two in sync (tests/test_core.py checks the names).

export type ModelState = 'off' | 'loading' | 'ready' | 'error'

export interface ModelStatus {
  state: ModelState
  profile: string | null
  detail: string | null
  game_mode: boolean
  since: number
}

export interface GenerationStats {
  finish_reason?: string
  prompt_tokens?: number
  cached_tokens?: number
  prompt_ms?: number
  output_tokens?: number
  tokens_per_second?: number
  wall_s?: number
  think_s?: number // how long the reasoning took, when there was any
  unverified_claim?: boolean // the answer says she did something, but no tool ran in that turn
  profile?: string
  think?: boolean
}

export interface ToolCall {
  id: string
  name: string
  arguments: string // JSON
  title: string // Hebrew, from the core's tool registry
}

/** How a tool call ended. declined / expired / cancelled = it needed approval and didn't get it. */
export type ToolStatus = 'done' | 'error' | 'declined' | 'expired' | 'cancelled' | 'limit'

/** A file that moved between Bina and a device. upload: sent from a device into the inbox on the
 *  computer. share: a file on the computer Bina offered for download. */
export interface FileInfo {
  id: string
  name: string
  size: number
  mime: string
  source: 'upload' | 'share' | 'made' // sent from a device, a file of the user's Bina offered, or something Bina made (in her inbox)
  path: string // where it lives on the computer
}

export interface MessageMeta extends GenerationStats {
  attachments?: FileInfo[] // user: files sent with the message
  recalled?: { id: number; text: string }[] // user: memories that matched the message (the model saw them)
  task_title?: string // user: written by a scheduled task, not typed by the user
  file?: FileInfo // tool (share_file): the download card
  tool_calls?: ToolCall[] // assistant: the tools this step asked for
  tool_call_id?: string // tool: the call this message answers
  name?: string
  title?: string
  status?: ToolStatus
  display?: string // one short Hebrew line about the outcome
  approval?: { status: string; by: string; lines: string[] }
  auto?: 'read-only' | 'standing' | 'quiet' // why the call didn't ask for an approval card
  untrusted?: string // the result was outside content (a file): where it came from
  ms?: number
}

export interface Message {
  id: string
  conversation_id: string
  role: 'user' | 'assistant' | 'tool'
  content: string // for a tool message: what the model read back
  reasoning: string
  meta: MessageMeta
  created_at: number
}

/** bulldog: a tool that changes something waits for one of these to be approved. */
export interface Approval {
  id: string
  conversation_id: string
  call_id: string
  tool: string
  title: string
  lines: string[] // what will happen, rendered by the core from the real arguments
  code: string | null // the exact command / query / address, shown as-is
  danger: string | null // this one deletes, writes, installs or sends: said plainly
  warning: string | null // set when Bina read outside content earlier in this turn
  needs_code: boolean // the card asks for the personal code (the camera); the core checks it
  expires_at: number // no answer by then = no
}

/** One thing the user asked Bina to remember (the memory bank). */
export interface Memory {
  id: number
  text: string
  conversation_id: string | null
  created_at: number
  updated_at: number
}

/** Something Bina suggests changing in the memory bank after a conversation went quiet. Nothing
 *  changes until the user accepts it. */
export interface MemorySuggestion {
  id: number
  conversation_id: string | null
  op: 'add' | 'update' | 'delete'
  memory_id: number | null
  text: string // the fact (for a delete: the memory's text when it was suggested)
  why: string // a few words: where it came from
  memory_text: string | null // update/delete: the memory as it is now (null: it's gone)
  created_at: number
}

export interface Reminder {
  id: number
  text: string
  due_at: number
  state: 'pending' | 'fired' | 'draft_failed' | 'seen' | 'cancelled'
  // a series: when it fires, the core creates the next one. '', daily, weekly, monthly, yearly, and since 26.11
  // 'daily/3', 'workdays', 'days:sun,wed', 'hours/2@08:00-22:00' (repeatName in taskChat.ts)
  repeat: string
  nag?: number // minutes: comes back every this many until it's marked done (0: once)
  nag_of?: number // a follow-up of that reminder (0: the reminder itself)
  send_to: string // a phone number (international digits): a message to send there when it fires
  compose: string // what Bina should write each time
  message: string // what she wrote, once it fired
  alarm: number // 1: also ring the phone's alarm clock
  series: number // a repeating reminder's first id (0: this one is the first, or it doesn't repeat)
  duration: number // minutes: an appointment in the calendar (0: a plain reminder)
  revision?: number // changes only when an upcoming item is edited
  repeat_anchor?: number // edited start of the repeating rule
  task: string // a scheduled task: what Bina does on her own when it's due ('' for a reminder)
  conversation_id: string | null
  created_at: number
  fired_at: number | null
}

/** POST /api/calendar: the coming weeks of the phone's calendar, as local times. */
export interface CalendarEvent {
  title: string
  start: string // YYYY-MM-DDTHH:MM, local
  end: string
  all_day: boolean
  location: string
  calendar: string
  from_bina?: boolean
}

export interface CalendarDay {
  synced_at: number | null
  events: Omit<CalendarEvent, 'calendar' | 'from_bina'>[]
}

/** GET /api/system: the desktop's "today" column. */
export interface SystemInfo {
  gpu: { name: string; used_mib: number; total_mib: number; temp_c: number; busy: number } | null
  online: string[] // devices connected right now
  model: ModelStatus
}

/** GET /api/search (Ctrl+K). */
export interface SearchResults {
  conversations: ConversationSummary[]
  messages: { id: string; conversation_id: string; role: string; content: string; created_at: number; title: string }[]
  memories: Memory[]
}

export interface Note {
  id: number
  title: string
  text: string
  created_at: number
  updated_at: number
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: number
  updated_at: number
  preview: string | null
}

export interface Conversation extends ConversationSummary {
  messages: Message[]
  running: boolean
  draft: { content?: string; reasoning?: string } | null // what's been written so far, when running
  approval: Approval | null // waiting for the user right now
}

export interface Device {
  id: string
  name: string
  created_at: number
  last_seen: number | null
  last_ip: string | null
  current: boolean // the device making the request
  online: boolean
}

export interface Pairing {
  lan: boolean
  home_network?: boolean // false: only this computer and Tailscale may connect (bina.toml)
  code: string // one-time, 10 minutes
  expires_at: number
  urls: string[]
}

export interface Profile {
  name: string
  file: string
  ctx: number
  present: boolean
}

export interface Status {
  model: ModelStatus
  default_profile: string
  profiles: Profile[]
}

// ---------- tools run straight from the app (core/bina/runs.py, 2.12) ----------

export interface ToolCard { lines: string[]; code: string | null; danger: string | null; needs_code: boolean }

export interface FileHit { path: string; name: string; folder: string; is_dir: boolean; size: number; at: number; image: boolean }
export interface SearchHit { title: string; url: string; snippet: string }
export interface MailHit { id: string; from: string; date: string; subject: string; text: string; attachments: string[] }
export interface NoteItem { id: number; title: string; text: string; at: number }
export interface MemoryItem { id: number; text: string; at: number }

/** A result as facts, for the app's own view of it. A kind this build doesn't know falls back to the text. */
export type ToolData =
  | { kind: 'note'; item: NoteItem }
  | { kind: 'notes'; items: NoteItem[] }
  | { kind: 'memory'; item: MemoryItem }
  | { kind: 'memories'; items: MemoryItem[] }
  | { kind: 'reminder'; id: number; what: 'reminder' | 'message' | 'task'; title: string; when: string; due_at: number; repeat: string; to?: string }
  | { kind: 'calendar'; start: string; days: number; synced_at: number
      events: { title: string; start: string; end: string; all_day: boolean; location: string }[] }
  | { kind: 'files'; items: FileHit[]; total: number; partial: boolean; some: boolean }
  | { kind: 'text'; title: string; path: string; text: string; total: number }
  | { kind: 'search'; news: SearchHit[]; wiki: SearchHit[] }
  | { kind: 'page'; title: string; url: string; host: string; text: string; total: number }
  | { kind: 'weather'; place: string; now: { temp: number; feels: number; humidity: number; wind: number; text: string; time: string }
      days: { date: string; min: number; max: number; text: string; rain: number | null }[] }
  | { kind: 'mails'; items: MailHit[] }
  | ({ kind: 'mail'; to: string; total: number } & MailHit)
  | { kind: 'system'; os: string; boot: string; cpu: number | null; mem_total: number; mem_used: number; gpu: SystemInfo['gpu']
      disks: { drive: string; free_gb: number; size_gb: number }[]; top: { name: string; mem_mb: number }[]
      battery: { percent: number; charging: boolean } | null; at: number }
  | { kind: 'command'; command: string; code: number; out: string; total: number }

export type RunState = 'preparing' | 'confirm' | 'running' | 'done' | 'failed' | 'cancelled'

/** One use of a tool. It lives on the computer: closing the sheet, the app or the screen loses nothing. */
export interface ToolRun {
  id: string
  tool: string
  title: string
  text: string // what he typed
  state: RunState
  note: string // what is happening now, in words
  card: ToolCard | null
  error: string
  detail: string // the technical words behind `error`
  fix: string // where to put it right: settings/<page>, game, form, on, retry
  parent: string // opened from another run's result (a file, an email)
  fresh: boolean // Claude: began a new conversation
  seen: boolean
  created_at: number
  updated_at: number
  finished_at: number | null
  display: string
  file: FileInfo | null
  untrusted: boolean // outside content: never becomes his own note or memory
  brief: boolean // the list's short form: no args, out or data (GET /api/runs/{id} has them)
  args?: Record<string, unknown> | null
  out?: string
  data?: ToolData | null
}

// client → server
export type ClientEvent =
  | { type: 'hello'; token: string }
  | { type: 'chat.send'; conversation_id: string | null; text: string; think: boolean; profile?: string; client_ref?: string; request_id?: string; attachments?: string[] }
  | { type: 'chat.stop'; conversation_id: string }
  | { type: 'approval.response'; id: string; approved: boolean; code?: string }
  | { type: 'reminder.ack'; id: number }
  | { type: 'ping' }
  | { type: 'presence'; looking: boolean; native?: boolean } // on screen and in focus, or not (push.py); native: the phone app
  | { type: 'phone.done'; id: string; ok: boolean; error?: string } // a phone_action ran here (tools/phone.py)

// server → client
export type ServerEvent =
  | { type: 'phone.action'; id: string; action: Record<string, unknown> } // do this on the phone (OutsidePlugin.run)
  | { type: 'ready'; model: ModelStatus; running: string[]; device: { id: string; name: string }; approvals: Approval[]; reminders: Reminder[]; memory_suggestions?: number; chat_receipts?: boolean; runs?: ToolRun[] }
  | { type: 'chat.receipt'; request_id: string; accepted: true; replayed: boolean; conversation_id: string; message_id: string; title: string }
  | { type: 'chat.receipt'; request_id: string; accepted: false; message: string }
  | ({ type: 'model.status' } & ModelStatus)
  | { type: 'conversation'; id: string; title: string; client_ref?: string }
  | { type: 'conversation.deleted'; id: string }
  | { type: 'turn.start'; conversation_id: string; message: Message }
  | { type: 'turn.progress'; conversation_id: string; done: number; total: number } // reading the prompt (uncached tokens)
  | { type: 'delta'; conversation_id: string; channel: 'content' | 'reasoning'; text: string }
  | { type: 'tool.progress'; conversation_id: string; name: string; title: string; chars: number } // a tool call being written (a page takes minutes)
  | { type: 'tool.call'; conversation_id: string; message: Message } // a step that asks for tools (meta.tool_calls)
  | { type: 'tool.result'; conversation_id: string; message: Message } // one call's outcome (role 'tool')
  | { type: 'approval.request'; approval: Approval }
  | { type: 'approval.resolved'; id: string; conversation_id: string; status: 'approved' | 'declined' | 'expired' | 'cancelled'; by: string }
  | { type: 'reminder'; reminder: Reminder } // created, went off (state 'fired'), seen or cancelled
  | { type: 'task.status'; run_id: number }
  | { type: 'tool.run'; run: ToolRun } // a tool run from the app started, changed or finished
  | { type: 'tool.runs'; runs: ToolRun[] } // the open ones, after some were deleted
  | { type: 'memory.suggestions'; pending: number } // new suggestions, or one was accepted/declined
  | { type: 'turn.end'; conversation_id: string; message: Message | null; stopped: boolean; request_id?: string } // null: stopped between steps
  | { type: 'error'; conversation_id?: string | null; message: string; client_ref?: string; request_id?: string }
  | { type: 'pong' }

// ---------- the control room (block D): /api/control/* ----------

export interface ControlCall {
  at: number
  conversation_id: string
  step: number
  profile: string
  think: boolean
  kind: string // chat | memory_review
  stopped: boolean
  finish: string | null
  prompt_tokens: number | null
  cached_tokens: number | null
  output_tokens: number | null
  tps: number | null
  wall_s: number | null
  new: { role: string; text: string }[] // what was new in this call's prompt
  answer: string
  reasoning: string
  tool_calls: { name: string; arguments: string }[]
}

export interface ControlBrain {
  model: ModelStatus
  profile: { name: string; file: string; ctx: number; vision: boolean; n_cpu_moe: number | null }
  gpu: SystemInfo['gpu']
  context: { n_ctx: number; used: number; processing: boolean } | null // llama-server's own slot numbers
  fixed_chars: { system: number; tools: number } // what every request starts with, in characters
  chars_per_token: number
  today: { messages: number; answers: number; tools: number; approved: number }
  last_call: ControlCall | null
  running: { conversation_id: string; profile: string }[]
  network: { home: boolean }
  devices: { paired: number; online: number }
}

export interface ControlStep {
  at: number
  name: string
  title: string
  status: string // done | error | declined | expired | cancelled | limit
  display: string
  auto: boolean // the call ran without asking for an approval card
  by: string // who approved it
  conversation_id: string
  conversation: string
}

export interface ControlTool {
  name: string
  title: string
  level: 'read' | 'write' | 'external'
  asks_after_outside: boolean
  auto_when_safe: boolean
  enabled: boolean
  about: string
  today: Record<string, number> // status -> count
  week: Record<string, number>
}

export interface MadeFile extends FileInfo { created_at: number }

/** Search by meaning (embed.py): the model, its download, and how much is indexed. */
export interface ControlEmbeddings {
  present: boolean
  ready: boolean
  model: string
  size: number
  download: { status: 'idle' | 'running' | 'done' | 'failed'; done: number; total: number; error: string }
  indexed: { memory: [number, number]; message: [number, number] } // [indexed, of how many]
}

/** Bina's own screen (/api/bina): what she sent on her own, and what she'll do by herself. */
export interface BinaInbox {
  sent: { key: string; kind: 'task' | 'message'; title: string; body: string; at: number; conversation_id?: string | null; wa?: string }[]
  planned: { id: number; kind: 'task' | 'message'; title: string; detail: string; due_at: number; repeat: string;
    allowed: string[]; conversation_id?: string | null }[]
}

/** Someone Bina may prepare WhatsApp messages for: the number is the user's, never the model's (21.11). */
export interface Contact { id: number; name: string; phone: string }

/** Smart game mode (core/bina/gpuwatch.py): who is on the card, and the games that take it from Bina. */
export interface ControlGpu {
  watching: boolean
  occupants: { pid: number; name: string; mb: number; bina: boolean }[]
  games: string[]
  running: string[]
  auto_game: string | null // game mode turned on for this game; it ends a minute after the game closes
  waiting: boolean // a load was refused for a busy card: Bina loads when it has been free a minute
  heavy_mb: number
  checked: number
}

/** A scheduled task (schedule_task): what Bina does on her own, and when next. */
export interface ControlTask {
  id: number
  title: string
  instructions: string
  due_at: number
  repeat: string
  conversation_id: string | null // where it writes (after its first run)
  last_run: number | null
  run_id?: number | null
  result?: string | null
  status?: 'queued' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'cancelled' | null
  last_error?: string | null
  pending?: boolean // false for retained one-time runs without a future occurrence
}

export interface SecurityEvent { at: number; kind: string; tone: '' | 'ok' | 'warn' | 'bad'; text: string }

export interface ControlSecurity {
  home_network: boolean
  home_network_in_toml: boolean
  devices: Device[]
  events: SecurityEvent[]
}

export interface EvalRun {
  model: string
  suite: string
  right: number
  total: number
  median_s: number | null
  failed: { case: string; problem: string; said: string }[]
  at: number
}

export interface ControlEvals {
  summary: { day: string | null; runs: EvalRun[] }
  runner: { running: boolean; started: number | null; profile: string; exit_code: number | null; tail: string }
  default_profile: string
}
