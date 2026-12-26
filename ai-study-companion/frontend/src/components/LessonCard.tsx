import { useEffect, useState } from 'react'
import { AlertTriangle, ArrowRight, BookOpen, CheckCircle2, Lightbulb, RotateCcw } from 'lucide-react'
import { api } from '../api'
import type { Citation, LessonPayload } from '../types'
import { SourceButton } from './Bits'
import { pct } from '../lib/format'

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
  completeLabel = 'I’ve got this — continue', busy = false,
}: LessonCardProps) {
  const [data, setData] = useState<LessonPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    api.getLesson(conceptId, studentId)
      .then((res) => { if (alive) { setData(res); setLoading(false) } })
      .catch((err) => { if (alive) { setError(err instanceof Error ? err.message : 'Could not load lesson.'); setLoading(false) } })
    return () => { alive = false }
  }, [conceptId, studentId, reloadKey])

  if (loading) {
    return <div className="lesson-card lesson-loading"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-line short" /></div>
  }
  if (error || !data) {
    return (
      <div className="lesson-card lesson-error">
        <AlertTriangle size={20} />
        <div><strong>Lesson could not load.</strong><p>{error || 'Try again.'}</p></div>
        <button className="btn btn-ghost btn-sm" onClick={() => setReloadKey((k) => k + 1)}><RotateCcw size={14} /> Retry</button>
      </div>
    )
  }

  const { lesson } = data
  const firstCite = data.citations[0]
  const isReview = mode === 'review'

  return (
    <article className="lesson-card">
      <header className="lesson-head">
        <div>
          <div className="lesson-kicker">
            <span className="subject-dot" style={{ background: data.subject.color }} />
            {data.subject.name}
            <span className="kicker-sep">·</span>
            {isReview ? 'Review break' : 'Micro-lesson'}
          </div>
          <h2>{titleOverride || lesson.title || data.name}</h2>
        </div>
        <div className="lesson-mastery">
          <span>Current mastery</span>
          <strong>{pct(data.mastery)}</strong>
        </div>
      </header>

      {lesson.summary && <p className="lesson-summary">{lesson.summary}</p>}

      {isReview ? (
        <div className="review-points">
          <h3><Lightbulb size={17} /> Keep these ideas within reach</h3>
          <ul>
            {(lesson.key_points || []).map((kp, i) => <li key={i}>{kp.label}</li>)}
          </ul>
          {lesson.takeaway && <p className="takeaway-pill"><strong>One line:</strong> {lesson.takeaway}</p>}
        </div>
      ) : (
        <>
          {lesson.sections?.map((section, i) => (
            <section key={i} className="lesson-section">
              <h3>{section.heading}</h3>
              <p>{section.body}</p>
            </section>
          ))}

          {lesson.example && (
            <section className="worked-example">
              <div className="eyebrow"><BookOpen size={14} /> Worked example</div>
              <p className="example-prompt">{lesson.example.prompt}</p>
              <ol>
                {lesson.example.steps?.map((step, i) => <li key={i}>{step}</li>)}
              </ol>
              <div className="example-answer"><CheckCircle2 size={16} /> {lesson.example.answer}</div>
            </section>
          )}

          {lesson.takeaway && (
            <div className="takeaway-pill">
              <strong>Takeaway</strong> {lesson.takeaway}
            </div>
          )}

          {lesson.common_mistake && (
            <div className="mistake-pill">
              <AlertTriangle size={16} />
              <span><strong>Common mistake:</strong> {lesson.common_mistake}</span>
            </div>
          )}
        </>
      )}

      <div className="lesson-source-row">
        <SourceButton citation={firstCite} onOpenSource={onOpenSource} />
        <span className="muted small">Read the original after the simpler version. It helps.</span>
      </div>

      {(onComplete || onSkip) && (
        <footer className="lesson-actions">
          {onComplete && (
            <button className="btn btn-primary btn-lg" onClick={() => void onComplete()} disabled={busy}>
              {busy ? 'Saving…' : completeLabel} <ArrowRight size={17} />
            </button>
          )}
          {onSkip && (
            <button className="btn btn-quiet" onClick={() => void onSkip()} disabled={busy}>
              Skip for now
            </button>
          )}
        </footer>
      )}
    </article>
  )
}
