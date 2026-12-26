import { ExternalLink, FileText } from 'lucide-react'
import type { Citation } from '../types'
import { citationLabel, clampPct } from '../lib/format'

export function MasteryBar({ value, color, thin = false }: { value: number; color?: string; thin?: boolean }) {
  const pct = clampPct(value)
  const band = value < 0.4 ? 'low' : value < 0.7 ? 'mid' : 'high'
  return (
    <div className={`mastery-bar ${thin ? 'is-thin' : ''} band-${band}`} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${pct}%`, background: color || undefined }} />
    </div>
  )
}

export function ProgressRing({
  value, size = 86, stroke = 8, color = '#1f6f54', label, sublabel,
}: { value: number; size?: number; stroke?: number; color?: string; label?: string; sublabel?: string }) {
  const radius = (size - stroke) / 2
  const circumference = 2 * Math.PI * radius
  const pct = clampPct(value)
  const offset = circumference - (pct / 100) * circumference
  return (
    <div className="ring-wrap" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${label || 'Progress'}: ${pct}%`}>
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="currentColor" strokeOpacity="0.12" strokeWidth={stroke} />
        <circle
          cx={size / 2} cy={size / 2} r={radius} fill="none" stroke={color} strokeWidth={stroke}
          strokeLinecap="round" strokeDasharray={circumference} strokeDashoffset={offset}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div className="ring-label">
        <strong>{label ?? `${pct}%`}</strong>
        {sublabel && <span>{sublabel}</span>}
      </div>
    </div>
  )
}

export function CitationList({
  citations, onOpenSource, compact = false,
}: { citations: Citation[]; onOpenSource: (c: Citation) => void; compact?: boolean }) {
  if (!citations || citations.length === 0) return null
  return (
    <div className={`citation-list ${compact ? 'is-compact' : ''}`}>
      {citations.map((c) => (
        <button key={`${c.n}-${c.chunk_id}`} className="citation-card" onClick={() => onOpenSource(c)} type="button">
          <span className="citation-num">{c.n}</span>
          <span className="citation-copy">
            <strong>{c.source_title}</strong>
            <span>{locationLabelSafe(c)} · {c.source}</span>
            {!compact && <em>{c.snippet}</em>}
          </span>
          <span className="citation-open"><ExternalLink size={14} /></span>
        </button>
      ))}
    </div>
  )
}

function locationLabelSafe(c: Citation): string {
  const loc = c.location || {}
  if ('page' in loc) return `Page ${loc.page}`
  if ('slide' in loc) return `Slide ${loc.slide}`
  if ('start' in loc) return `At ${loc.start}s`
  return 'Source'
}

export function SourceButton({ citation, onOpenSource }: { citation?: Citation | null; onOpenSource: (c: Citation) => void }) {
  if (!citation) return null
  return (
    <button type="button" className="source-link" onClick={() => onOpenSource(citation)}>
      <FileText size={15} /> View original source <span>· {citationLabel(citation)}</span>
    </button>
  )
}
