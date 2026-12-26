import { useEffect, useState } from 'react'
import { ExternalLink, FileText, Image as ImageIcon, X } from 'lucide-react'
import { api, assetUrl } from '../api'
import type { Citation, SourceData } from '../types'
import { locationLabel } from '../lib/format'

interface SourceModalProps {
  citation: Citation
  onClose: () => void
}

export function SourceModal({ citation, onClose }: SourceModalProps) {
  const [source, setSource] = useState<SourceData | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    setSource(null)
    setFailed(false)
    api.getSource(citation.chunk_id)
      .then((data) => { if (alive) setSource(data) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [citation.chunk_id])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const image = source?.image_url || citation.image_url
  const openUrl = source?.open_url || citation.open_url
  const text = source?.chunk.text || citation.snippet

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Original source" onMouseDown={onClose}>
      <div className="source-modal" onMouseDown={(e) => e.stopPropagation()}>
        <header className="source-modal-head">
          <div>
            <div className="eyebrow"><FileText size={13} /> View original source</div>
            <h2>{citation.source_title}</h2>
            <p className="source-meta">{citation.source} · {locationLabel(citation.location)}</p>
          </div>
          <div className="source-modal-actions">
            <a className="btn btn-ghost btn-sm" href={assetUrl(openUrl)} target="_blank" rel="noreferrer">
              Open PDF <ExternalLink size={14} />
            </a>
            <button className="icon-button" onClick={onClose} aria-label="Close source"><X size={19} /></button>
          </div>
        </header>

        <div className="source-modal-body">
          {image && (
            <div className="source-page-image">
              <img src={assetUrl(image)} alt={`${citation.source_title}, ${locationLabel(citation.location)}`} />
            </div>
          )}
          <div className="source-text-card">
            <div className="source-text-label">
              {image ? <ImageIcon size={14} /> : <FileText size={14} />}
              Exact source excerpt
            </div>
            <blockquote>{citation.snippet}</blockquote>
            {source && source.chunk.text.length > citation.snippet.length && (
              <details>
                <summary>Show full passage text</summary>
                <p>{source.chunk.text}</p>
              </details>
            )}
            {failed && <p className="muted small">Showing the citation snippet because the full source could not be loaded.</p>}
          </div>
        </div>
      </div>
    </div>
  )
}
