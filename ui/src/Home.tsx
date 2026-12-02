// Today (28.11): the first screen on the phone and the side column on the laptop. What waits for you (one note
// open, the rest peeking), what's next today, and the laptop one tap away.

import { useEffect, useState } from 'react'
import { api } from './api'
import { emit } from './bus'
import { ConnectionNote } from './ConnectionNote'
import { useBina } from './context'
import { IconAlarmKind, kindWord, when } from './kinds'
import { IconChevron, IconHeart, IconSpark } from './icons'
import { LaptopTiles } from './Laptop'
import { NoteStack } from './Note'
import { Rosette } from './Rosette'
import { elapsed } from './runText'
import { activeRuns, runLine, runTitle } from './runs'
import { ShortcutChips } from './ToolsView'
import type { Reminder } from './protocol'
import type { Tab } from './Shell'
import { isTaskChat, repeatName, scheduledTaskTitle, taskDisplayText } from './taskChat'
import type { useWaiting } from './waiting'

const dayStart = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime() / 1000 }

function useNext(): Reminder[] | null {
  const { state } = useBina()
  const [list, setList] = useState<Reminder[] | null>(null)
  const online = state.connection === 'open'
  useEffect(() => {
    if (!online) return
    let live = true
    const load = () => {
      api.reminders().then((rows) => {
        if (!live) return
        const start = dayStart()
        const pending = rows.filter((r) => r.state === 'pending').sort((a, b) => a.due_at - b.due_at)
        const today = pending.filter((r) => r.due_at < start + 86400)
        setList(today.length ? today.slice(0, 5) : pending.slice(0, 2))
      }, () => {})
    }
    load()
    const onShow = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', onShow)
    const t = setInterval(load, 60_000)
    return () => { live = false; clearInterval(t); document.removeEventListener('visibilitychange', onShow) }
  }, [online, state.reminderTick])
  return list
}

/** His name, as he wrote it in "about me" ("קוראים לי …" / "My name is …"): read at runtime, never in the code. */
function useOwnerName(): string {
  const { state } = useBina()
  const [name, setName] = useState('')
  const online = state.connection === 'open'
  useEffect(() => {
    if (!online) return
    let live = true
    api.profile().then((p) => {
      const m = p.text.split('\n').filter((l) => !l.trimStart().startsWith('#')).join('\n')
        .match(/(?:קוראים לי|שמי|השם שלי(?: הוא)?|my name is)\s+([^\s.,;:!?]+)/i)
      if (live) setName(m?.[1] ?? '')
    }, () => {})
    return () => { live = false }
  }, [online])
  return name
}

function greeting(hour: number): string {
  return hour < 5 ? 'לילה טוב' : hour < 12 ? 'בוקר טוב' : hour < 17 ? 'צהריים טובים' : hour < 21 ? 'ערב טוב' : 'לילה טוב'
}

/** What Bina is doing right now, wherever it was started: tools, and answers being written. */
function RunningNow({ onTab }: { onTab: (t: Tab) => void }) {
  const { state, open } = useBina()
  const runs = activeRuns(state.runs)
  const chats = Object.keys(state.drafts).map((id) => ({ id, title: state.conversations.find((c) => c.id === id)?.title ?? '' }))
  const count = runs.length + chats.length
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!count) return
    const t = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(t)
  }, [count])
  if (!count) return null
  return <section aria-label="רצים עכשיו">
    <h2 className="home-h">רצים עכשיו<span className="home-count">{count}</span></h2>
    <div className="rows">
      {runs.map((r) => <button type="button" key={r.id} className="row running" onClick={() => emit('bina:run', r.id)}>
        <Rosette state="thinking" size={30} />
        <span className="row-main"><b dir="auto">{runTitle(r).slice(0, 90)}</b><small>{[r.text && r.title, runLine(r)].filter(Boolean).join(' · ')}</small></span>
        <time className="row-time">{elapsed(r.created_at, Math.max(now, r.created_at))}</time>
      </button>)}
      {chats.map(({ id, title }) => <button type="button" key={id} className="row running" onClick={() => {
        if (isTaskChat(title)) emit('bina:task-chat', id)
        else { void open(id); onTab('chat') }
      }}>
        <Rosette state="thinking" size={30} />
        <span className="row-main"><b dir="auto">{scheduledTaskTitle(title) || taskDisplayText(title) || 'שיחה'}</b><small>{scheduledTaskTitle(title) ? 'משימה קבועה רצה' : 'בינה כותבת תשובה'}</small></span>
        <IconChevron className="row-go" width={16} height={16} aria-hidden />
      </button>)}
    </div>
  </section>
}

export function Home({ waiting, onTab }: { waiting: ReturnType<typeof useWaiting>; onTab: (t: Tab) => void }) {
  const next = useNext()
  const { state } = useBina()
  const online = state.connection === 'open'
  const suggestions = state.suggestions ?? 0
  const name = useOwnerName()
  const [hello] = useState(() => greeting(new Date().getHours()))
  const count = waiting.items.length
  const today = next?.length && next[0].due_at < dayStart() + 86400
  return (
    <div className="home">
      <p className="home-hello">{hello}{name && <>, <b>{name}</b></>}</p>
      <ConnectionNote />
      <RunningNow onTab={onTab} />
      <h2 className="home-h">מחכה לך{count > 0 && <span className="home-count">{count}</span>}</h2>
      <NoteStack items={waiting.items} onHide={waiting.hide} onRead={waiting.markRead} />
      {suggestions > 0 && <button type="button" className="row suggest" onClick={() => emit('bina:settings', 'memory')}>
        <span className="row-kind"><IconHeart width={17} height={17} aria-hidden /></span>
        <span className="row-main"><b>{suggestions === 1 ? 'בינה מציעה לזכור משהו עליך' : `בינה מציעה לזכור ${suggestions} דברים עליך`}</b><small>לאשר או לדחות</small></span>
        <IconChevron className="row-go" width={16} height={16} aria-hidden />
      </button>}
      <ShortcutChips />

      <h2 className="home-h">{today || next === null ? 'בהמשך היום' : 'הבא בתור'}<span className="sp" />
        <button type="button" className="home-link" onClick={() => onTab('plan')}>כל הלו״ז</button></h2>
      {next === null ? <p className="home-quiet">{online ? 'טוענת…' : 'הלו״ז יופיע כשיהיה חיבור.'}</p> : next.length === 0 ? <p className="home-quiet">שום דבר לא מתוזמן.</p> : (
        <div className="rows">
          {next.map((r) => {
            const Icon = IconAlarmKind(r)
            return <button type="button" key={r.id} className="row" onClick={() => emit('bina:tasks', { kind: 'reminder', id: r.id })}>
              <time>{when(r.due_at)}</time>
              <span className="row-main"><b dir="auto">{r.text}</b>
                <small>{[kindWord(r), r.repeat && repeatName(r.repeat), r.nag ? 'עד שתסמן בוצע' : ''].filter(Boolean).join(' · ')}</small></span>
              <span className="row-kind"><Icon width={17} height={17} aria-hidden /></span>
            </button>
          })}
        </div>
      )}

      <h2 className="home-h">המחשב<span className="sp" />
        <button type="button" className="home-link" onClick={() => onTab('tools')}>כל הכלים</button></h2>
      <LaptopTiles />
      <button type="button" className="claude-tile slim" onClick={() => emit('bina:tool', 'ask_claude')}>
        <IconSpark width={22} height={22} aria-hidden /><span><b>Claude</b><small>שאלה או משימה מורכבת, ישר אליו</small></span>
      </button>
    </div>
  )
}
