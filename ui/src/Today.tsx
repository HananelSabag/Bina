// "Bina's day": the third column on a wide screen (1280px and up, block C). What's coming up, what
// she remembers lately, the computer, and quick starts. Same glass as the sidebar; on narrower
// screens (and on the phone) it isn't rendered at all.

import { useEffect, useState } from 'react'
import { api } from './api'
import { repeatName } from './taskChat'
import { emit } from './bus'
import { useBina } from './context'
import { IconBell, IconGame, IconHeart, IconNote, IconPhone, IconShield } from './icons'
import type { Memory, Reminder, SystemInfo } from './protocol'

const DAY = 86_400_000
const HHMM = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit' })
const WEEKDAY = new Intl.DateTimeFormat('he-IL', { weekday: 'long' })
const DATE = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'numeric' })

/** "08:00", "מחר 08:00", "יום שני", "3.3": as short as it can be and still clear. */
function whenShort(ts: number, now = new Date()): string {
  const t = new Date(ts * 1000)
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const days = Math.floor((t.getTime() - start) / DAY)
  if (days === 0) return HHMM.format(t)
  if (days === 1) return `מחר ${HHMM.format(t)}`
  if (days < 7) return WEEKDAY.format(t)
  return DATE.format(t)
}


export function Today({ onMemory }: { onMemory: () => void }) {
  const { state, setGameMode } = useBina()
  const [reminders, setReminders] = useState<Reminder[] | null>(null)
  const [memories, setMemories] = useState<Memory[]>([])
  const [sys, setSys] = useState<SystemInfo | null>(null)
  const online = state.connection === 'open'

  useEffect(() => {
    if (!online) return
    api.reminders().then((rs) => setReminders(rs.filter((r) => r.state === 'pending').slice(0, 5))).catch(() => {})
  }, [state.reminderTick, online])
  useEffect(() => {
    if (online) api.memories().then((ms) => setMemories(ms.slice(0, 3))).catch(() => {})
  }, [state.suggestions, online])
  useEffect(() => {
    if (!online) return
    let live = true
    const load = () => { api.system().then((s) => { if (live) setSys(s) }).catch(() => {}) }
    load()
    const timer = setInterval(load, 20_000)
    return () => { live = false; clearInterval(timer) }
  }, [online])

  const m = state.model
  const g = sys?.gpu
  // device names come from the pairing screen ("Android · Bina app"): the phone is the Android one
  const phone = (sys?.online ?? []).some((n) => /android/i.test(n))
  return (
    <aside className="today glass" aria-label="היום של בינה">
      <h2 className="today-h">היום של בינה</h2>

      <section className="today-card">
        <div className="today-k"><IconBell width={13} height={13} />קרוב</div>
        {reminders === null ? <div className="today-empty">רגע…</div> : reminders.length === 0 ? (
          <div className="today-empty">אין תזכורות קרובות</div>
        ) : reminders.map((r) => (
          <div key={r.id} className="today-item">
            <span className="today-w">{whenShort(r.due_at)}</span>
            <span className="today-t" dir="auto">{r.text}{r.repeat ? <i> · {repeatName(r.repeat)}</i> : null}{r.send_to ? <i> · וואטסאפ</i> : null}</span>
          </div>
        ))}
      </section>

      <section className="today-card">
        <div className="today-k"><IconHeart width={13} height={13} />זוכרת</div>
        {memories.length === 0 ? <div className="today-empty">הזיכרון עוד ריק</div>
          : memories.map((x) => <div key={x.id} className="today-item"><span className="today-t" dir="auto">{x.text}</span></div>)}
        {!!state.suggestions && (
          <button className="today-link" onClick={onMemory}>{state.suggestions === 1 ? 'הצעה אחת מחכה לך' : `${state.suggestions} הצעות מחכות לך`}</button>
        )}
      </section>

      <section className="today-card">
        <div className="today-k"><IconShield width={13} height={13} />המחשב</div>
        <div className="today-item">
          <span className="today-w">מודל</span>
          <span className="today-t" dir="auto">{m?.game_mode ? 'מצב משחק: הכרטיס פנוי למשחק'
            : m?.state === 'ready' ? `${m.profile} · מוכנה` : m?.state === 'loading' ? `טוענת את ${m.profile}…` : 'לא טעון'}</span>
        </div>
        {g && (
          <div className="today-item">
            <span className="today-w">GPU</span>
            <span className="today-t num">{(g.used_mib / 1024).toFixed(1)} / {(g.total_mib / 1024).toFixed(0)} GB · {g.temp_c}°</span>
          </div>
        )}
        <div className="today-item">
          <span className="today-w"><IconPhone width={13} height={13} /></span>
          <span className="today-t">{phone ? 'הטלפון מחובר' : 'הטלפון לא מחובר עכשיו'}</span>
        </div>
      </section>

      <div className="today-quick">
        <button onClick={() => emit('bina:compose', 'תעשי צילום מסך')}>צילום מסך</button>
        <button onClick={() => void setGameMode(!m?.game_mode)} aria-pressed={!!m?.game_mode}>
          <IconGame width={14} height={14} />{m?.game_mode ? 'לצאת ממצב משחק' : 'מצב משחק'}
        </button>
        <button onClick={() => emit('bina:compose', 'תרשמי לי: ')}><IconNote width={14} height={14} />הערה</button>
        <button onClick={() => emit('bina:compose', 'תזכירי לי ')}><IconBell width={14} height={14} />תזכורת</button>
      </div>
    </aside>
  )
}
