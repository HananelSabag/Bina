// Android schedules synced reminders itself. The core sends a fallback push to phones that have
// not confirmed that reminder. WhatsApp drafts and tasks still run on the computer.

import { registerPlugin } from '@capacitor/core'
import { LocalNotifications, type Schedule } from '@capacitor/local-notifications'
import { api, isNativeApp } from './api'
import { emit, taskTarget } from './bus'
import { exclusive, placeReminders, shareCalendar } from './calendar'
import type { Approval, Reminder } from './protocol'

const REMINDERS = 'reminders-v2'
const APPROVALS = 'approvals-v1'
const VERSION = 5 // 5 (26.11): reminders carry the "done / snooze" buttons
const REMINDER_ACTIONS = 'bina-reminder'
const ALARM_AHEAD = 800_000 // ids of "tap to set tomorrow's alarm" notifications
const LOCAL_REMINDER = 1_000_000
const HOUR = 3_600_000
const MAX_LOCAL_REMINDERS = 64
const SCHEDULE_LEAD = 30_000

let ready: Promise<void> | null = null
let actionListener: Promise<unknown> | null = null

export type PermissionState = 'granted' | 'denied' | 'prompt' | 'unavailable'

export async function notificationPermission(): Promise<PermissionState> {
  if (!isNativeApp) return 'unavailable'
  const p = await LocalNotifications.checkPermissions()
  return p.display === 'granted' ? 'granted' : p.display === 'denied' ? 'denied' : 'prompt'
}

/** Ask Android for permission (once it's denied, only the app's system settings can turn it back on). */
export async function askNotifications(): Promise<PermissionState> {
  if (!isNativeApp) return 'unavailable'
  const p = await LocalNotifications.requestPermissions()
  return p.display === 'granted' ? 'granted' : p.display === 'denied' ? 'denied' : 'prompt'
}

async function setUp(): Promise<boolean> {
  const { value } = await LocalNotifications.areEnabled()
  if (!value) return false
  ready ??= (async () => {
    await LocalNotifications.createChannel({
      id: REMINDERS, name: 'תזכורות', description: 'תזכורות שביקשת מבינה', importance: 5, visibility: 1,
      vibration: true, lights: true, lightColor: '#F3B664',
    })
    await LocalNotifications.createChannel({
      id: APPROVALS, name: 'בקשות אישור', description: 'בינה מחכה לאישור שלך', importance: 5, visibility: 1, vibration: true,
    })
    // buttons on a reminder (26.11): done right from the notification, or again in ten minutes
    await LocalNotifications.registerActionTypes({ types: [{ id: REMINDER_ACTIONS, actions: [
      { id: 'done', title: 'בוצע ✓' }, { id: 'snooze', title: 'עוד 10 דק׳' }] }] })
  })().catch((error) => { ready = null; throw error })
  await ready
  return true
}

export function startReminderActions(): void {
  if (!isNativeApp) return
  actionListener ??= LocalNotifications.addListener('localNotificationActionPerformed', ({ actionId, notification }) => {
    const data = notification.extra
    const id = Number(data?.reminder)
    if (id && (actionId === 'done' || actionId === 'snooze')) {
      // the core marks the series' follow-ups too; a failure here leaves the banner in the app to do it
      void (actionId === 'done' ? api.reminderDone(id) : api.reminderSnooze(id, 10)).catch(() => {})
      return
    }
    if (data?.screen === 'tasks' || data?.section === 'tasks' || data?.reminder) {
      emit('bina:tasks', taskTarget('reminder', data.reminder ?? data.reminder_id ?? data.id))
    } else if (data?.screen === 'inbox') emit('bina:inbox', null)
  }).catch(() => { actionListener = null })
}

export function clearLocalReminders(): Promise<void> {
  if (!isNativeApp) return Promise.resolve()
  return exclusive(async () => {
    const { notifications } = await LocalNotifications.getPending()
    const own = notifications.filter((n) => n.extra?.due_at !== undefined).map(({ id }) => ({ id }))
    if (own.length) await LocalNotifications.cancel({ notifications: own })
  })
}

const Alarm = registerPlugin<{ set(o: { hour: number; minute: number; message: string; days?: number[] }): Promise<void> }>('Alarm')
const ALARMS_KEY = 'bina.alarms-set'

