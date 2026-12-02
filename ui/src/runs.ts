// Tool runs, as the app looks at them (core/bina/runs.py, 2.12). The run itself lives on the computer; here is what's
// running, what waits for him, the history, and the same words for a run wherever it shows.

import { useEffect, useState } from 'react'
import { api, Offline, Refusal } from './api'
import { useBina } from './context'
import type { ToolRun } from './protocol'

export const isActive = (r: ToolRun) => r.state === 'preparing' || r.state === 'running'
export const isOver = (r: ToolRun) => r.state === 'done' || r.state === 'failed' || r.state === 'cancelled'

/** What may take more than a few seconds, said while it runs. */
const USUALLY: Record<string, string> = {
  ask_claude: 'בדרך כלל עד דקה, לפעמים שלוש', make_page: 'כתיבת דף לוקחת דקה או שתיים', fetch_page: 'עד דקה בדף כבד',
  run_command: 'עד דקה וחצי',
}
export const usually = (r: ToolRun) => USUALLY[r.tool] ?? ''

/** What is happening now, in words. */
export function runLine(r: ToolRun): string {
  if (r.state === 'confirm') return 'מחכה לאישור שלך'
  if (isActive(r)) return r.note || (r.tool === 'ask_claude' ? 'Claude חושב' : r.state === 'preparing' ? 'רגע' : 'רץ')
  if (r.state === 'failed') return r.error
  if (r.state === 'cancelled') return r.note || 'בוטל'
  return r.display || 'בוצע'
}

/** A run's name in a list: what he asked for, or the tool when there was nothing to type. */
export const runTitle = (r: ToolRun) => r.text || r.title

/** In the list of what's running: newest first. */
export function activeRuns(runs: Record<string, ToolRun>): ToolRun[] {
  return Object.values(runs).filter((r) => isActive(r) && !r.parent).sort((a, b) => b.created_at - a.created_at)
}

/** One run, whole. Opened from a notification, or after a reconnect, only its short form is here: fetch the rest. While
 *  it's still running and the live connection is down, ask now and then, so the result still shows up. */
export function useRun(id: string): { run: ToolRun | null; gone: string } {
  const { state, putRun } = useBina()
  const run = state.runs[id] ?? null
  const [gone, setGone] = useState('')
  const online = state.connection === 'open'
  const need = !run || run.brief
  const poll = !online && !!run && isActive(run)
  useEffect(() => {
    if (!need && !poll) return
    let live = true
    const load = () => api.run(id).then((r) => { if (live) { putRun(r); setGone('') } }, (e: unknown) => {
      if (live && need) setGone(e instanceof Offline ? 'אין חיבור למחשב כרגע.' : e instanceof Refusal ? e.message : 'לא נטען.')
    })
    void load()
    if (!poll) return () => { live = false }
    const t = setInterval(() => void load(), 4000)
    return () => { live = false; clearInterval(t) }
  }, [id, need, poll, online, putRun])
  return { run, gone }
}

/** A small follow-up (a file to download) run to its end: its result, or why not. */
export async function runToEnd(tool: string, args: Record<string, unknown>, parent: string): Promise<ToolRun> {
  let r = await api.startRun(tool, { args, parent })
  for (let i = 0; !isOver(r) && i < 300; i++) {
    await new Promise((done) => setTimeout(done, 350))
    r = await api.run(r.id)
  }
  void api.seenRun(r.id).catch(() => {})
  if (r.state !== 'done') throw new Refusal(r.error || 'לא הסתיים. אפשר לנסות שוב.', r.fix, r.detail)
  return r
}

const viewing = new Map<string, number>()
/** On screen right now: its result isn't something that waits for him. */
export const isViewed = (id: string) => viewing.has(id) && document.visibilityState === 'visible'
export function viewRun(id: string): () => void {
  viewing.set(id, (viewing.get(id) ?? 0) + 1)
  return () => { const n = (viewing.get(id) ?? 1) - 1; if (n > 0) viewing.set(id, n); else viewing.delete(id) }
}

/** The last runs, for "אחרונים" and the whole history. Reloaded when one ends. */
export function useHistory(limit = 40): { list: ToolRun[] | null; failed: boolean; reload: () => void } {
  const { state } = useBina()
  const [list, setList] = useState<ToolRun[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [tick, setTick] = useState(0)
  const online = state.connection === 'open'
  useEffect(() => {
    if (!online) return
    let live = true
    api.runs('', limit).then((rows) => {
      if (live) { setList(rows.filter((r) => !r.parent && r.state !== 'cancelled')); setFailed(false) }
    }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [online, state.runsTick, limit, tick])
  return { list, failed, reload: () => setTick((t) => t + 1) }
}

/** An error from the core or the network, in words, with where to put it right. */
export function refusalOf(e: unknown): { message: string; detail: string; fix: string } {
  if (e instanceof Refusal) return { message: e.message, detail: e.detail, fix: e.fix }
  if (e instanceof Offline) return { message: 'אין חיבור למחשב, אז זה לא נשלח.', detail: '', fix: 'offline' }
  return { message: 'לא הצליח. אפשר לנסות שוב.', detail: e instanceof Error ? e.message : String(e), fix: 'retry' }
}
