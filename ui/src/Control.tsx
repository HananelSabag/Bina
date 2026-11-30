// Live status on every device. System diagnostics load only when opened on a computer.

import { type CSSProperties, type ReactNode, useCallback, useEffect, useRef, useState } from 'react'
import { api, isNativeApp } from './api'
import { useBack } from './back'
import { useCompactView } from './compact'
import { useBina } from './context'
import {
  IconBell, IconCalendar, IconCheck, IconChevron, IconGame, IconGear, IconShield, IconSpark, IconTerminal, IconTrash, IconX,
} from './icons'
import type { ControlBrain, ControlCall, ControlTask, ControlTool, Device } from './protocol'
import { displayModel } from './text'
import { isTaskChat, repeatName } from './taskChat'
import { Rosette } from './Rosette'
import './control.css'

type Section = 'system' | 'tasks' | 'tools' | 'security' | 'evals' | 'calls'

const SECTIONS: { id: Section; label: string; icon: ReactNode }[] = [
  { id: 'system', label: 'מערכת', icon: <IconGear /> },
  { id: 'tasks', label: 'אוטומציות', icon: <IconBell /> },
  { id: 'tools', label: 'הרשאות כלים', icon: <IconSpark /> },
  { id: 'security', label: 'אבטחה', icon: <IconShield /> },
  { id: 'evals', label: 'בדיקות מודל', icon: <IconCheck /> },
  { id: 'calls', label: 'יומן המודל', icon: <IconTerminal /> },
]

// ---------- small helpers ----------

const HHMM = new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit' })
const hhmm = (ts: number) => HHMM.format(new Date(ts * 1000))
const k = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(Math.round(n)))
const gb = (mib: number) => (mib / 1024).toFixed(1)

function ago(ts: number | null): string {
  if (!ts) return '—'
  const s = Date.now() / 1000 - ts
  if (s < 90) return 'עכשיו'
  if (s < 3600) return `לפני ${Math.round(s / 60)} דק׳`
  if (s < 86400) return `לפני ${Math.round(s / 3600)} שע׳`
  return new Date(ts * 1000).toLocaleDateString('he-IL')
}

/** Load now, then again every `ms` while the window is in front. Returns the data, a reload, and
 *  a setter (a switch shows its new state from the core's answer, without waiting for the next poll). */
function usePoll<T>(load: () => Promise<T>, ms: number): [T | null, () => Promise<void>, (v: T) => void, string] {
  const [data, setValue] = useState<T | null>(null)
  const [error, setError] = useState('')
  const loader = useRef(load)
  const revision = useRef(0)
  useEffect(() => { loader.current = load })
  const refresh = useCallback(async () => {
    const request = ++revision.current
    try {
      const value = await loader.current()
      if (request === revision.current) { setValue(value); setError('') }
    } catch (e) {
      if (request === revision.current) setError(e instanceof Error && e.message ? e.message : 'לא נטען')
    }
  }, [])
  const setData = useCallback((value: T) => { revision.current++; setValue(value); setError('') }, [])
  useEffect(() => {
    void refresh()
    if (!ms) return
    const t = setInterval(() => { if (document.visibilityState === 'visible') void refresh() }, ms)
    return () => clearInterval(t)
  }, [refresh, ms])
  return [data, refresh, setData, error]
}

function Card({ title, aside, children, className = '' }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`ctl-card glass ${className}`}>
      {(title || aside) && <h3 className="ctl-card-h"><b>{title}</b><span className="sp" />{aside}</h3>}
      {children}
    </section>
  )
}

function Switch({ on, label, onChange, busy }: { on: boolean; label: string; onChange: (on: boolean) => void; busy?: boolean }) {
  return (
    <button className={`ctl-switch${on ? ' on' : ''}`} role="switch" aria-checked={on} aria-label={label} disabled={busy}
      onClick={() => onChange(!on)}><i /></button>
  )
}

