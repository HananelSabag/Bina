// Bina's state in one word and one line (28.11): the header, the laptop rail and the status sheet all say it
// the same way, and the rosette follows it.

import type { RosetteState } from './Rosette'
import type { State } from './state'
import { displayModel } from './text'

export interface StatusWords { word: string; line: string; rosette: RosetteState; problem: boolean }

export function statusOf(s: State): StatusWords {
  if (s.connection !== 'open') {
    return s.connection === 'connecting'
      ? { word: 'מתחברת', line: 'מתחברת למחשב…', rosette: 'loading', problem: false }
      : { word: 'אין חיבור', line: 'המחשב לא עונה. מנסה שוב.', rosette: 'off', problem: true }
  }
  const m = s.model
  if (!m) return { word: 'רגע', line: '', rosette: 'loading', problem: false }
  const name = displayModel(m.profile ?? '')
  if (m.game_mode) return { word: 'מצב משחק', line: 'המודל ירד מהכרטיס. תזכורות והודעות ממשיכות.', rosette: 'off', problem: false }
  if (m.state === 'off' && m.detail?.startsWith('הכרטיס תפוס')) return { word: 'מחכה לכרטיס', line: m.detail, rosette: 'off', problem: false }
  if (Object.keys(s.drafts).length) return { word: 'כותבת', line: `${name} · תשובה בדרך`, rosette: 'thinking', problem: false }
  switch (m.state) {
    case 'ready': return { word: 'מוכנה', line: name, rosette: 'ready', problem: false }
    case 'loading': return { word: 'נטענת', line: `${name} לזיכרון`, rosette: 'loading', problem: false }
    case 'error': return { word: 'תקלה', line: m.detail ?? `${name} לא נטען`, rosette: 'off', problem: true }
    default: return { word: 'לא טעונה', line: 'נגיעה לבחירת מודל', rosette: 'off', problem: false }
  }
}
