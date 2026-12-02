// Text helpers shared by components.

const modelNames: Record<string, string> = { fast: 'Fast', smart: 'Smart', gemma: 'Pearl', 'gemma-26b': 'Gemma 26B', 'dicta-12b': 'Dicta 12B' }

export function displayModel(profile: string): string {
  return modelNames[profile] ?? profile
}

/** To the clipboard, also where the browser's own API isn't there (plain http on the home network). */
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text)
  const t = document.createElement('textarea')
  t.value = text
  t.style.position = 'fixed'
  t.style.opacity = '0'
  document.body.appendChild(t)
  t.select()
  document.execCommand('copy')
  t.remove()
}

/** Direction of a whole message by its letters, not its first word: Hebrew answers often open with an English term. */
export function textDir(text: string): 'rtl' | 'ltr' {
  const he = text.match(/[֐-׿]/g)?.length ?? 0
  const latin = text.match(/[A-Za-z]/g)?.length ?? 0
  return he === 0 && latin === 0 ? 'rtl' : he * 3 >= latin ? 'rtl' : 'ltr'
}