function ControlOverview({ onChat, onTasks, onBack, openingChat }: {
  onChat: (id: string) => void; onTasks: () => void; onBack: () => void; openingChat: boolean
}) {
  const { state, setGameMode } = useBina()
  const [changingGameMode, setChangingGameMode] = useState(false)
  const [gameModeError, setGameModeError] = useState(false)
  const model = state.model
  const connected = state.connection === 'open'
  const connecting = state.connection === 'connecting'
  const approvals = connected ? Object.values(state.approvals) : []
  const approval = approvals[0]
  const activeConversations = connected && !model?.game_mode ? Object.keys(state.drafts) : []
  const id = state.currentId && activeConversations.includes(state.currentId) ? state.currentId : activeConversations[0]
  const draft = id ? state.drafts[id] : undefined
  const title = id ? state.conversations.find((item) => item.id === id)?.title : undefined
  const busy = model?.state === 'off' && model.detail?.startsWith('הכרטיס תפוס')
  const connection = connecting ? 'מתחברת…' : connected ? 'מחוברת' : 'מנותקת'
  const modelState = !connected || !model ? 'לא ידוע' : model.game_mode ? 'במצב משחק'
    : model.state === 'ready' ? 'טעון' : model.state === 'loading' ? 'בטעינה'
    : model.state === 'error' ? 'לא זמין' : 'לא טעון'
  const [tone, label, detail] = !connected ? connecting
    ? ['active', 'מתחברת למחשב', 'הפעולות יחזרו כשהחיבור יתחדש.']
    : ['offline', 'אין חיבור למחשב', 'בדקו שהמחשב פועל ושבינה פתוחה בו.']
    : approval ? ['waiting', 'מחכה לאישור שלך', approval.title]
    : model?.game_mode ? ['paused', 'בינה במצב משחק', 'המודל ייטען מחדש כשתצאו ממצב משחק.']
    : model?.state === 'error' ? ['error', 'המודל לא זמין', 'אפשר לבחור מודל מתפריט המודלים בצ׳אט.']
    : model?.state === 'loading' ? ['active', 'טוענת את המודל', 'בינה תוכל לענות לאחר הטעינה.']
    : busy ? ['waiting', 'מחכה לכרטיס הגרפי', 'המודל ייטען כשהכרטיס יתפנה.']
    : draft?.writing ? ['active', 'בינה מכינה פעולה', draft.writing.title]
    : draft?.content ? ['active', 'בינה עונה', title]
    : draft ? ['active', 'בינה קוראת את הבקשה', title]
    : model?.state === 'ready' ? ['ready', 'בינה מוכנה לעזור']
    : ['paused', 'המודל לא טעון', 'אפשר לבחור מודל מתפריט המודלים בצ׳אט.']
  const conversation = approval?.conversation_id ?? id
  const resume = connected && !!model?.game_mode && !conversation
  const toggleGameMode = async () => {
    if (!model || changingGameMode) return
    setChangingGameMode(true)
    setGameModeError(false)
    try { await setGameMode(!model.game_mode) }
    catch { setGameModeError(true) }
    finally { setChangingGameMode(false) }
  }
  return (
    <div className="ctl-overview">
      <section className={`ctl-hero state-${tone}`} aria-label="מצב בינה">
        <div className="ctl-hero-art" aria-hidden="true"><Rosette size={96} state={tone === 'active' ? 'thinking' : tone === 'waiting' ? 'loading' : ['paused', 'offline', 'error'].includes(tone) ? 'off' : 'ready'} /></div>
        <div className="ctl-hero-content">
          <div role="status" aria-atomic="true">
            <h2>{label}</h2>
            {detail && <p dir="auto">{detail}</p>}
          </div>
          <div className="ctl-hero-actions">
            {conversation ? <button className="btn primary" disabled={openingChat} onClick={() => onChat(conversation)}>
              {openingChat ? 'פותחת…' : approval ? 'לפתיחת האישור' : 'לשיחה הפעילה'}
            </button> : resume ? <button className="btn primary" disabled={changingGameMode} onClick={() => void toggleGameMode()}>
              {changingGameMode ? 'מעדכנת…' : 'לצאת ממצב משחק'}
            </button> : <button className="btn primary" onClick={onBack}>לצ׳אט עם בינה</button>}
            <button className="btn" onClick={onTasks}><IconCalendar aria-hidden="true" />משימות</button>
          </div>
        </div>
      </section>
      <dl className="ctl-overview-facts" aria-label="פעילות ומערכת">
        <div className={`ctl-overview-fact${approval ? ' has-approval' : ''}`}>
          <dt><IconBell aria-hidden="true" />פעילות</dt>
          <dd>{!connected ? 'לא זמינה כרגע' : approvals.length === 1 ? 'אישור אחד ממתין'
            : approvals.length > 1 ? `${approvals.length} אישורים ממתינים`
            : activeConversations.length === 1 ? 'שיחה אחת פעילה'
            : activeConversations.length > 1 ? `${activeConversations.length} שיחות פעילות` : 'אין פעילות כרגע'}</dd>
        </div>
        <div className="ctl-overview-fact">
          <dt><IconTerminal aria-hidden="true" />חיבור למחשב</dt>
          <dd><span className={connected ? 'ctl-connected' : undefined}>{connection}</span></dd>
        </div>
        <div className="ctl-overview-fact ctl-overview-model">
          <dt><IconSpark aria-hidden="true" />מודל מקומי</dt>
          <dd>
            <span>{connected && model?.profile && <bdi>{displayModel(model.profile)}</bdi>}
              <span className={connected && model?.profile ? 'ctl-model-state' : undefined}>{modelState}</span></span>
            {connected && model && !resume && <button className="btn ctl-game" disabled={changingGameMode}
              onClick={() => void toggleGameMode()}><IconGame aria-hidden="true" />{changingGameMode ? 'מעדכנת…' : model.game_mode ? 'לצאת ממצב משחק' : 'להפעיל מצב משחק'}</button>}
          </dd>
        </div>
      </dl>
      {gameModeError && <p className="ctl-overview-error form-error" role="alert">מצב המשחק לא השתנה. אפשר לנסות שוב.</p>}
    </div>
  )
}

// ---------- system diagnostics ----------

/** "Qwen3.6-35B-A3B-UD-IQ4_XS.gguf" -> "3B פעילים מתוך 35B" (a mixture of experts uses part of itself per token). */
function moe(file: string): string | null {
  const m = file.match(/(\d+(?:\.\d+)?)B-A(\d+(?:\.\d+)?)B/i)
  return m ? `${m[2]}B פעילים מתוך ${m[1]}B` : null
}

