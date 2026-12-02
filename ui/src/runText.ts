// A run's result in plain Hebrew words: what "העתקה" copies and what goes on to another tool. The same facts as the
// view (Outcome.tsx), never the English text written for the model when there's anything better.

import type { ToolData, ToolRun } from './protocol'

const clock = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const dayName = new Intl.DateTimeFormat('he-IL', { weekday: 'long', day: 'numeric', month: 'numeric' })
const dated = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

const midnight = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86_400_000

/** A local "YYYY-MM-DD" (or longer) as a day: היום, מחר, or its name and date. */
export function dayWord(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00`)
  const diff = midnight(d) - midnight(new Date())
  return diff === 0 ? 'היום' : diff === 1 ? 'מחר' : diff === -1 ? 'אתמול' : dayName.format(d)
}
export const atDate = (seconds: number) => dated.format(new Date(seconds * 1000))

export function ago(seconds: number, now = Date.now() / 1000): string {
  const s = Math.max(0, now - seconds)
  if (s < 60) return 'עכשיו'
  if (s < 3600) return `לפני ${Math.floor(s / 60)} דק׳`
  const d = new Date(seconds * 1000)
  const diff = midnight(new Date(now * 1000)) - midnight(d)
  if (diff === 0) return `היום ${clock.format(d)}`
  if (diff === 1) return `אתמול ${clock.format(d)}`
  return `${d.getDate()}.${d.getMonth() + 1} ${clock.format(d)}`
}

export function sizeWords(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 2 ** 20) return `${Math.round(bytes / 1024)} KB`
  return bytes < 2 ** 30 ? `${(bytes / 2 ** 20).toFixed(1)} MB` : `${(bytes / 2 ** 30).toFixed(1)} GB`
}

export function elapsed(from: number, to = Date.now() / 1000): string {
  const s = Math.max(0, Math.round(to - from))
  return s < 60 ? `${s} שנ׳` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} דק׳`
}

export interface AgendaDay { day: string; events: { time: string; title: string; location: string }[] }

/** The calendar by day. An event that began before the range shows on its first day. */
export function agenda(d: Extract<ToolData, { kind: 'calendar' }>): AgendaDay[] {
  const days = new Map<string, AgendaDay>()
  for (const e of d.events) {
    const began = e.start.slice(0, 10)
    const day = began < d.start ? d.start : began
    const time = e.all_day ? 'כל היום' : began < d.start ? 'כבר התחיל' : e.start.slice(11, 16)
    const at = days.get(day) ?? { day, events: [] }
    at.events.push({ time, title: e.title || 'אירוע ללא שם', location: e.location })
    days.set(day, at)
  }
  return [...days.values()].sort((a, b) => a.day.localeCompare(b.day))
}

function dataText(d: ToolData): string | null {
  switch (d.kind) {
    case 'note': return [d.item.title, d.item.text].filter(Boolean).join('\n')
    case 'notes': return d.items.map((n) => [n.title, n.text].filter(Boolean).join(': ')).join('\n\n')
    case 'memory': return d.item.text
    case 'memories': return d.items.map((m) => `- ${m.text}`).join('\n')
    case 'reminder': return [d.title, [d.when, d.repeat].filter(Boolean).join(', '), d.to ? `אל ${d.to}` : ''].filter(Boolean).join('\n')
    case 'calendar': return agenda(d).map((x) => `${dayWord(x.day)}\n${x.events.map((e) => `- ${e.time} ${e.title}${e.location ? ` (${e.location})` : ''}`).join('\n')}`).join('\n\n')
    case 'files': return d.items.map((f) => f.path).join('\n')
    case 'text': return d.text
    case 'search': return [...d.news, ...d.wiki].map((x) => [x.title, x.snippet, x.url].filter(Boolean).join('\n')).join('\n\n')
    case 'page': return `${d.title}\n${d.url}\n\n${d.text}`
    case 'weather': return [`${d.place}: ${Math.round(d.now.temp)}°, מרגיש כמו ${Math.round(d.now.feels)}°, ${d.now.text}`,
      ...d.days.map((x) => `${dayWord(x.date)}: ${Math.round(x.min)}°–${Math.round(x.max)}°, ${x.text}${x.rain ? `, ${x.rain}% גשם` : ''}`)].join('\n')
    case 'mails': return d.items.map((m) => `${m.subject}\n${m.from}, ${m.date}`).join('\n\n')
    case 'mail': return `${d.subject}\n${d.from}, ${d.date}\n\n${d.text}`
    case 'command': return d.out
    default: return null // the computer's state, and kinds this build doesn't know: the text the core wrote
  }
}

export function plainText(r: ToolRun): string {
  const said = r.data ? dataText(r.data) : null
  return (said ?? r.out ?? '').trim() || r.display
}
