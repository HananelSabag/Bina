// Ctrl+K: search every conversation (titles and what was said) and the memory bank, from the
// keyboard. Arrows move, Enter opens, Esc closes. A memory opens Settings → memory.

import { motion } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import { api } from './api'
import { useBack } from './back'
import { useBina } from './context'
import { IconHeart, IconSearch } from './icons'
import { useModalFocus } from './modal'
import type { SearchResults } from './protocol'
import { isTaskChat } from './taskChat'

interface Hit { key: string; kind: 'conv' | 'msg' | 'mem'; title: string; text?: string; at?: number; id?: string }

const DATE = new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'numeric' })

/** The query's words in bold, so you see why it matched. */
function Marked({ text, q }: { text: string; q: string }) {
  const words = q.split(/\s+/).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (!words.length) return <>{text}</>
  const parts = text.split(new RegExp(`(${words.join('|')})`, 'gi'))
  return <>{parts.map((p, i) => (i % 2 ? <b key={i}>{p}</b> : p))}</>
}

export function SearchDialog({ onClose, onMemory }: { onClose: () => void; onMemory: () => void }) {
  const { open } = useBina()
  const [q, setQ] = useState('')
  const [found, setFound] = useState<{ query: string; res: SearchResults | null } | null>(null)
  const [sel, setSel] = useState(0)
  const { ref, present } = useModalFocus(onClose)
  useBack(present, onClose)
  const res = found?.query === q ? found.res : null
  const failed = found?.query === q && !found.res

  useEffect(() => {
    if (!q.trim()) return
    let live = true
    const t = setTimeout(() => {
      api.search(q).then(
        (res) => { if (live) setFound({ query: q, res }) },
        () => { if (live) setFound({ query: q, res: null }) },
      )
    }, 180)
    return () => { live = false; clearTimeout(t) }
  }, [q])

  const hits = useMemo<Hit[]>(() => {
    if (!res) return []
    const conversations = res.conversations.filter((c) => !isTaskChat(c.title))
    const seen = new Set(conversations.map((c) => c.id))
    return [
      ...conversations.map((c) => ({ key: `c${c.id}`, kind: 'conv' as const, title: c.title, at: c.updated_at, id: c.id })),
      // one line per conversation is enough: the newest message that matched
      ...res.messages.filter((m) => !isTaskChat(m.title) && !seen.has(m.conversation_id) && seen.add(m.conversation_id))
        .map((m) => ({ key: `m${m.id}`, kind: 'msg' as const, title: m.title, text: m.content, at: m.created_at, id: m.conversation_id })),
      ...res.memories.map((m) => ({ key: `z${m.id}`, kind: 'mem' as const, title: 'מהזיכרון', text: m.text })),
    ]
  }, [res])

  const pick = (h: Hit | undefined) => {
    if (!h) return
    if (h.kind === 'mem') onMemory()
    else void open(h.id ?? null)
    onClose()
  }

  return (
    <>
      <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
      <div className="palette-wrap" onClick={onClose} inert={!present}>
        <motion.div ref={ref} tabIndex={-1} className="palette glass" role="dialog" aria-modal aria-label="חיפוש" onClick={(e) => e.stopPropagation()}
          initial={{ opacity: 0, y: -8, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, scale: 0.98 }}
          transition={{ type: 'spring', bounce: 0, duration: 0.25 }}>
          <div className="palette-in">
            <IconSearch width={17} height={17} />
            <input data-modal-focus value={q} dir="auto" placeholder="חיפוש בשיחות ובזיכרון…" aria-label="חיפוש"
              onChange={(e) => { setQ(e.target.value); setSel(0) }}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return
                if (e.key === 'ArrowDown') { e.preventDefault(); setSel((s) => Math.max(0, Math.min(s + 1, hits.length - 1))) }
                else if (e.key === 'ArrowUp') { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)) }
                else if (e.key === 'Enter') pick(hits[sel])
              }} />
            <kbd>Esc</kbd>
          </div>
          {failed && <div className="palette-empty" role="alert">החיפוש לא נטען. אפשר לנסות שוב.</div>}
          {q.trim() && (
            <div className="palette-list" role="listbox">
              {res && hits.length === 0 && <div className="palette-empty">לא נמצא כלום</div>}
              {hits.map((h, i) => (
                <button key={h.key} role="option" aria-selected={i === sel} className={`palette-hit${i === sel ? ' on' : ''}`}
                  onMouseEnter={() => setSel(i)} onClick={() => pick(h)}>
                  <span className="ph-title" dir="auto">
                    {h.kind === 'mem' && <IconHeart width={13} height={13} />}
                    <Marked text={h.title || 'שיחה'} q={q} />
                    {h.at ? <i>{DATE.format(h.at * 1000)}</i> : null}
                  </span>
                  {h.text && <span className="ph-text" dir="auto"><Marked text={h.text} q={q} /></span>}
                </button>
              ))}
            </div>
          )}
        </motion.div>
      </div>
    </>
  )
}
