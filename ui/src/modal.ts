import { useIsPresent } from 'motion/react'
import { useEffectEvent, useLayoutEffect, useRef } from 'react'

const TABBABLE = 'a[href], button, input, select, textarea, summary, [tabindex], [contenteditable="true"]'

const dialogs: { element: HTMLDivElement; returnTo: HTMLElement | null }[] = []

/** Keep keyboard and scripted focus in the active dialog, and restore the trigger when it closes. */
export function useModalFocus(close: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  const present = useIsPresent()
  const dismiss = useEffectEvent(close)

  useLayoutEffect(() => {
    const element = ref.current
    if (!present || !element) return
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const previous = dialogs.at(-1)
    const entry = { element, returnTo: previous?.element.contains(active) ? previous.returnTo : active }
    dialogs.push(entry)
    const inside = () => dialogs.at(-1) === entry
    const first = () => (element.querySelector<HTMLElement>('[data-modal-focus]') ?? element).focus({ preventScroll: true })

    const onFocus = (e: FocusEvent) => { if (inside() && !element.contains(e.target as Node)) first() }
    const onKey = (e: KeyboardEvent) => {
      if (!inside() || e.defaultPrevented || e.isComposing) return
      if (e.key === 'Escape') {
        e.preventDefault()
        dismiss()
      } else if (e.key === 'Tab') {
        const tabbable = Array.from(element.querySelectorAll<HTMLElement>(TABBABLE)).filter((el) =>
          el.tabIndex >= 0 && !el.matches(':disabled') && el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible')
        const edge = e.shiftKey ? tabbable.at(-1) : tabbable[0]
        const boundary = e.shiftKey ? tabbable[0] : tabbable.at(-1)
        if (!edge || document.activeElement === boundary || !element.contains(document.activeElement)) {
          e.preventDefault()
          const next = edge ?? element
          next.focus()
        }
      }
    }

    first()
    document.addEventListener('focusin', onFocus)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('focusin', onFocus)
      document.removeEventListener('keydown', onKey)
      const top = inside()
      dialogs.splice(dialogs.indexOf(entry), 1)
      if (top && entry.returnTo?.isConnected) entry.returnTo.focus({ preventScroll: true })
    }
  }, [present])

  return { ref, present }
}
