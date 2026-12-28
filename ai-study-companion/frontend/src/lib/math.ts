const SUPERSCRIPT_MAP: Record<string, string> = {
  '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
  '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹',
  '+': '⁺', '-': '⁻', '−': '⁻',
}

export function toSuperscript(value: string): string {
  return value.split('').map((ch) => SUPERSCRIPT_MAP[ch] ?? ch).join('')
}

/** Strip thousands separators; keep a plain decimal number for the backend parser. */
export function normalizeNumericInput(raw: string): string {
  return (raw || '').replace(/,/g, '').replace(/[−–]/g, '-').trim()
}

/** 4.0e-19 / 4.0 x 10^-19 / 10^-23 -> 4.0 × 10⁻¹⁹ / 10⁻²³ */
export function formatScientific(text: string): string {
  let out = text || ''
  out = out.replace(
    /([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[x×*]\s*10\s*\^?\s*\{?\s*([+-]?\d+)\s*\}?/g,
    (_, mantissa: string, exp: string) => `${mantissa} × 10${toSuperscript(exp)}`,
  )
  out = out.replace(
    /([+-]?(?:\d+(?:\.\d+)?|\.\d+))[eE]([+-]?\d+)/g,
    (_, mantissa: string, exp: string) => `${mantissa} × 10${toSuperscript(exp)}`,
  )
  out = out.replace(
    /\b10\s*\^\s*\{?\s*([+-]?\d+)\s*\}?/g,
    (_, exp: string) => `10${toSuperscript(exp)}`,
  )
  // Parenthesised powers like (x + 1)^2 are left intact for MathText/KaTeX.
  // Arrow used in limit notation.
  out = out.replace(/->/g, '→')
  return out
}
