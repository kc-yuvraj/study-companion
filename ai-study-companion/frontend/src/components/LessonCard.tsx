import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowRight, CheckCircle2, RotateCcw, SkipForward, Square, Volume2 } from 'lucide-react'
import { api } from '../api'
import type { Citation, LessonPayload } from '../types'
import { loadPreferences } from '../lib/preferences'
import { useSpeech } from '../utils/speech'
import { SourceButton } from './Bits'
import { MathText } from './MathText'

function buildLessonSpeech(data: LessonPayload, mode: 'lesson' | 'review', titleOverride?: string): string {
  const { lesson } = data
  const parts: string[] = []
  const title = titleOverride || lesson.title || data.name
  if (title) parts.push(title)
  if (lesson.summary) parts.push(lesson.summary)
  if (mode === 'review') {
    const points = (lesson.key_points || []).map((point) => point.label).filter(Boolean)
    if (points.length) parts.push(`Key points: ${points.join('. ')}`)
    if (lesson.takeaway) parts.push(lesson.takeaway)
    return parts.join('\n')
  }
  for (const section of lesson.sections || []) {
    if (section.heading) parts.push(section.heading)
    if (section.body) parts.push(section.body)
  }
  const examples = lesson.examples?.length ? lesson.examples : (lesson.example ? [lesson.example] : [])
  examples.forEach((example, index) => {
    parts.push(examples.length > 1 ? `Worked example ${index + 1}` : 'Worked example')
    if (example.prompt) parts.push(example.prompt)
    if (example.steps?.length) parts.push(example.steps.map((step, i) => `${i + 1}. ${step}`).join(' '))
    if (example.answer) parts.push(`Answer: ${example.answer}`)
  })
  if (lesson.takeaway) parts.push(`Summary: ${lesson.takeaway}`)
  if (lesson.common_mistake) parts.push(`Common mistake: ${lesson.common_mistake}`)
  return parts.filter(Boolean).join('\n')
}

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
  const { active: speakingKey, speak, stop: stopSpeech } = useSpeech()
  const lessonKey = `lesson-${conceptId}`
  const autoSpokenRef = useRef<string | null>(null)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    api.getLesson(conceptId, studentId, true)
      .then((res) => { if (alive) { setData(res); setLoading(false) } })
      .catch((err) => { if (alive) { setError(err instanceof Error ? err.message : 'Could not load lesson.'); setLoading(false) } })
    return () => { alive = false }
  }, [conceptId, studentId, reloadKey])

  // Voice mode: read the lesson aloud automatically once it has loaded.
  useEffect(() => {
    if (!data || !loadPreferences().autoSpeak) return
    const key = `${conceptId}:${data.concept_id}:${mode}`
    if (autoSpokenRef.current === key) return
    autoSpokenRef.current = key
    speak(lessonKey, buildLessonSpeech(data, mode, titleOverride))
  }, [data, conceptId, mode, titleOverride, lessonKey, speak])

  // Navigating to another step/card stops this lesson's audio.
  useEffect(() => () => { stopSpeech() }, [conceptId, stopSpeech])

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
        <button
          type="button"
          className={`btn btn-quiet btn-sm lesson-speak-btn ${speakingKey === lessonKey ? 'is-speaking' : ''}`}
          onClick={() => {
            if (speakingKey === lessonKey) stopSpeech()
            else speak(lessonKey, buildLessonSpeech(data, mode, titleOverride))
          }}
          aria-label={speakingKey === lessonKey ? 'Stop reading this lesson' : 'Read this lesson aloud'}
        >
          {speakingKey === lessonKey
            ? <><Square size={12} fill="currentColor" /> Stop</>
            : <><Volume2 size={15} /> Speak</>}
        </button>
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
