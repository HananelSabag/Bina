// Bina talks back: an answer read aloud (stage 6, voice, 21.11). The mic already types (voice.ts).
//   Android app: the phone's own speech engine (android/.../SpeakPlugin.java, Google's Hebrew voice).
//   Browser: the Web Speech API, when the computer has a Hebrew voice installed.
// Nothing is downloaded and nothing leaves the device for this.
//
// When the user spoke a message (the mic), its answer is read aloud by itself: a conversation by
// voice, hands free. Anything else is read on a tap ("השמעה" under the answer).

import { registerPlugin } from '@capacitor/core'
import { isNativeApp } from './api'

const Speak = registerPlugin<{
  speak(o: { text: string; rate?: number }): Promise<void>
  stop(): Promise<void>
}>('Speak')

const synth = typeof window !== 'undefined' ? window.speechSynthesis : undefined
const unavailable = 'לא נמצא קול מקומי מתאים. אפשר להוסיף קול בהגדרות ההקראה של המכשיר.'
const failed = 'ההקראה נכשלה. אפשר לנסות שוב.'

/** What's worth saying out loud: the words, without Markdown's marks, code, tables or links' addresses. */
export function spoken(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, ' (קוד) ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s*\|.*\|\s*$/gm, '')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '')
    .replace(/[*_~>#]+/g, '')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/\n{2,}/g, '.\n')
    .replace(/[ \t]+/g, ' ')
    .trim()
}

interface Playback { id: string; cancel?: () => void }

let active: Playback | null = null
const listeners = new Set<(id: string | null) => void>()
/** Which message is being read now (for its button), and a way to hear about changes. */
export const nowSpeaking = () => active?.id ?? null
export function onSpeaking(fn: (id: string | null) => void): () => void {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}
function set(next: Playback | null) {
  active = next
  listeners.forEach((f) => f(nowSpeaking()))
}

/** Read a message locally. Returns a Hebrew explanation on failure for the playback button. */
export async function speak(id: string, markdown: string): Promise<string | null> {
  const text = spoken(markdown)
  if (!text) return 'אין בהודעה טקסט להקראה.'
  const previous = active
  const current: Playback = { id }
  set(current)
  previous?.cancel?.()
  try {
    if (isNativeApp) {
      await Speak.speak({ text })
    } else if (synth) {
      let voices = synth.getVoices()
      if (!voices.length) voices = await waitForVoices(synth)
      if (active !== current) return null
      const hasHebrew = /\p{Script=Hebrew}/u.test(text)
      const language = hasHebrew ? /^(he|iw)(?:[-_]|$)/i : /^en(?:[-_]|$)/i
      const local = voices.filter((voice) => voice.localService && language.test(voice.lang))
      const voice = local.find((voice) => voice.default) ?? local[0]
      if (!voice) return hasHebrew ? 'לא נמצא קול עברי מקומי. אפשר להוסיף קול בהגדרות ההקראה של המכשיר.' : unavailable
      await speakBrowser(synth, voice, text, current)
    } else {
      return unavailable
    }
  } catch (error) {
    if (active !== current) return null
    const code = (error as { code?: string } | null)?.code
    if (code === 'VOICE_UNAVAILABLE') return 'לא נמצא קול עברי מקומי. אפשר להוריד קול עברי בהגדרות ההקראה של Android.'
    return failed
  } finally {
    if (active === current) set(null)
  }
  return null
}

export async function stopSpeaking(): Promise<void> {
  const previous = active
  set(null)
  if (isNativeApp) await Speak.stop().catch(() => {})
  else previous?.cancel?.()
}

function waitForVoices(speech: SpeechSynthesis): Promise<SpeechSynthesisVoice[]> {
  return new Promise((resolve) => {
    const timer = window.setTimeout(received, 800)
    speech.addEventListener('voiceschanged', received)
    function received() {
      window.clearTimeout(timer)
      speech.removeEventListener('voiceschanged', received)
      resolve(speech.getVoices())
    }
  })
}

/** Chromium engines can fail on long utterances. Keep each turn of the engine short. */
function speakBrowser(speech: SpeechSynthesis, voice: SpeechSynthesisVoice, text: string, current: Playback): Promise<void> {
  const limit = 180
  return new Promise((resolve, reject) => {
    let remaining = text
    let utterance: SpeechSynthesisUtterance | null = null
    current.cancel = () => {
      if (utterance) utterance.onend = utterance.onerror = null
      speech.cancel()
      resolve()
    }
    function next() {
      if (!remaining || active !== current) { resolve(); return }
      const breakAt = Math.max(remaining.lastIndexOf(' ', limit), remaining.lastIndexOf('\n', limit))
      let end = remaining.length <= limit ? remaining.length : breakAt > limit / 2 ? breakAt : limit
      if (end < remaining.length && /[\uD800-\uDBFF]/.test(remaining[end - 1])) end--
      utterance = new SpeechSynthesisUtterance(remaining.slice(0, end).trim())
      remaining = remaining.slice(end).trimStart()
      utterance.voice = voice
      utterance.lang = voice.lang
      utterance.onend = next
      utterance.onerror = reject
      speech.speak(utterance)
    }
    next()
  })
}
