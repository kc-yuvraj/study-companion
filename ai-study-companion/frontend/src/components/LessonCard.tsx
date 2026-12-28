import { useEffect, useState } from 'react'
import { AlertTriangle, ArrowRight, CheckCircle2, RotateCcw, SkipForward } from 'lucide-react'
import { api } from '../api'
import type { Citation, LessonPayload } from '../types'
import { SourceButton } from './Bits'
import { MathText } from './MathText'

interface LessonCardProps {
  studentId: string
  conceptId: string
  mode?: 'lesson' | 'review'
  titleOverride?: string
  onOpenSource: (citation: Citation) => void
  onComplete?: () => void | Promise<void>
  onSkip?: () => void | Promise<void>
  completeLabel?: string
  busy?: boolean
}

export function LessonCard({
  studentId, conceptId, mode = 'lesson', titleOverride, onOpenSource, onComplete, onSkip,
  completeLabel = 'Continue', busy = false,
}: LessonCardProps) {
  const [data, setData] = useState<LessonPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    api.getLesson(conceptId, studentId, true)
      .then((res) => { if (alive) { setData(res); setLoading(false) } })
      .catch((err) => { if (alive) { setError(err instanceof Error ? err.message : 'Could not load lesson.'); setLoading(false) } })
    return () => { alive = false }
  }, [conceptId, studentId, reloadKey])

  if (loading) {
    return <div className="lesson-card"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-line short" /></div>
  }
  if (error || !data) {
    return (
      <div className="lesson-card lesson-error">
        <AlertTriangle size={18} />
        <span>{error || 'Could not load lesson.'}</span>
        <button className="btn btn-ghost btn-sm" onClick={() => setReloadKey((k) => k + 1)}><RotateCcw size={14} /> Retry</button>
      </div>
    )
  }

  const { lesson } = data
  const firstCite = data.citations[0]
  const isReview = mode === 'review'
  const examples = lesson.examples?.length
    ? lesson.examples
    : (lesson.example ? [lesson.example] : [])

  return (
    <article className="lesson-card">
      <header className="lesson-head">
        <div>
          <div className="lesson-kicker">{data.subject.name} · {isReview ? 'Review' : 'Lesson'}</div>
          <h2><MathText text={titleOverride || lesson.title || data.name} /></h2>
        </div>
      </header>

      {lesson.summary && <p className="lesson-summary"><MathText text={lesson.summary} /></p>}

      {isReview ? (
        <div className="review-points">
          <h3>Key points</h3>
          <ul>
            {(lesson.key_points || []).map((kp, i) => <li key={i}><MathText text={kp.label} /></li>)}
          </ul>
          {lesson.takeaway && <p className="takeaway-pill"><MathText text={lesson.takeaway} /></p>}
        </div>
      ) : (
        <>
          {lesson.sections?.map((section, i) => (
            <section key={i} className="lesson-section">
              <h3>{section.heading}</h3>
              <p><MathText text={section.body} /></p>
            </section>
          ))}

          {examples.map((example, idx) => (
            <section key={idx} className="worked-example">
              <div className="section-label">
                {examples.length > 1 ? `Worked example ${idx + 1}` : 'Worked example'}
              </div>
              <p className="example-prompt"><MathText text={example.prompt} /></p>
              {example.steps?.length > 0 && (
                <ol>
                  {example.steps.map((step, i) => <li key={i}><MathText text={step} /></li>)}
                </ol>
              )}
              {example.answer && (
                <div className="example-answer"><CheckCircle2 size={15} /> <MathText text={example.answer} /></div>
              )}
            </section>
          ))}

          {lesson.takeaway && (
            <div className="takeaway-pill"><strong>Summary:</strong> <MathText text={lesson.takeaway} /></div>
          )}

          {lesson.common_mistake && (
            <div className="mistake-pill">
              <AlertTriangle size={15} />
              <span><strong>Common mistake:</strong> <MathText text={lesson.common_mistake} /></span>
            </div>
          )}
        </>
      )}

      <div className="lesson-source-row">
        <SourceButton citation={firstCite} onOpenSource={onOpenSource} />
      </div>

      {(onComplete || onSkip) && (
        <footer className="lesson-actions">
          {onComplete && (
            <button className="btn btn-primary" onClick={() => void onComplete()} disabled={busy}>
              {busy ? 'Saving…' : completeLabel} <ArrowRight size={16} />
            </button>
          )}
          {onSkip && (
            <button className="btn btn-quiet" onClick={() => void onSkip()} disabled={busy}>
              <SkipForward size={15} /> Skip for now
            </button>
          )}
        </footer>
      )}
    </article>
  )
}
