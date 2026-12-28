import { Fragment, type ReactNode } from 'react'
import katex from 'katex'
import { formatScientific } from '../lib/math'

const SYMBOL_LATEX: Record<string, string> = {
  'd/dx': '\\frac{d}{dx}',
  eta_C: '\\eta_C',
  S_total: 'S_{\\text{total}}',
  S_new: 'S_{\\text{new}}',
  S_old: 'S_{\\text{old}}',
  Q_rev: 'Q_{\\text{rev}}',
  T_C: 'T_C',
  T_H: 'T_H',
  k_B: 'k_B',
  Delta: '\\Delta',
  Omega: '\\Omega',
  eta: '\\eta',
  ln: '\\ln',
  lim: '\\lim',
}

const SYMBOL_NAMES = Object.keys(SYMBOL_LATEX)
  .sort((a, b) => b.length - a.length)
  .map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  .join('|')

// Order matters: combined powers before bare symbols (so T_H^4 is not split
// into T_H and a plain ^4), and longer symbol names before prefixes.
const MATH_TOKEN_RE = new RegExp(
  `(\\([^()\\n]{1,24}\\))\\^([+-]?\\d+)` +           // group 1: (x+1)^2
  `|([A-Za-z0-9]+(?:_[A-Za-z0-9]+)?)\\^([+-]?\\d+)\\b` + // group 3: T_H^4, x^2
  `|(\\b(?:${SYMBOL_NAMES})\\b(?:\\s+[A-Za-z]\\b)?)`, // group 5: Delta U, k_B T
  'g',
)

function isProbableInlineLatex(inner: string): boolean {
  const s = inner.trim()
  if (!s || s.length > 240) return false
  if (/[\\^_{}=<>]/.test(s)) return true
  if (/[α-ωΑ-Ω]/.test(s)) return true
  // Binary operators require operands on both sides; this rejects prices like "$5-$10".
  if (/[A-Za-z0-9})\]]\s*[+\-*/=]\s*[A-Za-z0-9({\\[]/.test(s)) return true
  // Simple one-token formulas such as $x$ or $5$.
  if (!/\s/.test(s) && /^[+-]?[A-Za-z0-9.,]+$/.test(s)) return true
  return false
}

function renderKatex(latex: string, displayMode = false): string {
  try {
    return katex.renderToString(latex, {
      throwOnError: false,
      strict: 'ignore',
      displayMode,
      output: 'html',
    })
  } catch {
    return latex
  }
}

function katexSpan(latex: string, key: string): ReactNode {
  return (
    <span
      key={key}
      className="math-inline"
      // KaTeX output is generated locally from fixed LaTeX tokens, never raw HTML.
      dangerouslySetInnerHTML={{ __html: renderKatex(latex) }}
    />
  )
}

function renderPlainMath(text: string, keyPrefix: string): ReactNode[] {
  const prepared = formatScientific(text)
  const nodes: ReactNode[] = []
  let last = 0
  let match: RegExpExecArray | null
  let idx = 0
  MATH_TOKEN_RE.lastIndex = 0
  while ((match = MATH_TOKEN_RE.exec(prepared)) !== null) {
    if (match.index > last) {
      nodes.push(<Fragment key={`${keyPrefix}-t-${idx}`}>{prepared.slice(last, match.index)}</Fragment>)
    }
    if (match[1] && match[2]) {
      nodes.push(katexSpan(`${match[1]}^{${match[2]}}`, `${keyPrefix}-p-${idx}`))
    } else if (match[3] && match[4]) {
      nodes.push(katexSpan(`${match[3]}^{${match[4]}}`, `${keyPrefix}-p-${idx}`))
    } else if (match[5]) {
      const expr = match[5]
      const parts = expr.match(/^(\S+)(.*)$/)
      const head = parts?.[1] || expr
      const rest = parts?.[2] || ''
      // Render "Delta U" as one KaTeX expression so both symbols use the same font.
      nodes.push(katexSpan(`${SYMBOL_LATEX[head] || head}${rest}`, `${keyPrefix}-m-${idx}`))
    }
    last = match.index + match[0].length
    idx += 1
  }
  if (last < prepared.length) {
    nodes.push(<Fragment key={`${keyPrefix}-t-${idx}`}>{prepared.slice(last)}</Fragment>)
  }
  return nodes
}

/**
 * Shared renderer for questions, lessons, chat answers and feedback.
 * Converts ASCII scientific notation and common symbols (Delta, Omega, k_B, ...)
 * into clean inline math; supports explicit $...$ / \(...\) LaTeX too.
 */
export function MathText({ text, block = false }: { text: string; block?: boolean }) {
  if (!text) return null
  const explicitMath = /(\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\\([\s\S]+?\\\))/g
  const parts: ReactNode[] = []
  let last = 0
  let match: RegExpExecArray | null
  let idx = 0

  while ((match = explicitMath.exec(text)) !== null) {
    const token = match[0]
    // A single-$ span must look like math; otherwise "$5 and $10" is prose.
    if (token.startsWith('$') && !token.startsWith('$$') && !isProbableInlineLatex(token.slice(1, -1))) {
      continue
    }
    if (match.index > last) {
      parts.push(<Fragment key={`plain-${idx}`}>{renderPlainMath(text.slice(last, match.index), `p${idx}`)}</Fragment>)
    }
    let latex = token
    let display = false
    if (token.startsWith('$$')) {
      latex = token.slice(2, -2).trim()
      display = true
    } else if (token.startsWith('$')) {
      latex = token.slice(1, -1).trim()
    } else {
      latex = token.slice(2, -2).trim()
    }
    parts.push(
      <span
        key={`math-${idx}`}
        className={display || block ? 'math-block' : 'math-inline'}
        dangerouslySetInnerHTML={{ __html: renderKatex(latex, display) }}
      />,
    )
    last = match.index + token.length
    idx += 1
  }
  if (last < text.length) {
    parts.push(<Fragment key="plain-last">{renderPlainMath(text.slice(last), 'plast')}</Fragment>)
  }
  return <>{parts}</>
}
