// The laptop (28.11, 30.11): reaching the computer is a first-class action. The tiles sit on the home screen; each
// opens its tool straight away (the owner hated "a laptop command opens a regular chat"). SystemStatus is Bina's
// state at the bottom of the Tools tab: the model, the card, and the way to the full control room on the computer.

import { useEffect, useState } from 'react'
import { api, isNativeApp } from './api'
import { emit } from './bus'
import { useBina } from './context'
import { ModelChoices } from './Chat'
import { IconBrain, IconCamera, IconLaptop, IconScreen, IconSearch, IconTerminal } from './icons'
import type { SystemInfo } from './protocol'

const TILES = [
  { id: 'live', title: 'שידור חי', Icon: IconCamera },
  { id: 'take_screenshot', title: 'צילום מסך', Icon: IconScreen },
  { id: 'search_files', title: 'קובץ', Icon: IconSearch },
  { id: 'run_command', title: 'פקודה', Icon: IconTerminal },
] as const

export function LaptopTiles() {
  return (
    <div className="tiles compact">
      {TILES.map(({ id, title, Icon }) => (
        <button type="button" key={id} className="tile" onClick={() => (id === 'live' ? emit('bina:live', null) : emit('bina:tool', id))}>
          <Icon width={24} height={24} aria-hidden /><span>{title}</span>
        </button>
      ))}
    </div>
  )
}

const gb = (mib: number) => (mib / 1024).toFixed(1)

export function SystemStatus({ onControl }: { onControl?: () => void }) {
  const { state } = useBina()
  const [sys, setSys] = useState<SystemInfo | null>(null)
  const online = state.connection === 'open'
  useEffect(() => {
    if (!online) return
    let live = true
    const load = () => { api.system().then((s) => { if (live) setSys(s) }, () => {}) }
    load()
    const t = setInterval(load, 10_000)
    return () => { live = false; clearInterval(t) }
  }, [online])
  const gpu = sys?.gpu
  return (
    <>
      <div className="menu-plain"><ModelChoices /></div>
      <dl className="facts">
        <dt><IconBrain width={17} height={17} aria-hidden />כרטיס מסך</dt>
        <dd>{gpu ? `${gb(gpu.used_mib)} מתוך ${gb(gpu.total_mib)}GB · ${Math.round(gpu.temp_c)}°` : '—'}</dd>
        <dt><IconLaptop width={17} height={17} aria-hidden />מחוברים עכשיו</dt>
        <dd>{sys ? sys.online.length || '—' : '—'}</dd>
      </dl>
      {onControl && !isNativeApp
        ? <button type="button" className="wide-btn" onClick={onControl}>לחדר הבקרה</button>
        : <p className="home-quiet" style={{ marginTop: 12 }}>חדר הבקרה המלא (כלים, זיכרון, אבטחה, בדיקות) נפתח במחשב.</p>}
    </>
  )
}