function ModelCard({ brain }: { brain: ControlBrain | null }) {
  const { state, loadProfile } = useBina()
  const m = state.model
  const p = brain?.profile
  const tps = brain?.last_call?.tps
  return (
    <Card title="המודל המקומי">
      <div className="ctl-model"><span className="n">{p ? displayModel(p.name) : '…'}</span><span className="f">{p?.file ?? ''}</span></div>
      <div className="ctl-facts">
        <div><small>מבנה</small><b>{p ? moe(p.file) ?? 'מודל צפוף' : '…'}</b></div>
        <div><small>מהירות אחרונה</small><b dir="ltr">{tps ? `${tps.toFixed(1)} tok/s` : '—'}</b></div>
        <div><small>ראייה</small><b>{p ? (p.vision ? 'רואה תמונות' : 'בלי') : '…'}</b></div>
      </div>
      <div className="ctl-row">
        {state.profiles.map((x) => (
          <button key={x.name} className={`btn sm${m?.profile === x.name ? ' on' : ''}`} disabled={m?.profile === x.name && m.state !== 'error'}
            onClick={() => void loadProfile(x.name)} dir="ltr">{displayModel(x.name)}</button>
        ))}
      </div>
    </Card>
  )
}

function GpuCard({ brain }: { brain: ControlBrain | null }) {
  const g = brain?.gpu
  const [card, , setCard] = usePoll(api.control.gpu, 5000)
  const [adding, setAdding] = useState('')
  const setGames = (games: string[]) => void api.control.setGames(games).then(setCard).catch(() => {})
  const used = g ? (100 * g.used_mib) / g.total_mib : 0
  return (
    <Card title="זיכרון ה-GPU" aside={g ? <span className="big" dir="ltr">{gb(g.used_mib)} / {gb(g.total_mib)} GB</span> : null}>
      {g ? (<>
        <div className="ctl-meter"><i style={{ width: `${used}%`, background: used > 92 ? 'var(--bad)' : 'var(--amber)' }} /></div>
        <div className="ctl-legend">
          <span style={{ '--c': 'var(--amber)' } as CSSProperties}>בשימוש {gb(g.used_mib)} GB</span>
          <span>{g.temp_c}°C</span><span>עומס {g.busy}%</span><span className="muted" dir="ltr">{g.name.replace('NVIDIA GeForce ', '')}</span>
        </div>
      </>) : <div className="muted">אין קריאה מהכרטיס כרגע</div>}
      {card?.watching && (<>
        <div className="ctl-on-card">
          <small>על הכרטיס עכשיו</small>
          {card.occupants.length ? card.occupants.map((o) => (
            <span key={o.pid} className={`ctl-tag${o.bina ? ' amber' : o.mb >= card.heavy_mb ? ' warn' : ''}`}>
              {o.bina ? 'בינה' : o.name} <b dir="ltr">{(o.mb / 1024).toFixed(1)}GB</b></span>
          )) : <span className="muted">אף אחד</span>}
        </div>
        <div className="ctl-on-card">
          <small>משחקים שמורידים את בינה מהכרטיס לבד</small>
          {card.games.map((name) => (
            <span key={name} className={`ctl-tag${card.running.includes(name) ? ' amber' : ''}`} dir="ltr">{name}
              <button className="ctl-x" aria-label={`להסיר את ${name}`}
                onClick={() => setGames(card.games.filter((x) => x !== name))}>×</button></span>
          ))}
          <form className="ctl-add" onSubmit={(e) => { e.preventDefault(); if (adding.trim()) { setGames([...card.games, adding.trim()]); setAdding('') } }}>
            <input className="field" dir="ltr" value={adding} onChange={(e) => setAdding(e.target.value)}
              placeholder="process name, e.g. RocketLeague" aria-label="להוסיף משחק" />
          </form>
        </div>
        <div className="muted ctl-small">
          משחק מהרשימה נפתח: בינה יורדת מהכרטיס, וחוזרת דקה אחרי שהוא נסגר. משהו אחר שתופס יותר מ-{(card.heavy_mb / 1024).toFixed(1)}GB:
          היא לא נטענת עליו, ואם היא כבר טעונה, רק התראה במחשב.
        </div>
      </>)}
    </Card>
  )
}

function ContextCard({ brain }: { brain: ControlBrain | null }) {
  const c = brain?.context
  if (!brain || !c) {
    return <Card title="חלון ההקשר (Context)"><div className="muted">המודל לא טעון</div></Card>
  }
  // the fixed part of every request, from its size in characters: "בערך", and said so
  const sys = brain.fixed_chars.system / brain.chars_per_token
  const tools = brain.fixed_chars.tools / brain.chars_per_token
  const conv = Math.max(0, c.used - sys - tools)
  const pct = (n: number) => `${Math.min(100, (100 * n) / c.n_ctx)}%`
  return (
    <Card title="חלון ההקשר בבקשה האחרונה" aside={<span className="big" dir="ltr">{k(c.used)} / {k(c.n_ctx)}</span>}>
      <div className="ctl-meter">
        <i style={{ width: pct(Math.min(sys, c.used)), background: 'var(--text-3)' }} />
        <i style={{ width: pct(Math.min(tools, Math.max(0, c.used - sys))), background: 'var(--amber)' }} />
        <i style={{ width: pct(conv), background: 'var(--teal)' }} />
      </div>
      <div className="ctl-legend">
        <span style={{ '--c': 'var(--text-3)' } as CSSProperties}>ההוראות שלה ~{k(sys)}</span>
        <span style={{ '--c': 'var(--amber)' } as CSSProperties}>הכלים ~{k(tools)}</span>
        <span style={{ '--c': 'var(--teal)' } as CSSProperties}>השיחה ~{k(conv)}</span>
      </div>
    </Card>
  )
}