/** A daily or weekly alarm (or on set weekdays) is one repeating alarm in the Clock app, set once for the series. */
const repeatsInClock = (r: Reminder) => ['daily', 'weekly', 'workdays'].includes(r.repeat) || r.repeat.startsWith('days:')
const CLOCK_DAY: Record<string, number> = { sun: 1, mon: 2, tue: 3, wed: 4, thu: 5, fri: 6, sat: 7 } // java.util.Calendar

function clockDays(r: Reminder, at: Date): number[] | undefined {
  if (r.repeat === 'daily') return [1, 2, 3, 4, 5, 6, 7]
  if (r.repeat === 'weekly') return [at.getDay() + 1]
  if (r.repeat === 'workdays') return [1, 2, 3, 4, 5]
  if (r.repeat.startsWith('days:')) return r.repeat.slice(5).split(',').map((d) => CLOCK_DAY[d]).filter(Boolean)
  return undefined
}
const alarmKey = (r: Reminder) => (repeatsInClock(r) ? `s${r.series || r.id}` : `${r.id}@${r.due_at}`)

/** Reminders marked "alarm" get a real alarm in the Clock app. Android's alarm intent takes an hour
 *  and a minute (the next time that comes around), not a date: a one-off alarm is set once it's
 *  within a day, a daily or weekly one right away, as a repeating alarm. Returns the alarms still
 *  too far ahead to set. */
async function setAlarms(upcoming: Reminder[]): Promise<Reminder[]> {
  let done: string[] = []
  try { done = JSON.parse(localStorage.getItem(ALARMS_KEY) ?? '[]') } catch { /* fresh */ }
  const later: Reminder[] = []
  // setting an alarm opens the Clock app's intent, and Android silently blocks that from an app in
  // the background (review 20.11: it was then marked "set" and never tried again): only in front
  const inFront = document.visibilityState === 'visible'
  for (const r of upcoming) {
    if (!r.alarm || done.includes(alarmKey(r))) continue
    const at = new Date(r.due_at * 1000)
    if (!repeatsInClock(r) && at.getTime() - Date.now() >= 24 * HOUR) { later.push(r); continue }
    if (!inFront) continue // the next time the app is opened
    const days = clockDays(r, at)
    try {
      await Alarm.set({ hour: at.getHours(), minute: at.getMinutes(), message: r.text.slice(0, 60), days })
      done.push(alarmKey(r))
    } catch { /* retry on the next foreground sync */ }
  }
  try { localStorage.setItem(ALARMS_KEY, JSON.stringify(done.slice(-50))) } catch { /* fine */ }
  return later
}

interface Wanted { id: number; title: string; body: string; schedule: Schedule; due: number; reminder?: number }
interface LocalExtra { due_at?: number; v?: number; reminder?: number }

const hhmm = (ts: number) => new Date(ts * 1000).toLocaleTimeString('he-IL', { hour: '2-digit', minute: '2-digit' })

/** Make the phone match the core's reminders: the calendar (when connected), alarms in the Clock
 *  app, and Bina's own notifications for whatever neither of them alerts for. */
export function syncReminders(reminders: Reminder[]): Promise<void> {
  // one at a time: two overlapping runs would both see a reminder as not yet in the calendar
  return isNativeApp ? exclusive(() => sync(reminders)) : Promise.resolve()
}

async function sync(reminders: Reminder[]): Promise<void> {
  const now = Date.now()
  const upcoming = reminders.filter((r) => r.state === 'pending' && r.due_at * 1000 > now && !r.task && !r.send_to)
  const later = await setAlarms(upcoming)
  try { await syncNotifications(upcoming, later, now) } finally {
    try { await placeReminders(reminders) } catch { /* the calendar is optional */ }
    void shareCalendar().catch(() => { /* next sync */ })
  }
}

