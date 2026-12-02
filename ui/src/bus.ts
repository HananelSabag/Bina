// Window events between parts of the app that don't share state: the "today" column and the
// quick actions put text into the composer; a file dropped anywhere in the window goes to it.

export type TaskTarget = { kind: 'reminder' | 'run'; id: number }

export function taskTarget(kind: TaskTarget['kind'], value: unknown): TaskTarget | null {
  const id = typeof value === 'string' && /^\d+$/.test(value) ? Number(value) : value
  return typeof id === 'number' && Number.isSafeInteger(id) && id > 0 ? { kind, id } : null
}

/** Opening a tool: by name, or with words already in it (a shortcut, an output sent on). `auto` runs it; `push` puts it
 *  over what's open, and back returns there. */
export interface ToolOpen { name: string; text?: string; auto?: boolean; push?: boolean; note?: string }

type Events = {
  'bina:compose': string; 'bina:task-chat': string; 'bina:files': File[]; 'bina:tool': string | ToolOpen
  'bina:run': string | { id: string; push?: boolean } // open a run (push: over what's open, and back returns to it)
  'bina:runs': null // everything that ran
  'bina:settings': string // a page of Settings
  'bina:plan-new': { kind: 'reminder' | 'task' | 'draft'; text: string } // the form of a new item in the schedule, filled in so far
  'bina:inbox': null; 'bina:live': null; 'bina:tasks': TaskTarget | null; 'bina:calendar-updated': null; 'bina:notification-permission': null
}

export function emit<K extends keyof Events>(name: K, detail: Events[K]): void {
  window.dispatchEvent(new CustomEvent(name, { detail }))
}

export function listen<K extends keyof Events>(name: K, fn: (detail: Events[K]) => void): () => void {
  const handler = (e: Event) => fn((e as CustomEvent<Events[K]>).detail)
  window.addEventListener(name, handler)
  return () => window.removeEventListener(name, handler)
}
