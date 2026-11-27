import { useSyncExternalStore } from 'react'

const narrow = matchMedia('(max-width: 860px)')
const subscribe = (change: () => void) => {
  narrow.addEventListener('change', change)
  return () => narrow.removeEventListener('change', change)
}

export function useCompactView() {
  return useSyncExternalStore(subscribe, () => narrow.matches)
}
