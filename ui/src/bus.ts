// Window events between parts of the app that don't share state: the "today" column and the
// quick actions put text into the composer; a file dropped anywhere in the window goes to it.

export type TaskTarget = { kind: 'reminder' | 'run'; id: number }

export function taskTarget(kind: TaskTarget['kind'], value: unknown): TaskTarget | null {
  const id = typeof value === 'string' && /^\d+$/.test(value) ? Number(value) : value
  return typeof id === 'number' && Number.isSafeInteger(id) && id > 0 ? { kind, id } : null
}

type Events = {
  'bina:compose': string; 'bina:task-chat': string; 'bina:files': File[]; 'bina:tool': string | { name: string; text?: string; auto?: boolean }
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
