// Bina's mark: the guilloche rosette. It turns while she writes, draws itself while a model loads, and goes faint
// in game mode (the states come from the model status). Decorative: the status is always also said in words.

import { ROSETTE } from './engraving'

export type RosetteState = 'ready' | 'thinking' | 'loading' | 'off'

export function Rosette({ state = 'ready', size = 44, className = '' }: { state?: RosetteState; size?: number; className?: string }) {
  return (
    <svg className={`rosette ${className}`} data-state={state} width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <g><path pathLength={1} d={ROSETTE} /></g>
    </svg>
  )
}
