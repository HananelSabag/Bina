// Today (28.11): the first screen on the phone and the side column on the laptop. What waits for you (one note
// open, the rest peeking), what's next today, and the laptop one tap away.

import { useEffect, useState } from 'react'
import { api } from './api'
import { emit } from './bus'
import { useBina } from './context'
import { IconAlarmKind, kindWord, when } from './kinds'
import { IconSpark } from './icons'
import { LaptopTiles } from './Laptop'
import { NoteStack } from './Note'
import { ShortcutChips } from './ToolsView'
import type { Reminder } from './protocol'
import type { Tab } from './Shell'
import { repeatName } from './taskChat'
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

export function Home({ waiting, onTab }: { waiting: ReturnType<typeof useWaiting>; onTab: (t: Tab) => void }) {
  const next = useNext()
  const name = useOwnerName()
  const [hello] = useState(() => greeting(new Date().getHours()))
  const count = waiting.items.length
  const today = next?.length && next[0].due_at < dayStart() + 86400
  return (
    <div className="home">
      <p className="home-hello">{hello}{name && <>, <b>{name}</b></>}</p>
      <h2 className="home-h">מחכה לך{count > 0 && <span className="home-count">{count}</span>}</h2>
      <NoteStack items={waiting.items} onHide={waiting.hide} onRead={waiting.markRead} />
      <ShortcutChips />

      <h2 className="home-h">{today || next === null ? 'בהמשך היום' : 'הבא בתור'}<span className="sp" />
        <button type="button" className="home-link" onClick={() => onTab('plan')}>כל הלו״ז</button></h2>
      {next === null ? <p className="home-quiet">טוענת…</p> : next.length === 0 ? <p className="home-quiet">שום דבר לא מתוזמן.</p> : (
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
