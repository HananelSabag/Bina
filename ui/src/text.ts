// Text helpers shared by components.

const modelNames: Record<string, string> = { fast: 'Fast', smart: 'Smart', gemma: 'Pearl' }

export function displayModel(profile: string): string {
  return modelNames[profile] ?? profile
}

/** Direction of a whole message by its letters, not its first word: Hebrew answers often open with an English term. */
export function textDir(text: string): 'rtl' | 'ltr' {
  const he = text.match(/[֐-׿]/g)?.length ?? 0
  const latin = text.match(/[A-Za-z]/g)?.length ?? 0
  return he === 0 && latin === 0 ? 'rtl' : he * 3 >= latin ? 'rtl' : 'ltr'
}
