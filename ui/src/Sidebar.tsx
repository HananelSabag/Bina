// Primary navigation, with saved conversations behind an explicit action.

import { useId, useState } from 'react'
import type { ConversationSummary } from './protocol'
import { useBina } from './context'
import { isTaskChat } from './taskChat'
import { IconBell, IconBrain, IconCalendar, IconChevron, IconFolder, IconGear, IconMoon, IconPhone, IconPlus, IconSearch, IconSun, IconTrash, IconX } from './icons'

const DAY = 86_400_000

function groupLabel(ts: number, now: Date): string {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const t = ts * 1000
  if (t >= start) return 'היום'
  if (t >= start - DAY) return 'אתמול'
  if (t >= start - 7 * DAY) return 'השבוע'
  return new Date(t).toLocaleDateString('he-IL', { month: 'long', year: 'numeric' })
}

function grouped(list: ConversationSummary[]) {
  const now = new Date()
  const groups: { label: string; items: ConversationSummary[] }[] = []
  for (const c of list) {
    const label = groupLabel(c.updated_at, now)
    const last = groups[groups.length - 1]
    if (last?.label === label) last.items.push(c)
    else groups.push({ label, items: [c] })
  }
  return groups
}

interface Props {
  compact?: boolean
  onPick?: () => void
  onPair: () => void
  onSettings: () => void
  onInbox: () => void
  onTasks: () => void
  theme: 'dark' | 'light'
  onTheme: () => void
  onSearch: () => void
  onControl: () => void // the control room (block D)
}

export function Sidebar({ compact, onPick, onPair, onSettings, onInbox, onTasks, theme, onTheme, onSearch, onControl }: Props) {
  const { state, open, remove } = useBina()
  const [history, setHistory] = useState(false)
  const historyId = useId()
  const saved = history ? state.conversations.filter((c) => !isTaskChat(c.title)) : []

  const pick = (id: string | null) => { void open(id); onPick?.() }

  return (
    <aside className="sidebar glass" aria-label="ניווט">
      <div className="brand">
        <img className="mark" src="icon.svg" alt="" /><span className="brand-name">בינה</span>
        {compact && <button className="sidebar-close icon-btn" type="button" aria-label="סגירת התפריט" data-modal-focus onClick={onPick}><IconX /></button>}
      </div>
      <nav className="side-primary" aria-label="פעולות">
        <button type="button" className="side-link side-tasks" onClick={onTasks}><IconCalendar aria-hidden width={19} height={19} />משימות</button>
        <button type="button" className="side-link" onClick={() => pick(null)}><IconPlus aria-hidden width={19} height={19} />בקשה חדשה</button>
      </nav>
      <div className="side-library">
        <button type="button" className="side-link side-history" aria-controls={historyId} aria-expanded={history} onClick={() => setHistory((value) => !value)}>
          <IconFolder aria-hidden width={19} height={19} />שיחות שמורות<IconChevron className="history-chevron" aria-hidden width={16} height={16} />
        </button>
        <section className="history-panel" id={historyId} hidden={!history} aria-label="שיחות שמורות">
          {history && <>
            <button type="button" className="side-search" onClick={onSearch}>
              <IconSearch aria-hidden width={16} height={16} /><span>חיפוש בשיחות ובזיכרון</span><kbd className="only-fine">Ctrl K</kbd>
            </button>
            <div className="conv-list">
              {saved.length === 0 && <p className="empty-list">אין שיחות שמורות.</p>}
              {grouped(saved).map((g) => (
                <div key={g.label}>
                  <div className="conv-group">{g.label}</div>
                  {g.items.map((c) => (
                    <div key={c.id} className={`conv ${c.id === state.currentId ? 'on' : ''}`}>
                      <button type="button" className="conv-open" onClick={() => pick(c.id)} aria-current={c.id === state.currentId ? 'true' : undefined}>
                        {state.drafts[c.id] && <i className="live" role="img" aria-label="בינה עונה" />}
                        <span dir="auto" title={c.title}>{c.title || 'שיחה'}</span>
                      </button>
                      <button type="button" className="del" aria-label={`מחיקת "${c.title}"`}
                        onClick={() => { if (confirm(`למחוק את "${c.title}"?`)) void remove(c.id) }}>
                        <IconTrash aria-hidden width={15} height={15} />
                      </button>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </>}
        </section>
      </div>
      <nav className="side-secondary" aria-label="אפליקציה">
        <button type="button" className="side-link" onClick={onControl}><IconBrain aria-hidden width={18} height={18} />חדר הבקרה</button>
        <button type="button" className="side-link" onClick={onSettings}><IconGear aria-hidden width={18} height={18} />הגדרות</button>
        {!compact && <div className="side-foot">
          <button type="button" className="side-btn" onClick={onInbox} aria-label="תוצאות משימות" title="תוצאות משימות"><IconBell aria-hidden width={17} height={17} /></button>
          <button type="button" className="side-btn" onClick={onPair} aria-label="מכשירים" title="מכשירים"><IconPhone aria-hidden width={17} height={17} /></button>
          <button type="button" className="side-btn" onClick={onTheme} aria-label={theme === 'dark' ? 'מצב בהיר' : 'מצב כהה'} title={theme === 'dark' ? 'מצב בהיר' : 'מצב כהה'}>
            {theme === 'dark' ? <IconSun aria-hidden width={17} height={17} /> : <IconMoon aria-hidden width={17} height={17} />}
          </button>
        </div>}
      </nav>
    </aside>
  )
}
