// The tools the app runs directly (core/bina/direct.py, 30.11): shared by the Tools tab, the home screen's
// shortcuts and the tool sheet. Reloaded every time the connection opens, with a few retries when the core doesn't
// answer. A tool switched off in the control room stays in the list, marked (2.12).

import { useEffect, useState } from 'react'
import { api, type ToolEntry } from './api'
import { useBina } from './context'

interface Tools { list: ToolEntry[] | null; failed: boolean }

let now: Tools = { list: null, failed: false }
let loading = false
const listeners = new Set<(t: Tools) => void>()
const set = (t: Tools) => { now = t; listeners.forEach((fn) => fn(t)) }

function load(tries = 3): void {
  if (loading) return
  loading = true
  api.tools().then((list) => set({ list, failed: false }), () => {
    if (tries > 1) setTimeout(() => load(tries - 1), 4000)
    else set({ ...now, failed: true })
  }).finally(() => { loading = false })
}

/** After something about a tool changed (it was switched on, the mail was connected). */
export const reloadTools = () => load(1)

export function useTools(): Tools {
  const { state } = useBina()
  const [tools, setTools] = useState<Tools>(now)
  const online = state.connection === 'open'
  useEffect(() => {
    listeners.add(setTools)
    if (online) load()
    return () => { listeners.delete(setTools) }
  }, [online])
  return tools
}

/** What may run with nothing typed (the rest need words). */
export const EMPTY_OK = new Set(['find_notes', 'recall'])

/** Running one again with the same words asks for the same thing anew (a note would be saved twice). */
export const REPEATABLE = new Set(['search_files', 'run_command', 'weather', 'web_search', 'fetch_page', 'email_search', 'find_notes',
  'recall', 'take_screenshot', 'system_status', 'my_calendar'])

/** Tools with a form of their own (TaskCreate), when there's no model to fill them in, and its kind there. */
export const FORM_KIND: Record<string, 'reminder' | 'task' | 'draft'> = {
  add_reminder: 'reminder', schedule_message: 'draft', schedule_task: 'task',
}

/** What a scheduled task may do on its own, without a card waiting for him (the core allows only these). */
export const MAY_USE: [string, string][] = [['weather', 'לבדוק מזג אוויר'], ['web_search', 'לחפש חדשות ברשת']]

/** Shortcuts (30.11, from Raycast's quicklinks): kept on this device, no model involved. */
export interface Shortcut { id: string; name: string; text: string; title: string }

const SHORTCUTS_KEY = 'bina.toolShortcuts'
const read = <T,>(key: string): T[] => { try { return JSON.parse(localStorage.getItem(key) ?? '[]') as T[] } catch { return [] } }
const write = (key: string, value: unknown) => {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage blocked: this session only */ }
  window.dispatchEvent(new CustomEvent('bina:tool-store'))
}

export const shortcuts = () => read<Shortcut>(SHORTCUTS_KEY)
export function addShortcut(s: Omit<Shortcut, 'id'>): void {
  const list = shortcuts().filter((x) => !(x.name === s.name && x.text === s.text))
  write(SHORTCUTS_KEY, [...list, { ...s, id: `${Date.now()}` }].slice(-12))
}
export function removeShortcut(id: string): void { write(SHORTCUTS_KEY, shortcuts().filter((x) => x.id !== id)) }

/** Re-renders when a shortcut changes anywhere in the app. */
export function useShortcuts(): Shortcut[] {
  const [list, setList] = useState(shortcuts)
  useEffect(() => {
    const on = () => setList(shortcuts())
    window.addEventListener('bina:tool-store', on)
    return () => window.removeEventListener('bina:tool-store', on)
  }, [])
  return list
}

// Claude's thread lives on the computer since 2.12 (the runs). What this device kept before that is still shown, until
// a new conversation is started.
const THREAD_KEY = 'bina.claudeThread'
const CUT_KEY = 'bina.claudeCut'
export interface ClaudeTurn { q: string; a: string; at: number }

export const oldThread = (): ClaudeTurn[] => read<ClaudeTurn>(THREAD_KEY)
/** "שיחה חדשה": what came before this run (the newest one there was) isn't shown any more. */
export function cutThread(runId: string): void {
  try { localStorage.removeItem(THREAD_KEY); localStorage.setItem(CUT_KEY, runId) } catch { /* this session only */ }
}
export function threadCut(): string { try { return localStorage.getItem(CUT_KEY) ?? '' } catch { return '' } }
