// "ההודעות של בינה" (21.11): what Bina sent on her own (task results, ready messages), and what she'll do by
// herself (scheduled tasks and routines). A push about a task opens this screen, not a chat. Each item can be
// answered: that opens the conversation about it.
import { motion } from 'motion/react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { repeatName } from './taskChat'
import { useBack } from './back'
import { IconTrash, IconX } from './icons'
import { useModalFocus } from './modal'
import type { BinaInbox } from './protocol'

const sheet = { type: 'spring', bounce: 0, duration: 0.35 } as const
const STANDING: Record<string, string> = { weather: 'מזג אוויר', web_search: 'חדשות' }

function when(ts: number): string {
  const d = new Date(ts * 1000)
  const time = d.toLocaleTimeString('he-IL', { hour: '2-digit', minute: '2-digit' })
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const days = Math.round((day(d) - day(new Date())) / 86_400_000)
  if (days === 0) return `היום ${time}`
  if (days === 1) return `מחר ${time}`
  if (days === -1) return `אתמול ${time}`
  return `${d.getDate()}.${d.getMonth() + 1} ${time}`
}

export function InboxDialog({ onClose, onChat }: { onClose: () => void; onChat: (id: string) => void }) {
  const [data, setData] = useState<BinaInbox | null>(null)
  const [tab, setTab] = useState<'sent' | 'planned'>('sent')
  const [loadError, setLoadError] = useState(false)
  const [problem, setProblem] = useState<{ id: number; text: string } | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const revision = useRef(0)
  const { ref, present } = useModalFocus(onClose)
  useBack(present, onClose)
  const load = useCallback(() => {
    const request = ++revision.current
    return api.inbox().then(
      (rows) => { if (request === revision.current) { setData(rows); setLoadError(false) } },
      () => { if (request === revision.current) setLoadError(true) },
    )
  }, [])
  useEffect(() => { void load() }, [load])
  const allow = async (id: number, allowed: string[]) => {
    setBusy(id); setProblem(null)
    try {
      const rows = await api.setAllowed(id, allowed)
      revision.current++; setData(rows); setLoadError(false)
    } catch { setProblem({ id, text: 'בינה לא קיבלה אישור שההרשאה נשמרה. אפשר לנסות שוב.' }) }
    finally { setBusy(null) }
  }
  const cancel = async (id: number, title: string) => {
    if (!confirm(`לבטל את «${title}»? זה עוצר את כל הפעמים הבאות.`)) return
    setBusy(id); setProblem(null)
    try { await api.cancelReminder(id); await load() }
    catch { setProblem({ id, text: 'בינה לא קיבלה אישור שהפעולה בוטלה. אפשר לנסות שוב.' }) }
    finally { setBusy(null) }
  }
  return (
    <>
      <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
      <div className="dialog-wrap" onClick={onClose} inert={!present}>
        <motion.div ref={ref} tabIndex={-1} className="dialog glass inbox" role="dialog" aria-modal aria-labelledby="inbox-title" onClick={(e) => e.stopPropagation()}
          initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }} transition={sheet}>
          <div className="dialog-head">
            <h2 id="inbox-title">תוצאות וטיוטות</h2>
            <button data-modal-focus className="icon-btn" aria-label="סגירה" onClick={onClose}><IconX /></button>
          </div>
          {loadError && <div className="row-end" role="alert"><span>ההודעות והתכנון לא התעדכנו.</span>
            <button className="btn sm" onClick={() => void load()} disabled={busy !== null}>לנסות שוב</button></div>}
          {!data && !loadError && <p className="muted" role="status">טוענת את ההודעות…</p>}
          <div className="inbox-tabs" role="tablist">
            <button role="tab" aria-selected={tab === 'sent'} className={tab === 'sent' ? 'on' : ''} onClick={() => setTab('sent')}>תוצאות וטיוטות</button>
            <button role="tab" aria-selected={tab === 'planned'} className={tab === 'planned' ? 'on' : ''} onClick={() => setTab('planned')}>
              מתוכננות{data?.planned.length ? ` · ${data.planned.length}` : ''}</button>
          </div>
          {tab === 'sent' && (
            <div className="inbox-list">
              {data && !data.sent.length && <p className="muted">עוד אין. כשבינה תסיים משימה קבועה או תכין הודעה, זה יופיע כאן.</p>}
              {data?.sent.map((x) => (
                <div key={x.key} className="inbox-item">
                  <div className="inbox-top"><b>{x.title}</b><span className="muted">{when(x.at)}</span></div>
                  <div className="inbox-body">{x.body}</div>
                  <div className="row-end">
                    {x.wa && <button className="btn primary sm" onClick={() => api.openOutside(x.wa!)}>לפתוח ב-WhatsApp</button>}
                    {x.conversation_id && <button className="btn sm" onClick={() => onChat(x.conversation_id!)}>לשיחת המשימה</button>}
                  </div>
                </div>
              ))}
            </div>
          )}
          {tab === 'planned' && (
            <div className="inbox-list">
              {data && !data.planned.length && <p className="muted">אין משימות קבועות. אפשר להוסיף שגרה במסך המשימות.</p>}
              {data?.planned.map((x) => (
                <div key={x.id} className="inbox-item">
                  <div className="inbox-top"><b>{x.title}</b><span className="muted">{when(x.due_at)} · {x.repeat ? repeatName(x.repeat) : 'פעם אחת'}</span></div>
                  {x.detail && <div className="inbox-body">{x.detail}</div>}
                  {x.kind === 'task' && (
                    <details className="inbox-details">
                      <summary>הרשאות קבועות{x.allowed.length ? ` · ${x.allowed.length}` : ''}</summary>
                      <div className="inbox-allow">
                        <span className="muted">מותר לה בלי לשאול:</span>
                      {Object.entries(STANDING).map(([tool, label]) => {
                        const on = x.allowed.includes(tool)
                        return (
                          <button key={tool} className={`btn sm${on ? ' on' : ''}`} aria-pressed={on} disabled={busy !== null}
                            onClick={() => void allow(x.id, on ? x.allowed.filter((t) => t !== tool) : [...x.allowed, tool])}>{label}</button>
                        )
                      })}
                      </div>
                    </details>
                  )}
                  {busy === x.id && <p className="muted" role="status">שומרת…</p>}
                  {problem?.id === x.id && <p className="form-error" role="alert">{problem.text}</p>}
                  <div className="row-end">
                    {x.conversation_id && <button className="btn sm" onClick={() => onChat(x.conversation_id!)}>לשיחת המשימה</button>}
                    <button className="icon-btn" aria-label={`לבטל את ${x.title}`} disabled={busy !== null} onClick={() => void cancel(x.id, x.title)}><IconTrash /></button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </motion.div>
      </div>
    </>
  )
}
