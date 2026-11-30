// The tools the app runs directly (core/bina/direct.py, 30.11): shared by the Tools tab, the home screen's
// shortcuts and the tool sheet. Reloaded every time the connection opens (a tool switched off in the control room
// drops out), with a few retries when the core doesn't answer.

import { useEffect, useState } from 'react'
import { api, type ToolEntry } from './api'
import { useBina } from './context'

let cache: ToolEntry[] | null = null
let loading = false
const listeners = new Set<(list: ToolEntry[]) => void>()

function load(tries = 3): void {
  if (loading) return
  loading = true
  api.tools().then((rows) => {
    cache = rows
    listeners.forEach((fn) => fn(rows))
  }, () => {
    if (tries > 1) setTimeout(() => load(tries - 1), 4000)
  }).finally(() => { loading = false })
}

export function useTools(): ToolEntry[] | null {
  const { state } = useBina()
  const [list, setList] = useState<ToolEntry[] | null>(cache)
  const online = state.connection === 'open'
  useEffect(() => {
    listeners.add(setList)
    if (online) load()
    return () => { listeners.delete(setList) }
  }, [online])
  return list
}

/** Tools whose output text was written for the model (an English receipt): the app shows their Hebrew line only. */
export const RECEIPT_ONLY = new Set(['add_note', 'remember', 'add_reminder', 'schedule_message', 'schedule_task',
  'take_screenshot', 'camera_photo', 'make_page'])

/** What may run with nothing typed (the rest need words). */
export const EMPTY_OK = new Set(['find_notes', 'recall'])

/** Opening a tool: by name, or with words already in it (a shortcut, a repeat, an output sent on). `auto` runs it. */
export interface ToolOpen { name: string; text?: string; auto?: boolean }

/** Shortcuts and recent runs (30.11, from Raycast's quicklinks and frecency): kept on this device, no model involved. */
export interface Shortcut { id: string; name: string; text: string; title: string }
export interface Recent { name: string; text: string; title: string; at: number }

const SHORTCUTS_KEY = 'bina.toolShortcuts'
const RECENT_KEY = 'bina.toolRecent'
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

export const recents = () => read<Recent>(RECENT_KEY)
export function pushRecent(r: Omit<Recent, 'at'>): void {
  const list = recents().filter((x) => !(x.name === r.name && x.text === r.text))
  write(RECENT_KEY, [{ ...r, at: Date.now() }, ...list].slice(0, 8))
}

/** Re-renders when shortcuts or recent runs change anywhere in the app. */
export function useToolStore(): { shortcuts: Shortcut[]; recents: Recent[] } {
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const on = () => setTick((t) => t + 1)
    window.addEventListener('bina:tool-store', on)
    return () => window.removeEventListener('bina:tool-store', on)
  }, [])
  void tick
  return { shortcuts: shortcuts(), recents: recents() }
}

const THREAD_KEY = 'bina.claudeThread'
export interface ClaudeTurn { q: string; a: string; at: number }

export function loadThread(): ClaudeTurn[] {
  try { return JSON.parse(localStorage.getItem(THREAD_KEY) ?? '[]') as ClaudeTurn[] } catch { return [] }
}
export function saveThread(t: ClaudeTurn[]): void {
  try { localStorage.setItem(THREAD_KEY, JSON.stringify(t.slice(-30))) } catch { /* storage blocked: this session only */ }
}
