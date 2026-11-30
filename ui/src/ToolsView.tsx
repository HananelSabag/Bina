// The Tools tab (30.11): every tool laid out, each one a tap away. Pick one, say what you need, get the output (the
// sheet). Claude sits on top: the owner's direct line to it. Bina's state (model, GPU) closes the page.

import { emit } from './bus'
import { IconBell, IconBrain, IconCalendar, IconCamera, IconFile, IconGlobe, IconHeart, IconLaptop, IconMessage, IconNote,
  IconScreen, IconSearch, IconSpark, IconSun, IconTerminal, IconX } from './icons'
import { SystemStatus } from './Laptop'
import { removeShortcut, useTools, useToolStore } from './tools'

const ICONS: Record<string, typeof IconBell> = {
  ask_claude: IconSpark, take_screenshot: IconScreen, camera_photo: IconCamera, search_files: IconSearch,
  run_command: IconTerminal, system_status: IconLaptop, add_reminder: IconBell, schedule_message: IconMessage,
  schedule_task: IconBrain, weather: IconSun, web_search: IconGlobe, fetch_page: IconGlobe, my_calendar: IconCalendar,
  email_search: IconNote, add_note: IconNote, find_notes: IconSearch, remember: IconHeart, recall: IconSearch, make_page: IconFile,
}
const toolIcon = (name: string) => ICONS[name] ?? IconSpark

const ORDER = ['המחשב', 'לזמן', 'מידע', 'זיכרון', 'יצירה']

/** The owner's saved runs: one tap runs them again (a card still waits for his tap where one is needed). */
export function ShortcutChips({ edit = false }: { edit?: boolean }) {
  const { shortcuts: list } = useToolStore()
  if (!list.length) return null
  return (
    <div className="shortcut-row">
      {list.map((s) => {
        const Icon = toolIcon(s.name)
        return <span key={s.id} className="shortcut">
          <button type="button" className="shortcut-run" onClick={() => emit('bina:tool', { name: s.name, text: s.text, auto: true })}>
            <Icon width={17} height={17} aria-hidden /><span dir="auto">{s.title}</span>
          </button>
          {edit && <button type="button" className="shortcut-x" aria-label={`מחיקת הקיצור ${s.title}`} onClick={() => removeShortcut(s.id)}>
            <IconX width={14} height={14} aria-hidden /></button>}
        </span>
      })}
    </div>
  )
}

export function ToolsView({ onControl }: { onControl?: () => void }) {
  const tools = useTools()
  const { recents: recent } = useToolStore()
  const claude = tools?.find((t) => t.name === 'ask_claude')
  const groups = ORDER.map((g) => ({ g, items: (tools ?? []).filter((t) => t.group === g) })).filter((x) => x.items.length)
  return (
    <div className="laptop tools-view">
      <h1 className="view-title">כלים</h1>
      {tools === null && <p className="home-quiet">טוענת…</p>}
      {claude && <button type="button" className="claude-tile" onClick={() => emit('bina:tool', 'ask_claude')}>
        <IconSpark width={26} height={26} aria-hidden />
        <span><b>Claude</b><small>שאלה או משימה מורכבת, ישר אליו</small></span>
      </button>}
      <ShortcutChips edit />
      {recent.length > 0 && <section aria-label="אחרונים">
        <h2 className="home-h">אחרונים</h2>
        <div className="rows">{recent.slice(0, 4).map((r) => {
          const Icon = toolIcon(r.name)
          return <div key={`${r.name}${r.at}`} className="row recent">
            <span className="row-kind"><Icon width={17} height={17} aria-hidden /></span>
            <span className="row-main"><b>{r.title}</b>{r.text && <small dir="auto">{r.text.slice(0, 60)}</small>}</span>
            <button type="button" className="tool-chip" onClick={() => emit('bina:tool', { name: r.name, text: r.text, auto: true })}>שוב</button>
          </div>
        })}</div>
      </section>}
      {groups.map(({ g, items }) => (
        <section key={g} aria-label={g}>
          <h2 className="home-h">{g}</h2>
          <div className="tiles">
            {items.map((t) => {
              const Icon = toolIcon(t.name)
              return <button type="button" key={t.name} className="tile" onClick={() => emit('bina:tool', t.name)}>
                <Icon width={26} height={26} aria-hidden /><span>{t.title}</span>
              </button>
            })}
          </div>
        </section>
      ))}
      <h2 className="home-h">בינה</h2>
      <SystemStatus onControl={onControl} />
    </div>
  )
}
