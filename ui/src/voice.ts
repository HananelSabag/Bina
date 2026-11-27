// Voice typing: speak, and the text lands in the composer.
//   Android app: Google's speech dialog through the app's own plugin (android/.../VoicePlugin.java).
//   Browser: the Web Speech API where it exists (Chrome, Edge; it also sends the audio to the
//   browser maker's servers). Either way only the text reaches Bina.

import { registerPlugin } from '@capacitor/core'
import { isNativeApp } from './api'

const Voice = registerPlugin<{ listen(o: { lang?: string; prompt?: string }): Promise<{ text: string }> }>('Voice')

interface SpeechResult { results: { [i: number]: { [j: number]: { transcript: string } } } }
interface Recognizer {
  lang: string; interimResults: boolean; maxAlternatives: number
  onresult: ((e: SpeechResult) => void) | null; onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null
  start(): void
}
type RecognizerClass = new () => Recognizer
const WebRecognizer = (globalThis as { SpeechRecognition?: RecognizerClass; webkitSpeechRecognition?: RecognizerClass })
const Web = WebRecognizer.SpeechRecognition ?? WebRecognizer.webkitSpeechRecognition

export const voiceAvailable = isNativeApp || !!Web

/** Listen once and return what was said ('' if nothing). */
export async function dictate(lang = 'he-IL'): Promise<string> {
  if (isNativeApp) return (await Voice.listen({ lang, prompt: 'בינה מקשיבה' })).text
  if (!Web) throw new Error('אין הקלדה קולית בדפדפן הזה')
  return new Promise((resolve, reject) => {
    const r = new Web()
    r.lang = lang
    r.interimResults = false
    r.maxAlternatives = 1
    r.onresult = (e) => resolve(e.results[0]?.[0]?.transcript ?? '')
    r.onerror = (e) => (e.error === 'no-speech' || e.error === 'aborted' ? resolve('') : reject(new Error(e.error)))
    r.onend = () => resolve('')
    r.start()
  })
}
