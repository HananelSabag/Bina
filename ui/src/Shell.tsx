// The app's frame (28.11, security print). Four places instead of seven concepts:
//   היום  — what waits for you, what's next, the laptop (the first screen on the phone; a side column on a wide window)
//   שיחה  — the chat
//   לו״ז  — everything time-based, by day
//   מחשב  — reaching the laptop, and Bina's state
// The phone gets a tab bar; a wide window gets a rail with the conversations. Bina's state is one line in the
// header (the full control room stays on the computer).

import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useId, useState } from 'react'
import { isNativeApp } from './api'
import { useBack } from './back'
import { listen, type TaskTarget } from './bus'
import { Chat, ModelChoices } from './Chat'
import { useBina } from './context'
import { Home } from './Home'
import { IconChat, IconClock, IconGear, IconLaptop, IconMoon, IconPhone, IconPlus, IconSearch, IconSpark, IconSun, IconToday, IconTrash, IconX } from './icons'
import type { ConversationSummary } from './protocol'
import { Rosette } from './Rosette'
import { statusOf } from './status'
import { isTaskChat, type TaskBrief } from './taskChat'
import { Tasks } from './Tasks'
import { ToolSheet } from './ToolSheet'
import { ToolsView } from './ToolsView'
import { type ToolOpen, useTools } from './tools'
import { useWaiting } from './waiting'
import './shell.css'

// 30.11: tools first ("I want to use tools, reminders, automations; chat almost doesn't interest me"): the chat is last
export type Tab = 'today' | 'tools' | 'plan' | 'chat'

const TABS: { id: Tab; label: string; Icon: typeof IconToday }[] = [
  { id: 'today', label: 'היום', Icon: IconToday },
  { id: 'tools', label: 'כלים', Icon: IconSpark },
  { id: 'plan', label: 'לו״ז', Icon: IconClock },
  { id: 'chat', label: 'שיחה', Icon: IconChat },
]

const DAY = 86_400_000

function groupLabel(ts: number, now: Date): string {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const t = ts * 1000
  if (t >= start) return 'היום'
  if (t >= start - DAY) return 'אתמול'
  if (t >= start - 7 * DAY) return 'השבוע'
  return new Date(t).toLocaleDateString('he-IL', { month: 'long', year: 'numeric' })
}

