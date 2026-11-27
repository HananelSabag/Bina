
const taskPrefix = 'משימה · '
const scheduledPrefix = 'משימה קבועה:'

/** The simple choices in a form; repeatName() reads any rule the core stores. */
export const taskRepeatNames: Record<string, string> = {
  '': 'פעם אחת',
  daily: 'כל יום',
  workdays: 'בימי חול (א׳–ה׳)',
  weekly: 'כל שבוע',
  monthly: 'כל חודש',
  yearly: 'כל שנה',
}

const HE_DAYS: Record<string, string> = { sun: 'א׳', mon: 'ב׳', tue: 'ג׳', wed: 'ד׳', thu: 'ה׳', fri: 'ו׳', sat: 'שבת' }
const ORDER = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat']

/** A stored repeat rule in plain Hebrew (the same words as repeat_label in core/bina/tools/reminders.py). */
export function repeatName(rule: string): string {
  if (rule in taskRepeatNames) return taskRepeatNames[rule]
  let m = /^(daily|weekly|monthly)\/(\d+)$/.exec(rule)
  if (m) {
    const n = Number(m[2])
    const [one, two, many] = m[1] === 'daily' ? ['כל יום', 'כל יומיים', 'ימים'] : m[1] === 'weekly'
      ? ['כל שבוע', 'כל שבועיים', 'שבועות'] : ['כל חודש', 'כל חודשיים', 'חודשים']
    return n === 1 ? one : n === 2 ? two : `כל ${n} ${many}`
  }
  m = /^days:([a-z,]+)$/.exec(rule)
  if (m) {
    const names = ORDER.filter((d) => m![1].split(',').includes(d)).map((d) => HE_DAYS[d])
    return names.length === 1 ? `בכל יום ${names[0]}` : `בימים ${names.slice(0, -1).join(', ')} ו-${names[names.length - 1]}`
  }
  m = /^hours\/(\d+)@(\d\d:\d\d)-(\d\d:\d\d)$/.exec(rule)
  if (m) {
    const n = Number(m[1])
    return `${n === 1 ? "כל שעה" : n === 2 ? "כל שעתיים" : `כל ${n} שעות`}, ⁦${m[2]}–${m[3]}⁩`
  }
  return rule
}

export interface TaskBrief {
  intent: 'create' | 'change' | 'run'
  title: string
  kind: string
  at?: number
  repeat?: string
  recipient?: string
}

export function scheduledTaskTitle(title: string): string {
  return title.startsWith(scheduledPrefix) ? title.slice(scheduledPrefix.length).trim() : ''
}

export function taskPrompt(text: string): string {
  return taskPrefix + text
}

export function taskDisplayText(text: string): string {
  return text.startsWith(taskPrefix) ? text.slice(taskPrefix.length) : text
}

export function isDedicatedTaskChat(title: string): boolean {
  return title.startsWith(taskPrefix)
}

/** The core uses the first request as the title, so this classification travels across devices. */
export function isTaskChat(title: string): boolean {
  return isDedicatedTaskChat(title) || title.startsWith(scheduledPrefix) || title === 'הפעולות של בינה'
}
