// The security-print engravings (28.11), drawn from math rather than shipped as images.
// - The rosette: Bina's mark. Sine-modulated circles turned around one centre, like a banknote's guilloche.
// - The note patterns: interlaced sine bands, one family per kind of thing, used as CSS masks so the lines
//   take the note's own text colour in both themes.

function rosettePath(): string {
  let d = ''
  for (let i = 0; i < 22; i++) {
    const phase = (i / 22) * Math.PI * 2
    for (let t = 0; t <= 360; t += 4) {
      const a = (t * Math.PI) / 180
      const r = 30 + 9 * Math.sin(7 * a + phase) + 4 * Math.sin(3 * a - phase)
      d += `${t ? 'L' : 'M'}${(50 + r * Math.cos(a)).toFixed(2)} ${(50 + r * Math.sin(a)).toFixed(2)}`
    }
  }
  return d
}

/** The rosette's path, in a 100×100 box. Computed once. */
export const ROSETTE = rosettePath()

export type NoteKind = 'approval' | 'message' | 'reminder' | 'task'

const BANDS: Record<NoteKind, (x: number, i: number) => number> = {
  approval: (x, i) => 60 + 34 * Math.sin(x / 27 + i * 0.45) * Math.cos(x / 61 - i * 0.2),
  message: (x, i) => 60 + 40 * Math.sin(x / 14 + i * 0.32) * Math.sin(x / 90 + i * 0.1),
  reminder: (x, i) => 60 + (8 + i * 3.4) * Math.sin(x / 34 + i * 0.6),
  task: (x, i) => 60 + 30 * Math.sin(x / 20 - i * 0.5) + 12 * Math.cos(x / 9 + i * 0.25),
}

/** Sets --engrave-<kind> on the document: a 340×120 tile of white lines, for `mask-image`. */
export function installEngravings(root: HTMLElement = document.documentElement): void {
  for (const [kind, band] of Object.entries(BANDS)) {
    let paths = ''
    for (let i = 0; i < 14; i++) {
      let d = ''
      for (let x = 0; x <= 340; x += 4) d += `${x ? 'L' : 'M'}${x} ${band(x, i).toFixed(1)}`
      paths += `<path d='${d}'/>`
    }
    const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='340' height='120' fill='none' stroke='white' stroke-width='.7'>${paths}</svg>`
    root.style.setProperty(`--engrave-${kind}`, `url("data:image/svg+xml,${encodeURIComponent(svg)}")`)
  }
}
