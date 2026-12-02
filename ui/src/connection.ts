// "No connection" that says why (2.12). The computer can't tell us what's wrong when it can't be reached, so this
// device works it out from what it can see: is it on a network, is a VPN (Tailscale) up, and does anything answer at
// the computer's address. It names the likely cause and what to do about it.

import { createContext, useEffect, useState } from 'react'
import { auth, isNativeApp, Outside } from './api'
import { useBina } from './context'

export interface Cause {
  title: string // in two or three words, for the header
  line: string
  action?: { label: string; run: () => void }
}

const TAILSCALE_APP = 'com.tailscale.ipn'

export type Place = 'this-computer' | 'tailscale' | 'home' | 'other'

/** What kind of address the core is at: what could be between us depends on it. */
export function placeOf(server: string): Place {
  let host = ''
  try { host = new URL(server).hostname } catch { return 'other' }
  if (['localhost', '127.0.0.1', '[::1]'].includes(host)) return 'this-computer'
  const [a, b] = host.split('.').map(Number)
  if (host.endsWith('.ts.net') || (a === 100 && b >= 64 && b <= 127)) return 'tailscale'
  if (a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || host.endsWith('.local')) return 'home'
  return 'other'
}

/** Does anything answer at the address? `refused`: it does, but it won't talk to us (the network guard's 403, which
 *  the phone app can't read across origins: an opaque answer still proves someone is there). */
async function knock(base: string, ms = 4500): Promise<'ok' | 'refused' | 'silent'> {
  const get = async (init: RequestInit) => {
    const stop = new AbortController()
    const timer = setTimeout(() => stop.abort(), ms)
    try { return await fetch(`${base}/api/health`, { ...init, cache: 'no-store', signal: stop.signal }) } finally { clearTimeout(timer) }
  }
  try {
    const res = await get({})
    return res.ok ? 'ok' : 'refused'
  } catch { /* silent, or refused across origins: ask again without needing to read the answer */ }
  try { await get({ mode: 'no-cors' }); return 'refused' } catch { return 'silent' }
}

async function network(): Promise<{ online: boolean; vpn: boolean | null }> {
  if (isNativeApp) {
    try {
      const n = await Outside.network()
      return { online: n.online, vpn: n.vpn }
    } catch { /* an APK from before 2.12 */ }
  }
  return { online: navigator.onLine, vpn: null }
}

export async function findCause(retry: () => void): Promise<Cause> {
  const here = isNativeApp ? 'בטלפון' : 'במכשיר הזה'
  const again = { label: 'לנסות שוב', run: retry }
  const tailscale = isNativeApp
    ? { label: 'לפתוח את Tailscale', run: () => { void Outside.open({ package: TAILSCALE_APP }).catch(() => {}) } }
    : again
  const base = auth.server || location.origin
  const place = placeOf(base)
  const net = await network()
  if (place === 'this-computer') {
    return (await knock(base)) === 'ok'
      ? { title: 'מתחברת', line: 'בינה עונה, והחיבור נפתח מחדש.', action: again }
      : { title: 'בינה לא רצה', line: 'התוכנה של בינה במחשב כבויה, או באמצע הפעלה מחדש. היא עולה לבד כשנכנסים ל-Windows.', action: again }
  }
  if (!net.online) return { title: 'אין אינטרנט', line: `אין רשת ${here}. כשהיא תחזור, בינה תתחבר לבד.`, action: again }
  if (place === 'tailscale' && net.vpn === false) {
    return { title: 'Tailscale כבוי', line: 'Tailscale כבוי בטלפון, ובלעדיו אין דרך להגיע למחשב.', action: tailscale }
  }
  const heard = await knock(base)
  if (heard === 'ok') return { title: 'מתחברת', line: 'המחשב עונה, והחיבור נפתח מחדש.', action: again }
  if (heard === 'refused') {
    return { title: 'הרשת חסומה', line: 'המחשב עונה, אבל לא מהרשת הזאת. צריך להפעיל Tailscale ולהתחבר דרך הכתובת שלו.', action: tailscale }
  }
  if (place === 'tailscale') {
    return net.vpn === null
      ? { title: 'המחשב לא עונה', line: `המחשב כבוי או ישן, או ש-Tailscale כבוי ${here} או במחשב.`, action: tailscale }
      : { title: 'המחשב לא עונה', line: 'Tailscale פועל בטלפון, אז כנראה המחשב כבוי או ישן, או ש-Tailscale כבוי בו.', action: again }
  }
  if (place === 'home') {
    return { title: 'המחשב לא עונה', line: 'הכתובת היא של הרשת הביתית. ייתכן שהטלפון לא בבית, או שהמחשב כבוי או ישן.', action: again }
  }
  return { title: 'המחשב לא עונה', line: 'המחשב כבוי או ישן, או שבינה לא רצה בו.', action: again }
}

/** Found out once (Shell.tsx), said wherever it matters (ConnectionNote.tsx). */
export const CauseCtx = createContext<Cause | null>(null)

/** The cause, once being offline has lasted a moment (a reconnect after the screen wakes takes under two seconds). */
export function useCause(): Cause | null {
  const { state, retryConnection } = useBina()
  const online = state.connection === 'open'
  const [cause, setCause] = useState<Cause | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (online) return
    let live = true
    const look = () => {
      void findCause(() => { retryConnection(); setTick((t) => t + 1) }).then((c) => { if (live) setCause(c) })
    }
    const first = setTimeout(look, 2500)
    const every = setInterval(look, 20_000) // Tailscale was turned on, the computer woke: say so
    const onShow = () => { if (document.visibilityState === 'visible') look() }
    document.addEventListener('visibilitychange', onShow)
    return () => { live = false; clearTimeout(first); clearInterval(every); document.removeEventListener('visibilitychange', onShow); setCause(null) }
  }, [online, tick, retryConnection])
  return online ? null : cause
}
