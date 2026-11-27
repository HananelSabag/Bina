// The phone's own calendar (Android app only), once the user connects it in Settings.
//
// Bina's reminders become events in the user's Google Calendar on the phone (Android's calendar
// provider: no Google key, no sign-in). Bina handles alerts separately. Events sync to the Google
// account like any event, so they're on the web, the watch and in Gemini too. And the coming
// weeks go to the core, so Bina can answer "what do I have tomorrow" (my_calendar).
//
// Each reminder series is one event: a repeating reminder is a repeating event (RRULE), set once,
// even though the core makes a new reminder each time one fires (they share `series`). What Bina
// put in the calendar is remembered here (event ids), and only those are ever changed or removed.

import { registerPlugin } from '@capacitor/core'
import { api, isNativeApp } from './api'
import { emit } from './bus'
import type { CalendarEvent, Reminder } from './protocol'

export type CalendarPermission = 'granted' | 'denied' | 'prompt' | 'unavailable'
export interface PhoneCalendar { id: number; name: string; account: string; google: boolean; primary: boolean }
interface Instance { event: number; title: string | null; begin: number; end: number; allDay: boolean; location: string | null; calendar: string | null; fromBina?: boolean }

const Cal = registerPlugin<{
  permission(): Promise<{ state: Exclude<CalendarPermission, 'unavailable'> }>
  request(): Promise<{ state: Exclude<CalendarPermission, 'unavailable'> }>
  calendars(): Promise<{ calendars: PhoneCalendar[] }>
  insert(o: { calendarId: number; title: string; description: string; start: number; minutes: number; rrule: string; alert: number; busy: boolean }): Promise<{ id: number; start: number }>
  update(o: { id: number; calendarId: number; title: string; start: number; minutes: number; repeating: boolean }): Promise<void>
  remove(o: { id: number }): Promise<{ removed: number }>
  events(o: { from: number; to: number }): Promise<{ events: Instance[] }>
}>('Calendar')

const CHOSEN = 'bina.calendar' // the calendar Bina writes to ({id, name, account}); absent: not connected
const PLACED = 'bina.calendar-events-v2' // series key -> the event Bina made for it
// v1 (the first build, 20.11) stored events at 1 January 1970 (a number lost on the way to Java):
// those are taken out of the calendar once, and their reminders placed again
const PLACED_V1 = 'bina.calendar-events'
const RRULE: Record<string, string> = { daily: 'FREQ=DAILY', weekly: 'FREQ=WEEKLY', monthly: 'FREQ=MONTHLY', yearly: 'FREQ=YEARLY' }
const BYDAY: Record<string, string> = { sun: 'SU', mon: 'MO', tue: 'TU', wed: 'WE', thu: 'TH', fri: 'FR', sat: 'SA' }

/** The calendar's rule for a repeat rule; '' for one the calendar shouldn't carry ("every 2 hours" would bury it). */
function rrule(rule: string): string {
  if (RRULE[rule]) return RRULE[rule]
  if (rule === 'workdays') return 'FREQ=WEEKLY;BYDAY=SU,MO,TU,WE,TH'
  const every = /^(daily|weekly|monthly)\/(\d+)$/.exec(rule)
  if (every) return `${RRULE[every[1]]};INTERVAL=${every[2]}`
  const days = /^days:([a-z,]+)$/.exec(rule)
  if (days) return `FREQ=WEEKLY;BYDAY=${days[1].split(',').map((d) => BYDAY[d]).filter(Boolean).join(',')}`
  return ''
}
interface Placed { event: number; start: number; repeat: string; revision?: number }

let queue: Promise<unknown> = Promise.resolve()
/** Run calendar work one job at a time (a sync, choosing or disconnecting a calendar): each reads
 *  what Bina placed, waits on Android, and writes it back. */
export function exclusive<T>(job: () => Promise<T>): Promise<T> {
  const run = queue.then(job, job)
  queue = run.catch(() => {})
  return run
}

function read<T>(key: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(key) ?? '') as T } catch { return fallback }
}
function write(key: string, value: unknown): void {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* private mode: it's redone next time */ }
}

export function chosenCalendar(): PhoneCalendar | null {
  return isNativeApp ? read<PhoneCalendar | null>(CHOSEN, null) : null
}

export async function calendarPermission(): Promise<CalendarPermission> {
  if (!isNativeApp) return 'unavailable'
  try { return (await Cal.permission()).state } catch { return 'unavailable' } // an older app without the plugin
}

export async function phoneCalendars(): Promise<PhoneCalendar[]> {
  return (await Cal.calendars()).calendars
}

/** Ask for the permission and pick the calendar: the main Google one unless the user chooses. */
export async function connectCalendar(): Promise<PhoneCalendar | CalendarPermission> {
  const { state } = await Cal.request()
  if (state !== 'granted') return state
  const all = await phoneCalendars()
  const pick = all.find((c) => c.google && c.primary) ?? all.find((c) => c.google) ?? all[0]
  if (!pick) return 'unavailable'
  write(CHOSEN, pick)
  return pick
}

export async function chooseCalendar(c: PhoneCalendar): Promise<void> {
  const before = chosenCalendar()
  if (before?.id === c.id) return
  await removePlaced() // what Bina put in the old calendar moves to the new one on the next sync
  write(CHOSEN, c)
}

