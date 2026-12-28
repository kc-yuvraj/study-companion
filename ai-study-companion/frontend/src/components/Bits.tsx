import { ExternalLink, FileText } from 'lucide-react'
import type { Citation } from '../types'
import { clampPct, locationLabel } from '../lib/format'

export function ProgressBar({ value, thin = false }: { value: number; thin?: boolean }) {
  const pct = clampPct(value)
  return (
    <div className={`progress-bar ${thin ? 'is-thin' : ''}`} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${pct}%` }} />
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
            <span>{locationLabel(c.location)} · {c.source}</span>
            {!compact && <em>{c.snippet}</em>}
          </span>
          <span className="citation-open"><ExternalLink size={13} /></span>
        </button>
      ))}
    </div>
  )
}

export function SourceButton({ citation, onOpenSource }: { citation?: Citation | null; onOpenSource: (c: Citation) => void }) {
  if (!citation) return null
  return (
    <button type="button" className="source-link" onClick={() => onOpenSource(citation)}>
      <FileText size={14} /> View source <span>· {locationLabel(citation.location)}</span>
    </button>
  )
}
