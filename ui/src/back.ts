// The phone's back gesture closes what's open (a dialog, the menu, an image), the top one first.
//
// 20.11: back from Settings sent the app to Android's home screen, because nothing handled it.
// MainActivity.java now asks `window.binaBack()` first; only when nothing is open does the app go to
// the background (still in the same conversation). On the desktop, Escape and the X buttons close them.
// 30.11: a `level` keeps the tab navigation underneath: it can register again (after a task chat closes) while a
// sheet is open, and back must still close the sheet first.

import { useEffect, useRef } from 'react'

const open: { close: () => void; level: number }[] = [] // what's open, in the order it opened

/** While `active`, the back gesture closes this, if it's the top one. Level 0 is the app's own navigation. */
export function useBack(active: boolean, close: () => void, level = 1): void {
  const latest = useRef(close)
  useEffect(() => { latest.current = close })
  useEffect(() => {
    if (!active) return
    const entry = { close: () => latest.current(), level }
    open.push(entry)
    return () => { const i = open.lastIndexOf(entry); if (i >= 0) open.splice(i, 1) }
  }, [active, level])
}

/** Close the top thing that's open. False: nothing was. */
export function back(): boolean {
  let top = -1
  for (let i = 0; i < open.length; i++) if (top < 0 || open[i].level >= open[top].level) top = i
  if (top < 0) return false
  open[top].close()
  return true
}

;(window as unknown as { binaBack: () => boolean }).binaBack = back