/** Take back everything upcoming that Bina put in the calendar (past events stay, as history). */
async function removePlaced(): Promise<void> {
  const placed = read<Record<string, Placed>>(PLACED, {})
  for (const p of Object.values(placed)) {
    if (p.repeat || p.start > Date.now()) await Cal.remove({ id: p.event }).catch(() => {})
  }
  write(PLACED, {})
}

export async function disconnectCalendar(): Promise<void> {
  await removePlaced()
  try { localStorage.removeItem(CHOSEN) } catch { /* fine */ }
  await api.forgetCalendar().catch(() => {})
}

const keyOf = (r: Reminder) => String(r.series || r.id)
/** Reminders that go in the calendar: not a WhatsApp message to send (that one needs Bina's tap). */
const belongs = (r: Reminder) => !r.send_to && !r.task // a scheduled task runs on the computer: nothing to alert

/** Make the calendar match the core's reminders. Returns the ids of the reminders the calendar
 *  now alerts for, so the app doesn't alert for them a second time. */
export async function placeReminders(reminders: Reminder[]): Promise<Set<number>> {
  const cal = chosenCalendar()
  const covered = new Set<number>()
  if (!cal || (await calendarPermission()) !== 'granted') return covered
  const v1 = read<Record<string, Placed> | null>(PLACED_V1, null)
  if (v1) {
    for (const p of Object.values(v1)) await Cal.remove({ id: p.event }).catch(() => {})
    try { localStorage.removeItem(PLACED_V1) } catch { /* fine */ }
  }
  const placed = read<Record<string, Placed>>(PLACED, {})
  const alive = new Set(reminders.filter((r) => (r.state === 'pending' || r.state === 'fired') && belongs(r)).map(keyOf))
  // gone from the core: cancelled (take it out, if it's still ahead) or long past (leave it as history)
  for (const [key, p] of Object.entries(placed)) {
    if (alive.has(key)) continue
    if (p.repeat || p.start > Date.now()) await Cal.remove({ id: p.event }).catch(() => {})
    delete placed[key]
  }
  for (const r of reminders) {
    if (r.state !== 'pending' || !belongs(r) || r.due_at * 1000 <= Date.now()) continue
    const key = keyOf(r)
    const previous = placed[key]
    const revision = r.revision ?? 0
    if (previous && revision !== (previous.revision ?? 0)) {
      const start = r.repeat ? (r.repeat_anchor ? Math.round(r.repeat_anchor * 1000) : previous.start)
        : Math.round(r.due_at * 1000)
      try {
        // Only the event Bina created, in the selected calendar. A title edit keeps its original series start.
        await Cal.update({ id: previous.event, calendarId: cal.id, title: r.text, start,
          minutes: r.duration, repeating: !!r.repeat })
        placed[key] = { ...previous, start, revision }
      } catch { continue } // keep the mapping for the next sync and let the app's own reminder run
    }
    if (!placed[key]) {
      try {
        const start = Math.round(r.due_at * 1000)
        const made = await Cal.insert({
          calendarId: cal.id, title: r.text, description: 'נוסף על ידי בינה', start,
          minutes: r.duration || 0, rrule: rrule(r.repeat), alert: -1, busy: r.duration > 0, // Bina's own push alerts (21.11): not twice
        })
        if (made.start !== start) { // stored at another time: take it out, and Bina's notification stays
          await Cal.remove({ id: made.id }).catch(() => {})
          continue
        }
        placed[key] = { event: made.id, start, repeat: r.repeat, revision }
      } catch { continue } // the calendar refused: Bina's own notification still comes
    }
    covered.add(r.id)
  }
  write(PLACED, placed)
  return covered
}

const pad = (n: number) => String(n).padStart(2, '0')
const local = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
// an all-day event is stored at UTC midnight, whatever the phone's time zone
const utcDay = (d: Date, end: boolean) => `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${end ? '23:59' : '00:00'}`

/** Share the coming month (and yesterday) with the core, for my_calendar. */
export async function shareCalendar(): Promise<void> {
  const cal = chosenCalendar()
  if (!cal || (await calendarPermission()) !== 'granted') return
  const now = Date.now()
  const [before, after] = [new Date(now), new Date(now)]
  before.setDate(before.getDate() - 1)
  before.setHours(0, 0, 0, 0)
  after.setDate(after.getDate() + 31)
  after.setHours(0, 0, 0, 0)
  const placedEvents = new Set(Object.values(read<Record<string, Placed>>(PLACED, {})).map((p) => p.event))
  const { events } = await Cal.events({ from: before.getTime(), to: after.getTime() })
  const list: CalendarEvent[] = events.map((e) => ({
    title: (e.title ?? '').slice(0, 300),
    start: e.allDay ? utcDay(new Date(e.begin), false) : local(new Date(e.begin)),
    end: e.allDay ? utcDay(new Date(e.end - 1), true) : local(new Date(e.end)),
    all_day: e.allDay,
    location: (e.location ?? '').slice(0, 200),
    calendar: (e.calendar?.includes('@') ? 'Google' : e.calendar ?? '').slice(0, 100),
    from_bina: e.fromBina === true || placedEvents.has(e.event),
  }))
  // a Google account's main calendar is named after its email: the core doesn't need that
  await api.shareCalendar(cal.name.includes('@') ? 'Google' : cal.name, list)
  emit('bina:calendar-updated', null)
}
