// The Tools tab (30.11): every tool laid out, each one a tap away. Pick one, say what you need, get the output (the
// sheet). Claude sits on top: the owner's direct line to it. What ran lately opens its result again (2.12). Bina's state
// (model, GPU) closes the page.

import { emit } from './bus'
import { ConnectionNote } from './ConnectionNote'
import { IconCamera, IconSpark, IconX } from './icons'
import { SystemStatus } from './Laptop'
import { useHistory } from './runs'
import { REPEATABLE, reloadTools, removeShortcut, useShortcuts, useTools } from './tools'
import { ToolIcon } from './ToolIcon'
import { RunRow } from './ToolSheet'

const ORDER = ['המחשב', 'לזמן', 'מידע', 'זיכרון', 'יצירה']

/** The owner's saved runs: one tap runs them again (a card still waits for his tap where one is needed). */
export function ShortcutChips({ edit = false }: { edit?: boolean }) {
  const list = useShortcuts()
  if (!list.length) return null
  return (
    <div className="shortcut-row">
      {list.map((s) => {
        return <span key={s.id} className="shortcut">
          <button type="button" className="shortcut-run" onClick={() => emit('bina:tool', { name: s.name, text: s.text, auto: true })}>
            <ToolIcon name={s.name} /><span dir="auto">{s.title}</span>
          </button>
          {edit && <button type="button" className="shortcut-x" aria-label={`מחיקת הקיצור ${s.title}`} onClick={() => removeShortcut(s.id)}>
            <IconX width={14} height={14} aria-hidden /></button>}
        </span>
      })}
    </div>
  )
}

function Recent() {
  const { list } = useHistory(12)
  if (!list?.length) return null
  return <section aria-label="אחרונים">
    <h2 className="home-h">אחרונים<span className="sp" />
      <button type="button" className="home-link" onClick={() => emit('bina:runs', null)}>הכל</button></h2>
    <div className="rows">{list.slice(0, 4).map((r) => <RunRow key={r.id} run={r} onOpen={() => emit('bina:run', r.id)}>
      {REPEATABLE.has(r.tool) && r.state !== 'confirm' && <button type="button" className="tool-chip" aria-label={`להריץ שוב: ${r.title}`}
        onClick={() => emit('bina:tool', { name: r.tool, text: r.text, auto: true })}>שוב</button>}
    </RunRow>)}</div>
  </section>
}

export function ToolsView({ onControl }: { onControl?: () => void }) {
  const { list: tools, failed } = useTools()
  const claude = tools?.find((t) => t.name === 'ask_claude')
  const groups = ORDER.map((g) => ({ g, items: (tools ?? []).filter((t) => t.group === g) })).filter((x) => x.items.length)
  return (
    <div className="laptop tools-view">
      <h1 className="view-title">כלים</h1>
      <ConnectionNote />
      {tools === null && (failed
        ? <div className="tool-acts"><p className="home-quiet">רשימת הכלים לא נטענה.</p><button type="button" className="tool-chip" onClick={reloadTools}>לנסות שוב</button></div>
        : <p className="home-quiet">טוענת…</p>)}
      {claude && <button type="button" className="claude-tile" onClick={() => emit('bina:tool', 'ask_claude')}>
        <IconSpark width={26} height={26} aria-hidden />
        <span><b>Claude</b><small>{claude.off ? 'כבוי' : 'שאלה או משימה מורכבת, ישר אליו'}</small></span>
      </button>}
      <ShortcutChips edit />
      <Recent />
      {groups.map(({ g, items }) => (
        <section key={g} aria-label={g}>
          <h2 className="home-h">{g}</h2>
          <div className="tiles">
            {g === 'המחשב' && <button type="button" className="tile" onClick={() => emit('bina:live', null)}>
              <IconCamera width={26} height={26} aria-hidden /><span>שידור חי</span></button>}
            {items.map((t) => {
              return <button type="button" key={t.name} className={`tile${t.off || t.setup ? ' off' : ''}`} onClick={() => emit('bina:tool', t.name)}>
                <ToolIcon name={t.name} size={26} /><span>{t.title}</span>
                {(t.off || t.setup) && <small>{t.off ? 'כבוי' : t.name === 'camera_photo' ? 'צריך קוד' : 'לא מחובר'}</small>}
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