function Conversations({ onPick, onSearch }: { onPick: () => void; onSearch: () => void }) {
  const { state, open, remove } = useBina()
  const [now] = useState(() => new Date()) // day groups as of opening the list
  const list = state.conversations.filter((c) => !isTaskChat(c.title))
  const groups: { label: string; items: ConversationSummary[] }[] = []
  for (const c of list) {
    const label = groupLabel(c.updated_at, now)
    const last = groups[groups.length - 1]
    if (last?.label === label) last.items.push(c)
    else groups.push({ label, items: [c] })
  }
  const pick = (id: string | null) => { void open(id); onPick() }
  return (
    <div className="convs">
      <button type="button" className="convs-new" onClick={() => pick(null)}><IconPlus width={18} height={18} aria-hidden />שיחה חדשה</button>
      <button type="button" className="convs-search" onClick={onSearch}><IconSearch width={16} height={16} aria-hidden /><span>חיפוש בשיחות ובזיכרון</span><kbd className="only-fine">Ctrl K</kbd></button>
      {list.length === 0 && <p className="convs-empty">אין שיחות שמורות.</p>}
      {groups.map((g) => (
        <div key={g.label}>
          <p className="convs-group">{g.label}</p>
          {g.items.map((c) => (
            <div key={c.id} className={`conv${c.id === state.currentId ? ' on' : ''}`}>
              <button type="button" className="conv-open" onClick={() => pick(c.id)} aria-current={c.id === state.currentId ? 'true' : undefined}>
                {state.drafts[c.id] && <i className="live" role="img" aria-label="בינה עונה" />}
                <span dir="auto">{c.title || 'שיחה'}</span>
              </button>
              <button type="button" className="conv-del" aria-label={`מחיקת "${c.title}"`}
                onClick={() => { if (confirm(`למחוק את "${c.title}"?`)) void remove(c.id) }}><IconTrash width={15} height={15} aria-hidden /></button>
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function Sheet({ label, onClose, children }: { label: string; onClose: () => void; children: React.ReactNode }) {
  useBack(true, onClose)
  const id = useId()
  return <>
    <motion.div className="sheet-scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
    <motion.section className="sheet" role="dialog" aria-modal aria-labelledby={id}
      initial={{ y: '100%' }} animate={{ y: 0 }} exit={{ y: '100%' }} transition={{ type: 'spring', bounce: 0, duration: 0.4 }}>
      <div className="sheet-head"><h2 id={id}>{label}</h2>
        <button type="button" className="icon-btn" aria-label="סגירה" onClick={onClose} data-modal-focus><IconX /></button></div>
      {children}
    </motion.section>
  </>
}

interface Props {
  tab: Tab
  setTab: (t: Tab) => void
  planTarget: TaskTarget | null
  onAsk: (prompt: string, conversationId?: string, brief?: TaskBrief) => void
  theme: 'dark' | 'light'
  onTheme: () => void
  onSettings: () => void
  onDevices: () => void
  onSearch: () => void
  onControl: () => void
}

export function Shell({ tab, setTab, planTarget, onAsk, theme, onTheme, onSettings, onDevices, onSearch, onControl }: Props) {
  const { state } = useBina()
  const waiting = useWaiting()
  const st = statusOf(state)
  const [sheet, setSheet] = useState<null | 'status' | 'convs'>(null)
  const close = () => setSheet(null)
  useEffect(() => listen('bina:compose', () => setTab('chat')), [setTab])
  const tools = useTools()
  const [toolOpen, setToolOpen] = useState<ToolOpen & { key: number } | null>(null)
  useEffect(() => listen('bina:tool', (d) => {
    setSheet(null)
    setToolOpen({ ...(typeof d === 'string' ? { name: d } : d), key: Date.now() })
  }), [])
  const tool = toolOpen ? tools?.find((t) => t.name === toolOpen.name) ?? null : null
  // a shortcut runs by itself only right after the tap: if the tool list arrives later, the sheet just opens
  useEffect(() => {
    if (!toolOpen?.auto) return
    const t = setTimeout(() => setToolOpen((o) => o && { ...o, auto: false }), 3000)
    return () => clearTimeout(t)
  }, [toolOpen])
  const count = waiting.items.length
  const control = isNativeApp ? undefined : onControl

  const who = (cls: string) => (
    <button type="button" className={`shell-who ${cls}`} onClick={() => setSheet('status')} aria-label={`מצב בינה: ${st.word}. פרטים`}>
      <Rosette state={st.rosette} size={42} />
      <span className="who-text"><span className="who-name">בינה</span>
        <span className={`who-state${st.problem ? ' problem' : ''}`}><b>{st.word}</b>{st.line && <> · <bdi>{st.line}</bdi></>}</span></span>
    </button>
  )

  return (
    <div className="shell" data-tab={tab}>
      <header className="shell-head">
        {who('head-who')}
        <span className="sp" />
        <button type="button" className="icon-btn" aria-label="הגדרות" onClick={onSettings}><IconGear /></button>
      </header>

      <nav className="shell-nav" aria-label="ניווט">
        {who('rail-who')}
        <div className="shell-tabs">
          {TABS.map(({ id, label, Icon }) => (
            <button type="button" key={id} className={`shell-tab t-${id}`} aria-current={tab === id ? 'page' : undefined} onClick={() => setTab(id)}>
              <Icon width={22} height={22} aria-hidden /><span>{label}</span>
              {id === 'today' && count > 0 && <span className="tab-badge" aria-label={`${count} מחכים לך`}>{count}</span>}
            </button>
          ))}
        </div>
        <div className="rail-convs"><p className="convs-title">שיחות</p><Conversations onPick={() => setTab('chat')} onSearch={onSearch} /></div>
        <div className="rail-foot">
          <button type="button" className="icon-btn" onClick={onSettings} aria-label="הגדרות" title="הגדרות"><IconGear width={19} height={19} /></button>
          <button type="button" className="icon-btn" onClick={onDevices} aria-label="מכשירים" title="מכשירים"><IconPhone width={19} height={19} /></button>
          <button type="button" className="icon-btn" onClick={onTheme} aria-label={theme === 'dark' ? 'מצב יום' : 'מצב ערב'} title={theme === 'dark' ? 'מצב יום' : 'מצב ערב'}>
            {theme === 'dark' ? <IconSun width={19} height={19} /> : <IconMoon width={19} height={19} />}</button>
        </div>
      </nav>

      <main className="shell-main">
        <section className="shell-view v-today" aria-label="היום"><Home waiting={waiting} onTab={setTab} /></section>
        <section className="shell-view v-chat" aria-label="שיחה"><Chat onMenu={() => setSheet('convs')} /></section>
        {tab === 'plan' && <section className="shell-view v-plan" aria-label="לו״ז">
          <Tasks target={planTarget} onClose={() => setTab('today')} onAsk={onAsk} /></section>}
        {tab === 'tools' && <section className="shell-view v-tools" aria-label="כלים"><ToolsView onControl={control} /></section>}
      </main>

      <AnimatePresence>
        {tool && toolOpen && <ToolSheet key={toolOpen.key} entry={tool} initialText={toolOpen.text}
          auto={!!toolOpen.auto}
          onClose={() => setToolOpen(null)} />}
      </AnimatePresence>
      <AnimatePresence>
        {sheet === 'status' && <Sheet key="status" label="בינה" onClose={close}>
          <div className="status-big"><Rosette state={st.rosette} size={64} /><span><b>{st.word}</b><span>{st.line}</span></span></div>
          <div className="menu-plain"><ModelChoices onPick={undefined} /></div>
          <div className="sheet-links">
            <button type="button" onClick={() => { close(); onTheme() }}>{theme === 'dark' ? <IconSun width={18} height={18} /> : <IconMoon width={18} height={18} />}{theme === 'dark' ? 'מצב יום' : 'מצב ערב'}</button>
            <button type="button" onClick={() => { close(); onDevices() }}><IconPhone width={18} height={18} />מכשירים</button>
            <button type="button" onClick={() => { close(); onSettings() }}><IconGear width={18} height={18} />הגדרות</button>
            {control && <button type="button" onClick={() => { close(); control() }}><IconLaptop width={18} height={18} />חדר הבקרה</button>}
          </div>
        </Sheet>}
        {sheet === 'convs' && <Sheet key="convs" label="שיחות" onClose={close}>
          <Conversations onPick={close} onSearch={() => { close(); onSearch() }} />
        </Sheet>}
      </AnimatePresence>
    </div>
  )
}
