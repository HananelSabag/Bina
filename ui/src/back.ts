// The phone's back gesture closes what's open (a dialog, the menu, an image), the top one first.
//
// 20.11: back from Settings sent the app to Android's home screen, because nothing handled it.
// MainActivity.java now asks `window.binaBack()` first; only when nothing is open does the app go to
// the background (still in the same conversation). On the desktop, Escape and the X buttons close them.

import { useEffect, useRef } from 'react'

const open: (() => void)[] = [] // what's open, in the order it opened

/** While `active`, the back gesture closes this, if it's the top one. */
export function useBack(active: boolean, close: () => void): void {
  const latest = useRef(close)
  useEffect(() => { latest.current = close })
  useEffect(() => {
    if (!active) return
    const entry = () => latest.current()
    open.push(entry)
    return () => { const i = open.lastIndexOf(entry); if (i >= 0) open.splice(i, 1) }
  }, [active])
}

/** Close the top thing that's open. False: nothing was. */
export function back(): boolean {
  const top = open[open.length - 1]
  if (!top) return false
  top()
  return true
}

;(window as unknown as { binaBack: () => boolean }).binaBack = back
