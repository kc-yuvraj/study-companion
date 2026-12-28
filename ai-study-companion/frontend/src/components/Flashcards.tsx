import { useCallback, useEffect, useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight, Layers, RotateCcw } from 'lucide-react'
import { api } from '../api'
import type { Citation, Flashcard, SubjectSummary } from '../types'
import { SourceButton } from './Bits'
import { MathText } from './MathText'

interface FlashcardsProps {
  studentId: string
  subjects: SubjectSummary[]
  onOpenSource: (citation: Citation) => void
  onOpenSubjects: () => void
}

export function Flashcards({ studentId, subjects, onOpenSource, onOpenSubjects }: FlashcardsProps) {
  const active = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const [subjectId, setSubjectId] = useState(() => active[0]?.subject_id || '')
  const [cards, setCards] = useState<Flashcard[]>([])
  const [index, setIndex] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!active.some((s) => s.subject_id === subjectId)) {
      setSubjectId(active[0]?.subject_id || '')
    }
  }, [active, subjectId])

  const load = useCallback(async (sid: string) => {
    if (!sid) { setCards([]); return }
    setLoading(true)
    setError(null)
    try {
      const res = await api.getFlashcards(sid, 8, studentId)
      setCards(res)
      setIndex(0)
      setRevealed(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load flashcards.')
      setCards([])
    } finally {
      setLoading(false)
    }
  }, [studentId])

  useEffect(() => {
    void load(subjectId)
  }, [subjectId, load])

  if (active.length === 0) {
    return (
      <div className="empty-state">
        <div className="empty-icon"><Layers size={22} /></div>
        <h3>No active subjects</h3>
        <p>Add a subject or reactivate a completed one to study flashcards.</p>
        <button type="button" className="btn btn-primary" onClick={onOpenSubjects}>Subjects &amp; Resources</button>
      </div>
    )
  }

  const card = cards[index]

  return (
    <div className="flash-panel">
      <div className="flash-toolbar">
        <div className="chip-row" role="group" aria-label="Flashcard subject">
          {active.map((s) => (
            <button
              key={s.subject_id}
              type="button"
              className={`scope-chip ${subjectId === s.subject_id ? 'is-active' : ''}`}
              onClick={() => setSubjectId(s.subject_id)}
            >
              <span className="subject-dot" style={{ background: s.color }} /> {s.name}
            </button>
          ))}
        </div>
        <button type="button" className="text-button" onClick={() => void load(subjectId)} disabled={loading}>
          <RotateCcw size={14} /> Reload cards
        </button>
      </div>

      {error && <div className="inline-alert"><span>{error}</span></div>}

      {loading && (
        <div className="flash-card">
          <div className="skeleton-line lg" />
          <div className="skeleton-line" />
          <div className="skeleton-line short" />
        </div>
      )}

      {!loading && !error && cards.length === 0 && (
        <div className="flash-empty">No flashcards are available for this subject yet. Upload notes for it, then reload.</div>
      )}

      {!loading && !error && card && (
        <>
          <article className="flash-card">
            <div className="flash-card-top">
              <span>Card {index + 1} of {cards.length}</span>
              <span>{active.find((s) => s.subject_id === subjectId)?.name}</span>
            </div>
            <p className="flash-prompt"><MathText text={card.front} /></p>
            {revealed ? (
              <>
                <div className="flash-divider" />
                <div className="flash-back">
                  <MathText text={card.back} />
                  <SourceButton citation={card.citation} onOpenSource={onOpenSource} />
                </div>
              </>
            ) : (
              <div>
                <button type="button" className="btn btn-primary" onClick={() => setRevealed(true)}>
                  Show answer
                </button>
              </div>
            )}
          </article>

          <div className="flash-actions">
            <div className="flash-nav">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => { setIndex((i) => Math.max(0, i - 1)); setRevealed(false) }}
                disabled={index === 0}
              >
                <ChevronLeft size={15} /> Previous
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => { setIndex((i) => Math.min(cards.length - 1, i + 1)); setRevealed(false) }}
                disabled={index >= cards.length - 1}
              >
                Next <ChevronRight size={15} />
              </button>
            </div>
            {revealed && index < cards.length - 1 && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => { setIndex((i) => Math.min(cards.length - 1, i + 1)); setRevealed(false) }}
              >
                Next card <ChevronRight size={15} />
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}
