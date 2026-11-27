// The laptop camera, live (26.11), with sound both ways. The personal code goes to the core in the same request
// that streams back (POST /api/camera/live: S the session, V a JPEG, A 16 kHz PCM), so nothing reusable ends up
// in a URL. Hold-to-talk sends the phone's microphone to the laptop's speakers (/ws/live-talk), only for this
// viewing. Ten minutes at most; leaving this screen ends it and the camera and microphones turn off.

import { useEffect, useRef, useState } from 'react'
import { auth } from './api'
import { useBack } from './back'
import './livecam.css'

type Phase = { kind: 'code' } | { kind: 'opening' } | { kind: 'live'; since: number } | { kind: 'ended'; why: string }
const RATE = 16000

/** The phone's microphone, down to 16 kHz 16-bit mono for the laptop's speakers. */
function to16k(input: Float32Array, rate: number): ArrayBuffer {
  const ratio = rate / RATE
  const out = new Int16Array(Math.floor(input.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const s = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]))
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff
  }
  return out.buffer
}

export function LiveCam({ onClose }: { onClose: () => void }) {
  const [code, setCode] = useState('')
  const [phase, setPhase] = useState<Phase>({ kind: 'code' })
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())
  const [sound, setSound] = useState(true)
  const [muted, setMuted] = useState(false)
  const [talking, setTalking] = useState(false)
  const [talkError, setTalkError] = useState('')
  const img = useRef<HTMLImageElement>(null)
  const stop = useRef<AbortController | null>(null)
  const audio = useRef<{ ctx: AudioContext; gain: GainNode; next: number } | null>(null)
  const session = useRef('')
  const talk = useRef<{ ws: WebSocket; mic: MediaStream; node: ScriptProcessorNode } | null>(null)
  const talkingRef = useRef(false)
  useBack(true, onClose)

  function endTalk() {
    talkingRef.current = false
    setTalking(false)
    const t = talk.current
    talk.current = null
    if (t) { t.node.disconnect(); t.mic.getTracks().forEach((x) => x.stop()); t.ws.close() }
  }
  function endAll() {
    stop.current?.abort()
    endTalk()
    void audio.current?.ctx.close().catch(() => {})
    audio.current = null
  }
  useEffect(() => endAll, [])
  useEffect(() => {
    if (phase.kind !== 'live') return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [phase.kind])
  useEffect(() => { if (audio.current) audio.current.gain.gain.value = muted || talking ? 0 : 1 }, [muted, talking])

  function play(pcm: Uint8Array) {
    const a = audio.current
    if (!a) return
    const samples = new Int16Array(pcm.buffer, pcm.byteOffset, Math.floor(pcm.byteLength / 2))
    const buf = a.ctx.createBuffer(1, samples.length, RATE)
    const ch = buf.getChannelData(0)
    for (let i = 0; i < samples.length; i++) ch[i] = samples[i] / 0x8000
    const src = a.ctx.createBufferSource()
    src.buffer = buf
    src.connect(a.gain)
    // a quarter of a second ahead: enough to ride over the network's bumps, short enough to feel live
    if (a.next < a.ctx.currentTime + 0.05 || a.next > a.ctx.currentTime + 1.5) a.next = a.ctx.currentTime + 0.25
    src.start(a.next)
    a.next += buf.duration
  }

  async function start(pin: string) {
    setError('')
    setPhase({ kind: 'opening' })
    const ctrl = new AbortController()
    stop.current = ctrl
    let shown: string | null = null
    try {
      const res = await fetch(`${auth.server}/api/camera/live`, {
        method: 'POST', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token ?? ''}` },
        body: JSON.stringify({ code: pin, sound }),
      })
      if (!res.ok || !res.body) {
        const why = (await res.json().catch(() => null))?.detail ?? `HTTP ${res.status}`
        setCode('')
        setError(typeof why === 'string' ? why : 'לא נפתח')
        setPhase({ kind: 'code' })
        return
      }
      setPhase({ kind: 'live', since: Date.now() })
      const reader = res.body.getReader()
      let buf = new Uint8Array(0)
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        const joined = new Uint8Array(buf.length + value.length)
        joined.set(buf); joined.set(value, buf.length)
        buf = joined
        // pieces: a letter, 4 bytes of length, the data. Sound plays in order; of the frames only the newest shows
        let latest: Uint8Array | null = null
        while (buf.length >= 5) {
          const n = ((buf[1] << 24) | (buf[2] << 16) | (buf[3] << 8) | buf[4]) >>> 0
          if (buf.length < 5 + n) break
          const kind = String.fromCharCode(buf[0])
          const data = buf.slice(5, 5 + n)
          buf = buf.slice(5 + n)
          if (kind === 'V') latest = data
          else if (kind === 'A') play(data)
          else if (kind === 'S') session.current = new TextDecoder().decode(data)
        }
        if (latest && img.current) {
          const url = URL.createObjectURL(new Blob([latest as Uint8Array<ArrayBuffer>], { type: 'image/jpeg' }))
          img.current.src = url
          if (shown) URL.revokeObjectURL(shown)
          shown = url
        }
      }
      setPhase({ kind: 'ended', why: 'השידור הסתיים (עד 10 דקות בכל פעם)' })
    } catch {
      if (!ctrl.signal.aborted) setPhase({ kind: 'ended', why: 'החיבור נקטע' })
    } finally {
      if (shown) URL.revokeObjectURL(shown)
      endTalk()
    }
  }

  function press(d: string) {
    if (phase.kind !== 'code') return
    const next = (code + d).slice(0, 8)
    setCode(next)
    setError('')
    if (next.length === 4) {
      // made inside the tap: Android lets sound start only from a gesture
      if (!audio.current) {
        const ctx = new AudioContext()
        const gain = ctx.createGain()
        gain.connect(ctx.destination)
        audio.current = { ctx, gain, next: 0 }
      }
      void audio.current.ctx.resume()
      void start(next)
    }
  }

  async function startTalk() {
    setTalkError('')
    talkingRef.current = true
    setTalking(true)
    if (talk.current) return
    const a = audio.current
    if (!a || !session.current) return
    try {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      const ws = new WebSocket(`${(auth.server || location.origin).replace(/^http/, 'ws')}/ws/live-talk`)
      ws.binaryType = 'arraybuffer'
      ws.onopen = () => ws.send(JSON.stringify({ token: auth.token, session: session.current }))
      ws.onclose = () => { if (talk.current?.ws === ws) { setTalkError('הדיבור נותק'); endTalk() } }
      const node = a.ctx.createScriptProcessor(4096, 1, 1)
      node.onaudioprocess = (e) => {
        if (talkingRef.current && ws.readyState === WebSocket.OPEN) ws.send(to16k(e.inputBuffer.getChannelData(0), a.ctx.sampleRate))
      }
      const silent = a.ctx.createGain()
      silent.gain.value = 0
      a.ctx.createMediaStreamSource(mic).connect(node)
      node.connect(silent).connect(a.ctx.destination)
      talk.current = { ws, mic, node }
    } catch {
      talkingRef.current = false
      setTalking(false)
      setTalkError('אין גישה למיקרופון של הטלפון')
    }
  }
  function releaseTalk() {
    talkingRef.current = false
    setTalking(false)
  }

  const elapsed = phase.kind === 'live' ? Math.max(0, Math.floor((now - phase.since) / 1000)) : 0
  return (
    <div className="livecam" role="dialog" aria-label="שידור חי מהמצלמה">
      <header className="livecam-top">
        <button className="livecam-close" onClick={() => { endAll(); onClose() }}>סגירה</button>
        <div className="livecam-title">מצלמת המחשב</div>
        {phase.kind === 'live' && <div className="livecam-badge"><span className="livecam-dot" />LIVE
          <bdi>{String(Math.floor(elapsed / 60)).padStart(2, '0')}:{String(elapsed % 60).padStart(2, '0')}</bdi></div>}
      </header>
      {phase.kind === 'code' && <div className="livecam-pin">
        <p className="livecam-hint">הקוד האישי פותח את המצלמה. הנורית במחשב תידלק, ויופיע עליו שהשידור התחיל.</p>
        <label className="livecam-sound">
          <input type="checkbox" checked={sound} onChange={(e) => setSound(e.target.checked)} />
          עם קול (המיקרופון של המחשב)
        </label>
        <div className="pin-dots" aria-label={`${code.length} ספרות`}>
          {[0, 1, 2, 3].map((i) => <span key={i} className={i < code.length ? 'on' : ''} />)}
        </div>
        {error && <p className="livecam-error" role="alert">{error}</p>}
        <div className="pin-pad">
          {['1', '2', '3', '4', '5', '6', '7', '8', '9', '', '0', '⌫'].map((k, i) => k === '' ? <span key={i} /> : (
            <button key={i} className="pin-key" onClick={() => k === '⌫' ? setCode((c) => c.slice(0, -1)) : press(k)}
              aria-label={k === '⌫' ? 'מחיקה' : k}>{k}</button>
          ))}
        </div>
      </div>}
      {phase.kind === 'opening' && <div className="livecam-wait"><span className="dot loading" /> פותחת את המצלמה…</div>}
      <div className="livecam-stage" hidden={phase.kind !== 'live'}>
        <img ref={img} alt="שידור חי ממצלמת המחשב" />
      </div>
      {phase.kind === 'live' && <div className="livecam-controls">
        {sound && <button className="livecam-round" aria-pressed={muted} onClick={() => setMuted((m) => !m)}>
          {muted ? '🔇' : '🔊'}<span>{muted ? 'מושתק' : 'קול'}</span></button>}
        <button className={`livecam-talk ${talking ? 'on' : ''}`}
          onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); void startTalk() }}
          onPointerUp={releaseTalk} onPointerCancel={releaseTalk} onContextMenu={(e) => e.preventDefault()}>
          🎙️ {talking ? 'מדבר… (שחרר לסיום)' : 'החזק כדי לדבר'}
        </button>
        <button className="livecam-round stop" onClick={() => { endAll(); setPhase({ kind: 'ended', why: 'עצרת את השידור' }) }}>
          ⏹<span>עצירה</span></button>
      </div>}
      {talkError && phase.kind === 'live' && <p className="livecam-error livecam-talk-error" role="alert">{talkError}</p>}
      {phase.kind === 'ended' && <div className="livecam-wait">
        <p>{phase.why}</p>
        <button className="livecam-stop" onClick={() => { setCode(''); setPhase({ kind: 'code' }) }}>שוב</button>
      </div>}
    </div>
  )
}