async function syncNotifications(upcoming: Reminder[], later: Reminder[], now: number): Promise<void> {
  // A failed lookup can be a dropped connection or an older core serving its HTML shell.
  // Only a positive reply permits new alarms. A failed lookup can't invalidate an existing one.
  const supportsLocal = await api.localReminderSupport()
    .then((r) => typeof r?.enabled === 'boolean' ? r.enabled : null, () => null)
  const { notifications: scheduled } = await LocalNotifications.getPending()
  const enabled = await setUp()
  const exact = enabled && (await LocalNotifications.checkExactNotificationSetting()).exact_alarm === 'granted'
  const channel = enabled ? (await LocalNotifications.listChannels()).channels.find((c) => c.id === REMINDERS) : undefined
  const canSchedule = exact && !!channel?.importance
  const wanted: Wanted[] = []
  if (canSchedule) {
    if (supportsLocal) {
      const regular = upcoming.filter((r) => !r.alarm).sort((a, b) => a.due_at - b.due_at).slice(0, MAX_LOCAL_REMINDERS)
      for (const r of regular) {
        const at = new Date(r.due_at * 1000)
        wanted.push({ id: LOCAL_REMINDER + r.id, reminder: r.id, title: r.nag_of ? 'בינה · עדיין מחכה לך ✓' : 'בינה · תזכורת', body: r.text,
          due: r.due_at, schedule: { at, allowWhileIdle: true } })
      }
    }
    // The evening before a distant Clock alarm, offer to set it while the app is open.
    for (const r of later) {
      const at = r.due_at * 1000 - 12 * HOUR
      if (at > now) wanted.push({ id: ALARM_AHEAD + (r.id % 99_999), title: 'שעון מעורר מבינה',
        body: `נגיעה כאן מכוונת את השעון ל-${hhmm(r.due_at)}: ${r.text}`, schedule: { at: new Date(at), allowWhileIdle: true }, due: r.due_at })
    }
  }

  const want = new Map(wanted.map((w) => [w.id, w]))
  const stale = scheduled.filter((n) => {
    const extra = n.extra as LocalExtra | undefined
    if (extra?.due_at === undefined) return false // unrelated notifications (e.g. an approval)
    // A one-shot notification may already be in Android's shade or awaiting Doze delivery. Leave
    // it there after the core fires; Capacitor lists both scheduled and displayed items here.
    const due = extra.due_at * 1000
    if (extra.reminder && extra.v === VERSION && due <= now && now - due < 24 * HOUR) return false
    if (canSchedule && supportsLocal === null && extra.reminder && extra.v === VERSION &&
        upcoming.some((r) => !r.alarm && r.id === extra.reminder && r.due_at === extra.due_at)) return false
    const next = want.get(n.id)
    return next?.due !== extra.due_at || extra.v !== VERSION || (next && next.body !== n.body)
  })
  if (stale.length) await LocalNotifications.cancel({ notifications: stale.map((n) => ({ id: n.id })) })
  const have = new Set(scheduled.filter((n) => !stale.includes(n)).map((n) => n.id))
  const add = wanted.filter((w) => !have.has(w.id) && (!w.reminder || w.due * 1000 - Date.now() >= SCHEDULE_LEAD))
  if (add.length) {
    await LocalNotifications.schedule({ notifications: add.map((w) => ({
      id: w.id, title: w.title, body: w.body, channelId: REMINDERS, schedule: w.schedule, isExactMandatory: true,
      ...(w.reminder && { actionTypeId: REMINDER_ACTIONS }),
      extra: { due_at: w.due, v: VERSION, reminder: w.reminder, ...(w.reminder && { screen: 'tasks' }) },
    })) }).catch(() => { /* keep FCM fallback for items Android could not schedule */ })
  }
  if (supportsLocal) {
    const { notifications } = await LocalNotifications.getPending()
    const confirmed = notifications.flatMap((n) => {
      const extra = n.extra as LocalExtra | undefined
      if (!canSchedule || !extra?.reminder || extra.due_at === undefined || extra.v !== VERSION) return []
      // Keep a due entry in the report briefly while the core dispatches the fallback push.
      if (extra.due_at * 1000 < now - SCHEDULE_LEAD) return []
      return [{ id: extra.reminder, due_at: extra.due_at }]
    }).slice(0, MAX_LOCAL_REMINDERS)
    await api.reportLocalReminders(confirmed)
  }
}

/** Bina is waiting for an approval and the app is in the background: tell the phone now. */
export async function notifyApproval(a: Approval): Promise<void> {
  if (!isNativeApp || document.visibilityState === 'visible') return
  if (!(await setUp())) return
  await LocalNotifications.schedule({
    notifications: [{ id: 900_000 + (parseInt(a.id.slice(0, 6), 16) % 99_999), title: 'בינה מבקשת אישור',
      body: [a.title, ...a.lines].join(' · ').slice(0, 200), channelId: APPROVALS }],
  })
}