function System() {
  const [brain, refresh, , error] = usePoll(api.control.brain, 5000)
  const [showSearchDiagnostics, setShowSearchDiagnostics] = useState(false)
  return <>
    {error && <div className="ctl-row" role="alert">
      <span>נתוני המערכת לא התעדכנו.</span><button className="btn sm" onClick={refresh}>לנסות שוב</button>
    </div>}
    <div className="ctl-system">
      <div className="ctl-stack">
        <ModelCard brain={brain} />
        <ContextCard brain={brain} />
      </div>
      <GpuCard brain={brain} />
    </div>
    <details className="ctl-system-extra ctl-card glass" onToggle={(e) => setShowSearchDiagnostics(e.currentTarget.open)}>
      <summary>מודל החיפוש</summary>
      {showSearchDiagnostics && <SemanticCard />}
    </details>
  </>
}

// ---------- tools ----------

const LEVEL: Record<string, [string, string, string]> = { // level -> [label, tone, what it means]
  read: ['קריאה', 'ok', 'רצים מיד, בלי לשנות שום דבר שלך'],
  write: ['משנים מידע', 'amber', 'פועלים לפי סוג הפעולה וכללי האישור'],
  external: ['כלים חיצוניים', 'warn', 'חלק מהפעולות שולחות מידע; האישור נקבע לפי הפעולה וההרשאות'],
}

function Tools() {
  const [tools, refresh, setTools, error] = usePoll(api.control.tools, 30000)
  const [busy, setBusy] = useState('')
  const [problem, setProblem] = useState('')
  const flip = async (t: ControlTool, on: boolean) => {
    setProblem('')
    setBusy(t.name)
    try { setTools(await api.control.setTool(t.name, on)) }
    catch { setProblem(t.name) }
    finally { setBusy('') }
  }
  if (!tools && !error) return <div className="muted" role="status">טוענת כלים…</div>
  return (<>
    {error && <div className="ctl-row" role="alert"><span>רשימת הכלים לא התעדכנה.</span><button className="btn sm" onClick={refresh}>לנסות שוב</button></div>}
    <p className="ctl-intro">כל הכלים של בינה. כלי כבוי לא מוצע לה בכלל, ואם היא בכל זאת מבקשת אותו, הבקשה נדחית.</p>
    {tools && (['read', 'write', 'external'] as const).map((lv) => {
      const group = tools.filter((t) => t.level === lv)
      const [label, tone, what] = LEVEL[lv]
      return (
        <Card key={lv} title={<span className={`ctl-tag ${tone}`}>{label}</span>} aside={what}>
          <div className="ctl-tools">
            {group.map((t) => (
                <div key={t.name} className={`ctl-tool${t.enabled ? '' : ' off'}`}>
                  <div className="who">
                    <b>{t.title}</b><code dir="ltr">{t.name}</code>
                    {t.auto_when_safe && <span className="ctl-tag">פקודות קריאה בלי אישור</span>}
                    {t.asks_after_outside && <span className="ctl-tag amber">אחרי תוכן מבחוץ: באישור</span>}
                  </div>
                  <Switch on={t.enabled} busy={!!busy} label={`${t.title}: ${t.enabled ? 'פעיל' : 'כבוי'}`} onChange={(on) => void flip(t, on)} />
                  {busy === t.name && <span className="ctl-action-message muted" role="status">שומרת…</span>}
                  {problem === t.name && <span className="ctl-action-message form-error" role="alert">בינה לא קיבלה אישור שהשינוי נשמר. אפשר לנסות שוב.</span>}
                  <details className="about"><summary>מה בינה קוראת על הכלי</summary><p dir="ltr">{t.about}</p></details>
                </div>
            ))}
          </div>
        </Card>
      )
    })}
  </>)
}

// ---------- security ----------

