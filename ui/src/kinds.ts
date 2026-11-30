// What kind of thing a reminder row is, in the one vocabulary (28.11): תזכורת, הודעה, משימה, שעון מעורר, אירוע.

import { IconBell, IconBrain, IconCalendar, IconMessage } from './icons'
import type { Reminder } from './protocol'

const timeFmt = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const dayFmt = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'numeric' })

/** A time today as HH:MM; another day with its date in front. */
export function when(ts: number): string {
  const d = new Date(ts * 1000)
  return d.toDateString() === new Date().toDateString() ? timeFmt.format(d) : `${dayFmt.format(d)} ${timeFmt.format(d)}`
}

export function kindWord(r: Reminder): string {
  if (r.task) return 'משימה'
  if (r.send_to) return 'הודעה'
  if (r.alarm) return 'שעון מעורר'
  if (r.duration) return 'אירוע ביומן'
  return 'תזכורת'
}

export function IconAlarmKind(r: Reminder) {
  if (r.task) return IconBrain
  if (r.send_to) return IconMessage
  if (r.duration) return IconCalendar
  return IconBell
}