function Security() {
  const [sec, refresh, setSec, error] = usePoll(api.control.security, 10000)
  const [busy, setBusy] = useState('')
  const [problem, setProblem] = useState('')
  const toggle = async () => {
    if (!sec) return
    const open = !sec.home_network
    if (open && !confirm('לפתוח את בינה לכל מכשיר ברשת הביתית? הוא עדיין יצטרך קוד חיבור, אבל יראה שבינה קיימת, והתעבורה ב-Wi-Fi לא מוצפנת.')) return
    setBusy('network'); setProblem('')
    try { setSec(await api.control.setNetwork(open)) }
    catch { setProblem('network') }
    finally { setBusy('') }
  }
  const disconnect = async (d: Device) => {
    if (!confirm(`לנתק את "${d.name}"? הוא יצטרך חיבור מחדש.`)) return
    setBusy(d.id); setProblem('')
    try { await api.removeDevice(d.id); await refresh() }
    catch { setProblem(d.id) }
    finally { setBusy('') }
  }
  const loadStatus = error ? <div className="ctl-row" role="alert"><span>נתוני האבטחה לא התעדכנו.</span><button className="btn sm" onClick={refresh}>לנסות שוב</button></div> : null
  if (!sec) return loadStatus ?? <div className="muted" role="status">טוענת נתוני אבטחה…</div>
  return (<>
    {loadStatus}
    <Card title="הרשת הביתית (Wi-Fi)" className="ctl-net">
      <div className="ctl-line big">
        <span className={`dot ${sec.home_network ? '' : 'ready'}`} />
        <b>{sec.home_network ? 'פתוחה: כל מכשיר ב-Wi-Fi רואה שבינה קיימת' : 'סגורה: רק המחשב הזה ו-Tailscale'}</b>
        <span className="sp" />
        <Switch on={!sec.home_network} busy={!!busy} label="רק המחשב ו-Tailscale" onChange={() => void toggle()} />
      </div>
      <p className="muted">
        {sec.home_network
          ? 'מכשיר ברשת עדיין צריך קוד חיבור כדי לעשות משהו. סגירה משאירה רק את המחשב הזה ואת הטלפון דרך Tailscale (מוצפן, ועובד גם מחוץ לבית).'
          : 'מכשיר ב-Wi-Fi מקבל סירוב לכל דבר, עוד לפני שהוא יודע שבינה כאן. הטלפון מגיע דרך Tailscale.'}
        {sec.home_network !== sec.home_network_in_toml && ' (נקבע כאן, ולא ב-bina.toml)'}
      </p>
      {busy === 'network' && <p className="muted" role="status">שומרת…</p>}
      {problem === 'network' && <p className="form-error" role="alert">בינה לא קיבלה אישור שהגדרת הרשת נשמרה. אפשר לנסות שוב.</p>}
    </Card>
    <Card title="מכשירים" aside="לכל אחד מפתח משלו">
      <div className="ctl-devices">
        {sec.devices.map((d) => (
          <div key={d.id} className="ctl-line">
            <span className={`dot ${d.online ? 'ready' : ''}`} />
            <b>{d.name}</b>{d.current && <span className="ctl-tag amber">המכשיר הזה</span>}
            <span className="sp" /><span className="muted" dir="ltr">{d.last_ip ?? ''}</span><span className="muted">{ago(d.last_seen)}</span>
            {!d.current && (
              <button className="icon-btn" aria-label={`ניתוק ${d.name}`} disabled={!!busy} onClick={() => void disconnect(d)}><IconTrash /></button>
            )}
          </div>
        ))}
      </div>
      {busy && busy !== 'network' && <p className="muted" role="status">מנתקת מכשיר…</p>}
      {problem && problem !== 'network' && <p className="form-error" role="alert">בינה לא קיבלה אישור שהמכשיר נותק. אפשר לנסות שוב.</p>}
    </Card>
    <Card title="יומן האבטחה" aside="החדש למעלה">
      <div className="ctl-events">
        {sec.events.map((e, i) => (
          <div key={`${e.at}-${i}`} className="ctl-sec-ev">
            <span className="t" dir="ltr">{hhmm(e.at)}</span><span className={`ctl-tag ${e.tone}`}>{e.kind}</span>
            <span className="x" dir="ltr">{e.text}</span>
          </div>
        ))}
      </div>
    </Card>
  </>)
}

// ---------- evals ----------

function Evals() {
  const [ev, refresh, , error] = usePoll(api.control.evals, 0)
  const [problem, setProblem] = useState('')
  const running = !!ev?.runner.running
  useEffect(() => {
    if (!running) return
    const t = setInterval(refresh, 5000)
    return () => clearInterval(t)
  }, [running, refresh])
  if (!ev) return <div className="muted">{error || 'רגע…'}</div>
  const run = () => { setProblem(''); api.control.runEvals().then(refresh, (e: Error) => setProblem(e.message)) }
  const SUITE: Record<string, string> = { tools: 'כלים', assistant: 'עוזרת', memory: 'זיכרון' }
  const r = ev.runner
  return (<>
    <Card title="להריץ בדיקות" aside={`על ${displayModel(ev.default_profile)}, כל הסטים, פעם אחת`}>
      <p className="muted">כ-120 מקרים מומצאים (בלי מידע שלך) שבודקים שבינה בוחרת את הכלי הנכון, עונה כמו שצריך וזוכרת נכון. לוקח כ-15 דקות, ועוצר כל פעם שמישהו כותב לה.</p>
      <div className="ctl-row">
        <button className="btn primary" disabled={running} onClick={run}>{running ? 'רצות עכשיו…' : 'להריץ עכשיו'}</button>
        {r.started && <span className="muted">{running ? `התחילו ${ago(r.started)}` : r.exit_code === 0 ? `הסתיימו (${ago(r.started)})` : r.exit_code != null ? 'נעצרו עם שגיאה' : ''}</span>}
      </div>
      {problem && <div className="form-error">{problem}</div>}
      {r.tail && <pre className="ctl-pre" dir="ltr">{r.tail}</pre>}
    </Card>
    <Card title="התוצאות האחרונות" aside={ev.summary.day ?? ''}>
      {ev.summary.runs.length === 0 ? <div className="muted">עוד אין תוצאות</div> : (
        <div className="ctl-eval-table">
          {ev.summary.runs.map((x) => (
            <details key={`${x.model}-${x.suite}`} className={`ctl-eval${x.right === x.total ? ' clean' : ''}`}>
              <summary>
                <span dir="ltr" className="m">{displayModel(x.model)}</span><span>{SUITE[x.suite] ?? x.suite}</span>
                <span className="sp" /><b dir="ltr">{x.right}/{x.total}</b>
                {x.median_s != null && <span className="muted" dir="ltr">{x.median_s}s</span>}
              </summary>
              {x.failed.length === 0 ? <p className="muted">הכל עבר</p> : x.failed.map((f, i) => (
                <div key={i} className="ctl-fail"><b dir="ltr">{f.case}</b> <span className="muted" dir="ltr">{f.problem}</span><div dir="auto">{f.said}</div></div>
              ))}
            </details>
          ))}
        </div>
      )}
    </Card>
  </>)
}

// ---------- search by meaning (embed.py) ----------

function SemanticCard() {
  const [s, refresh] = usePoll(api.control.embeddings, 4000)
  const [problem, setProblem] = useState('')
  if (!s) return null
  const mb = (n: number) => `${Math.round(n / 1_000_000)} MB`
  const get = () => {
    if (!confirm(`להוריד את ${s.model} מ-Hugging Face (${mb(s.size)})? הוא רץ על המעבד, לא על ה-GPU, והכל נשאר במחשב.`)) return
    setProblem('')
    api.control.downloadEmbeddings().then(refresh, (e: Error) => setProblem(e.message))
  }
  const d = s.download
  const [mi, mt] = s.indexed.memory
  const [gi, gt] = s.indexed.message
  return (
    <Card title="חיפוש לפי משמעות" aside={s.ready ? <span className="ctl-tag ok">פעיל</span> : s.present ? <span className="ctl-tag warn">נטען…</span> : null}>
      <p className="muted">בלי זה בינה מוצאת רק את אותן מילים: "מזגן" רק איפה שכתוב "מזגן". עם זה היא מוצאת גם "חם לי בסלון". מודל קטן ({s.model}) שרץ על המעבד, וכל מה שהוא מחשב נשאר במחשב.</p>
      {s.present ? (
        <div className="ctl-legend">
          <span>זיכרונות: {mi} מתוך {mt}</span><span>הודעות: {gi} מתוך {gt}</span>
          {(mi < mt || gi < gt) && <span className="muted">ממשיכה לעבור עליהן כשהיא פנויה</span>}
        </div>
      ) : d.status === 'running' ? (<>
        <div className="ctl-meter"><i style={{ width: `${(100 * d.done) / d.total}%`, background: 'var(--amber)' }} /></div>
        <div className="muted">מורידה… {mb(d.done)} מתוך {mb(d.total)}</div>
      </>) : (
        <div className="ctl-row">
          <button className="btn primary" onClick={get}>להוריד ולהפעיל ({mb(s.size)})</button>
          {d.status === 'failed' && <span className="form-error">ההורדה לא הצליחה: {d.error}</span>}
        </div>
      )}
      {problem && <div className="form-error">{problem}</div>}
    </Card>
  )
}

// ---------- scheduled tasks ----------

const REPEAT_LABEL: Record<string, string> = { '': 'פעם אחת', daily: 'כל יום', weekly: 'כל שבוע', monthly: 'כל חודש', yearly: 'כל שנה' }
const DAY_TIME = new Intl.DateTimeFormat('he-IL', { weekday: 'short', day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' })

/** The next whole hour, as the local "2026-11-21T08:00" an <input type="datetime-local"> wants. */
function nextHour(): string {
  const d = new Date(Date.now() + 3_600_000)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:00`
}

const EMPTY_TASK = () => ({ title: '', instructions: '', when: nextHour(), repeat: 'daily' })
const TASK_STATUS: Record<NonNullable<ControlTask['status']>, [string, string]> = {
  queued: ['ממתינה בתור', 'amber'], running: ['רצה', 'amber'], succeeded: ['הסתיימה', 'ok'],
  failed: ['נכשלה', 'bad'], skipped: ['דולגה', 'warn'], cancelled: ['בוטלה', 'warn'],
}

function Tasks({ onChat }: { onChat: (id: string) => void }) {
  const [tasks, refresh, setTasks, error] = usePoll(api.control.tasks, 2500)
  const [form, setForm] = useState(EMPTY_TASK)
  const [problem, setProblem] = useState<{ id: number | null; text: string } | null>(null)
  const [busy, setBusy] = useState<{ id: number | null; action: 'add' | 'run' | 'cancel' } | null>(null)
  const add = async () => {
    setProblem(null); setBusy({ id: null, action: 'add' })
    try { setTasks(await api.control.addTask(form)); setForm(EMPTY_TASK()) }
    catch (e) { setProblem({ id: null, text: `לא ניתן להוסיף את המשימה${e instanceof Error && e.message ? ` · ${e.message}` : ''}` }) }
    finally { setBusy(null) }
  }
  const run = async (t: ControlTask) => {
    setProblem(null); setBusy({ id: t.id, action: 'run' })
    try { await api.control.runTask(t.id); await refresh() }
    catch (e) { setProblem({ id: t.id, text: `לא ניתן להתחיל את המשימה${e instanceof Error && e.message ? ` · ${e.message}` : ''}` }) }
    finally { setBusy(null) }
  }
  const remove = async (t: ControlTask) => {
    if (!confirm(`לבטל את כל ההפעלות העתידיות של "${t.title}"?`)) return
    setProblem(null); setBusy({ id: t.id, action: 'cancel' })
    try { await api.cancelReminder(t.id); await refresh() }
    catch { setProblem({ id: t.id, text: 'בינה לא קיבלה אישור שהמשימה בוטלה. אפשר לנסות שוב.' }) }
    finally { setBusy(null) }
  }
  return (<>
    <p className="ctl-intro">בינה מפעילה משימות בזמנים שקבעת. את התוצאות אפשר לראות ב״ההודעות של בינה״ ובשיחה המשותפת ״הפעולות של בינה״. כלים פועלים לפי ההרשאות שקבעת.</p>
    <Card title="המשימות" aside={tasks ? String(tasks.length) : ''}>
      {error && <div className="ctl-row" role="alert"><span>סטטוס המשימות לא התעדכן.</span><button className="btn sm" onClick={refresh}>לנסות שוב</button></div>}
      {!tasks ? !error && <div className="muted" role="status">טוענת משימות…</div> : tasks.length === 0 ? <div className="muted">עוד אין משימות קבועות</div> : (
        <div className="ctl-tasks">
          {tasks.map((t) => {
            const [status, tone] = t.status ? TASK_STATUS[t.status] : ['מתוזמנת', '']
            const pending = t.pending !== false
            const active = t.status === 'queued' || t.status === 'running'
            const showTime = t.last_run !== null && !active
            const showChat = t.conversation_id && t.status && !active
            return (
              <div key={t.id} className="ctl-task">
                <div className="who"><b>{t.title}</b><span className="ctl-tag">{t.repeat ? repeatName(t.repeat) : 'פעם אחת'}</span>
                  <span className={`ctl-tag ${tone}`}>{status}{showTime ? ` · ${ago(t.last_run)}` : ''}</span>
                  {pending && <span className="muted">הבאה: {DAY_TIME.format(new Date(t.due_at * 1000))}</span>}
                </div>
                <p dir="auto">{t.instructions}</p>
                {t.last_error && <p className="ctl-task-error" dir="auto">{t.last_error}</p>}
                {problem?.id === t.id && <div className="form-error" role="alert" dir="auto">{problem.text}</div>}
                <div className="ctl-row">
                  {pending && <button className="btn sm" disabled={!!busy || active} onClick={() => void run(t)}>
                    {busy?.id === t.id && busy.action === 'run' ? 'שולחת…' : 'להריץ עכשיו'}
                  </button>}
                  {showChat && <button className="btn sm" onClick={() => onChat(t.conversation_id!)}>לשיחת המשימה</button>}
                  <span className="sp" />
                  {pending && <button className="icon-btn" disabled={!!busy} aria-label={`ביטול ${t.title}`} onClick={() => void remove(t)}><IconTrash /></button>}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </Card>
    <Card title="משימה חדשה">
      <div className="ctl-form">
        <label>שם<input className="field" value={form.title} maxLength={60} placeholder="סיכום בוקר"
          onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
        <label>מה בינה תעשה<textarea className="field" rows={3} value={form.instructions} maxLength={1000}
          placeholder="תסכמי לי מה יש לי ביומן היום, ואם יש משהו שצריך להכין"
          onChange={(e) => setForm({ ...form, instructions: e.target.value })} /></label>
        <div className="ctl-row">
          <label>מתי בפעם הראשונה<input className="field" type="datetime-local" value={form.when} dir="ltr"
            onChange={(e) => setForm({ ...form, when: e.target.value })} /></label>
          <label>כל כמה זמן<select className="field" value={form.repeat} onChange={(e) => setForm({ ...form, repeat: e.target.value })}>
            {Object.entries(REPEAT_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select></label>
        </div>
        {problem && problem.id === null && <div className="form-error" role="alert" dir="auto">{problem.text}</div>}
        <div className="ctl-row"><span className="sp" />
          <button className="btn primary" disabled={!!busy || !form.title.trim() || form.instructions.trim().length < 5} onClick={() => void add()}>
            {busy?.action === 'add' ? 'מוסיפה…' : 'להוסיף'}
          </button></div>
      </div>
    </Card>
  </>)
}

// ---------- the call log ----------

const ROLE: Record<string, string> = { user: 'ממך', assistant: 'ממנה', tool: 'תוצאת כלי', system: 'הוראות' }

function Calls() {
  const [calls, refresh, , error] = usePoll(() => api.control.calls(40), 0)
  if (!calls) return <div className="muted">{error || 'רגע…'}</div>
  return (<>
    <div className="ctl-row"><p className="ctl-intro">כל קריאה למודל: מה היה חדש ב-prompt, מה חזר, וכמה זמן לקח. ‏40 האחרונות, החדשה למעלה.</p>
      <span className="sp" /><button className="btn sm" onClick={refresh}>לרענן</button></div>
    <div className="ctl-calls">
      {calls.map((c: ControlCall, i) => (
        <details key={`${c.at}-${i}`} className="ctl-call glass">
          <summary>
            <span className="t" dir="ltr">{c.at ? hhmm(c.at) : ''}</span>
            <span className="m" dir="ltr">{displayModel(c.profile)}{c.think ? ' · think' : ''}</span>
            {c.kind !== 'chat' && <span className="ctl-tag">{c.kind === 'memory_review' ? 'סקירת זיכרון' : c.kind}</span>}
            <span className="what" dir="auto">{c.tool_calls.length ? `→ ${c.tool_calls.map((x) => x.name).join(', ')}` : c.answer.slice(0, 120) || '…'}</span>
            <span className="sp" />
            <span className="n" dir="ltr">{k((c.prompt_tokens ?? 0) + (c.cached_tokens ?? 0))} → {c.output_tokens ?? 0}</span>
            {c.tps ? <span className="n" dir="ltr">{c.tps.toFixed(1)} tok/s</span> : null}
            {c.wall_s ? <span className="n" dir="ltr">{c.wall_s.toFixed(1)}s</span> : null}
            {c.stopped && <span className="ctl-tag warn">נעצר</span>}
            {c.finish === 'length' && <span className="ctl-tag bad">נחתך</span>}
          </summary>
          <div className="body">
            {c.new.map((m, j) => <div key={j} className="msg"><span className="ctl-tag">{ROLE[m.role] ?? m.role}</span><p dir="auto">{m.text}</p></div>)}
            {c.reasoning && <div className="msg"><span className="ctl-tag">חשיבה</span><p dir="auto">{c.reasoning}</p></div>}
            {c.answer && <div className="msg"><span className="ctl-tag amber">התשובה</span><p dir="auto">{c.answer}</p></div>}
            {c.tool_calls.map((x, j) => <div key={j} className="msg"><span className="ctl-tag amber">{x.name}</span><pre dir="ltr">{x.arguments}</pre></div>)}
          </div>
        </details>
      ))}
    </div>
  </>)
}

// ---------- the room ----------

export function ControlRoom({ onClose, onTasks, onTaskChat }: {
  onClose: () => void; onTasks: () => void; onTaskChat: (id: string) => void
}) {
  const { state, open } = useBina()
  const compact = useCompactView()
  const showDiagnostics = !isNativeApp && !compact
  const [selected, setSelected] = useState<Section | null>(null)
  const [openingChat, setOpeningChat] = useState(false)
  const [chatError, setChatError] = useState(false)
  const main = useRef<HTMLElement>(null)
  const section = showDiagnostics ? selected : null
  const go = (s: Section | null) => {
    setSelected(s)
    setChatError(false)
    main.current?.scrollTo({ top: 0 })
  }
  useBack(true, section ? () => go(null) : onClose)
  const toChat = async (id: string) => {
    if (openingChat) return
    const source = state.conversations.find((item) => item.id === id)
    if (source && isTaskChat(source.title)) {
      onTaskChat(id)
      return
    }
    setOpeningChat(true)
    setChatError(false)
    try {
      if (await open(id)) onClose()
      else setChatError(true)
    } catch {
      setChatError(true)
    } finally {
      setOpeningChat(false)
    }
  }
  const current = SECTIONS.find((s) => s.id === section)
  return (
    <div className="control scene">
      <header className="ctl-toolbar">
        <div className="ctl-brand"><Rosette size={36} /><h1>חדר הבקרה</h1></div>
        <div className="ctl-toolbar-actions">
          {showDiagnostics && <button className="btn sm ctl-diagnostics-toggle" aria-expanded={!!section} aria-controls="ctl-diagnostics-nav"
            onClick={() => go(section ? null : 'system')}>{section ? <IconChevron className="ctl-back-icon" aria-hidden="true" />
              : <IconGear aria-hidden="true" />}{section ? 'חזרה לסקירה' : 'אבחון מחשב'}</button>}
          <button className="icon-btn" aria-label="חזרה לבינה" onClick={onClose}><IconX /></button>
        </div>
      </header>
      {showDiagnostics && <div id="ctl-diagnostics-nav" className="ctl-diagnostics-nav" hidden={!section}>
        <nav className="ctl-nav" aria-label="אבחון במחשב">
          {SECTIONS.map((s) => (
            <button key={s.id} className={s.id === section ? 'on' : ''} aria-current={s.id === section} onClick={() => go(s.id)}>
              {s.icon}<span>{s.label}</span>
            </button>
          ))}
        </nav>
      </div>}
      <main className="ctl-main" ref={main}>
        {current && <h2 className="ctl-section-title">{current.label}</h2>}
        {chatError && <p className="ctl-overview-error form-error" role="alert">השיחה לא נפתחה. אפשר לנסות שוב.</p>}
        {!section && <ControlOverview onChat={toChat} onTasks={onTasks} onBack={onClose} openingChat={openingChat} />}
        {section === 'system' && <System />}
        {section === 'tools' && <Tools />}
        {section === 'security' && <Security />}
        {section === 'evals' && <Evals />}
        {section === 'calls' && <Calls />}
        {section === 'tasks' && <Tasks onChat={onTaskChat} />}
      </main>
    </div>
  )
}
