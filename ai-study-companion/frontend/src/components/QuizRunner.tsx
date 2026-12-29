import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowRight, Camera, CheckCircle2, ChevronLeft, ChevronRight,
  CircleAlert, HelpCircle, Loader2, RotateCcw, Send, XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { Citation, FeedbackItem, QuestionPublic, SubmitOut, VisionSteps } from '../types'
import { CitationList } from './Bits'
import { NumericFields, ShortAnswerField, emptyNumeric, numericAnswerString, type NumericParts } from './AnswerInputs'
import { MathText } from './MathText'

interface QuizRunnerProps {
  quizId: string
  questions: QuestionPublic[]
  studentId: string
  onOpenSource: (citation: Citation) => void
  notify: (message: string) => void
  actionLabel?: string
  onAction?: () => void | Promise<void>
  actionBusy?: boolean
  secondaryLabel?: string
  onSecondary?: () => void
  onSubmitted?: () => void | Promise<void>
  onProgressChange?: (progress: { answered: number; total: number; submitted: boolean }) => void
}

const verdictLabels: Record<string, string> = {
  correct: 'Looks correct',
  partially_correct: 'Partially correct',
  incorrect: 'Needs another look',
  unclear: 'Could not read clearly',
}

function verdictFor(fb: FeedbackItem): { label: string; tone: 'ok' | 'partial' | 'bad' } {
  if (fb.score >= 0.999) return { label: 'Correct', tone: 'ok' }
  if (fb.score > 0) return { label: 'Partially correct', tone: 'partial' }
  return { label: 'Incorrect', tone: 'bad' }
}

function correctAnswerText(fb: FeedbackItem, question: QuestionPublic | undefined): string {
  if (!question) return fb.correct_answer
  if (question.type === 'mcq') {
    const opt = question.options?.find((o) => o.id === fb.correct_answer)
    return opt ? `${opt.id}. ${opt.text}` : fb.correct_answer
  }
  if (question.type === 'numerical' && question.unit) {
    const answer = fb.correct_answer
    return answer.toLowerCase().includes(question.unit.toLowerCase()) ? answer : `${answer} ${question.unit}`
  }
  return fb.correct_answer
}

export function QuizRunner({
  quizId, questions, studentId, onOpenSource, notify, actionLabel, onAction,
  actionBusy = false, secondaryLabel, onSecondary, onSubmitted, onProgressChange,
}: QuizRunnerProps) {
  const [current, setCurrent] = useState(0)
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [numeric, setNumeric] = useState<Record<string, NumericParts>>({})
  const [submitting, setSubmitting] = useState(false)
  const [submitted, setSubmitted] = useState<SubmitOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirmSubmit, setConfirmSubmit] = useState(false)
  const [stepAnalysis, setStepAnalysis] = useState<Record<string, { loading: boolean; data?: VisionSteps; error?: string }>>({})
  const [photoDrag, setPhotoDrag] = useState(false)
  const startedAt = useRef(Date.now())
  const photoRef = useRef<HTMLInputElement>(null)

  const q = questions[current]
  const answeredCount = useMemo(() => questions.filter((item) => {
    const val = item.type === 'numerical'
      ? numericAnswerString(numeric[item.id] || emptyNumeric())
      : (answers[item.id] || '').trim()
    return val.length > 0
  }).length, [questions, answers, numeric])
  const unanswered = questions.length - answeredCount

  useEffect(() => {
    onProgressChange?.({ answered: answeredCount, total: questions.length, submitted: submitted !== null })
  }, [answeredCount, questions.length, submitted, onProgressChange])

  if (!q) {
    return <div className="empty-state"><h3>No questions available</h3><p>Try a different subject or upload more course material.</p></div>
  }

  const goTo = (index: number) => {
    setConfirmSubmit(false)
    setCurrent(Math.max(0, Math.min(questions.length - 1, index)))
  }
  const setShort = (value: string) => setAnswers((prev) => ({ ...prev, [q.id]: value }))
  const appendShort = (text: string) => setAnswers((prev) => {
    const cur = prev[q.id] || ''
    return { ...prev, [q.id]: `${cur}${cur && !/\s$/.test(cur) ? ' ' : ''}${text}` }
  })
  const setNum = (parts: NumericParts) => setNumeric((prev) => ({ ...prev, [q.id]: parts }))

  const analyzePhoto = async (file: File | null) => {
    if (!file) return
    const type = (file.type || '').toLowerCase()
    const ext = file.name.toLowerCase().split('.').pop() || ''
    const isImage = ['image/png', 'image/jpeg', 'image/jpg'].includes(type)
      || (!type && ['png', 'jpg', 'jpeg'].includes(ext))
    if (!isImage) {
      notify('Drop a PNG or JPG image of your handwritten steps.')
      return
    }
    if (file.size > 8 * 1024 * 1024) {
      notify('That image is over 8 MB. Try a smaller photo.')
      return
    }
    setStepAnalysis((prev) => ({ ...prev, [q.id]: { loading: true } }))
    try {
      const data = await api.reviewNumericalSteps(quizId, q.id, file, studentId)
      setStepAnalysis((prev) => ({ ...prev, [q.id]: { loading: false, data } }))
    } catch (err) {
      setStepAnalysis((prev) => ({
        ...prev,
        [q.id]: { loading: false, error: err instanceof Error ? err.message : 'Could not read that image.' },
      }))
    }
  }

  const submit = async () => {
    if (submitting) return
    setSubmitting(true)
    setError(null)
    try {
      const elapsed = Math.max(1, (Date.now() - startedAt.current) / 1000)
      const payload = questions.map((item) => ({
        question_id: item.id,
        answer: item.type === 'numerical'
          ? numericAnswerString(numeric[item.id] || emptyNumeric())
          : (answers[item.id] || '').trim(),
        time_taken_s: Math.max(1, elapsed / Math.max(1, questions.length)),
      }))
      const res = await api.submitQuiz(quizId, payload)
      setSubmitted(res)
      setConfirmSubmit(false)
      await onSubmitted?.()
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not submit the quiz.')
    } finally {
      setSubmitting(false)
    }
  }

  const requestSubmit = () => {
    if (submitting) return
    if (unanswered > 0 && !confirmSubmit) {
      setConfirmSubmit(true)
      return
    }
    void submit()
  }

  if (submitted) {
    return (
      <div className="quiz-result">
        <div className="result-hero">
          <div>
            <p className="kicker">Quiz complete</p>
            <div className="result-score">{submitted.n_correct} of {submitted.n_total} correct</div>
            <p className="muted small">Score: {Math.round(submitted.score * 100)}%</p>
            <div className="result-actions">
              {actionLabel && onAction && (
                <button className="btn btn-primary btn-lg" onClick={() => void onAction()} disabled={actionBusy}>
                  {actionBusy ? 'Opening…' : actionLabel} <ArrowRight size={17} />
                </button>
              )}
              {secondaryLabel && onSecondary && (
                <button className="btn btn-ghost btn-lg" onClick={onSecondary}>{secondaryLabel}</button>
              )}
            </div>
          </div>
        </div>

        <section className="result-section">
          <div className="section-heading">
            <div>
              <h2>Review your answers</h2>
            </div>
          </div>
          <div className="feedback-list">
            {submitted.feedback.map((fb, idx) => {
              const question = questions.find((item) => item.id === fb.question_id)
              const status = verdictFor(fb)
              const correctDisplay = correctAnswerText(fb, question)
              const StatusIcon = status.tone === 'ok' ? CheckCircle2 : status.tone === 'partial' ? CircleAlert : XCircle
              return (
                <article key={fb.question_id} className={`feedback-card ${status.tone === 'ok' ? 'is-correct' : 'is-wrong'}`}>
                  <div className="feedback-head">
                    <span className={`feedback-status ${status.tone}`}>
                      <StatusIcon size={17} />
                      Q{idx + 1} · {status.label}
                    </span>
                    {question && (
                      <span className="feedback-type">
                        {question.type === 'mcq' ? 'Multiple choice' : question.type === 'short' ? 'Short answer' : 'Numerical'}
                      </span>
                    )}
                  </div>
                  {question && <p className="feedback-question"><MathText text={question.question} /></p>}
                  <div className="answer-compare">
                    <div>
                      <span>Your answer</span>
                      <strong>
                        {fb.your_answer
                          ? <MathText text={fb.your_answer} />
                          : <em className="muted">Left blank</em>}
                      </strong>
                    </div>
                    {status.tone !== 'ok' && (
                      <div>
                        <span>Correct answer</span>
                        <strong><MathText text={correctDisplay} /></strong>
                      </div>
                    )}
                  </div>
                  {fb.misconception && (
                    <p className="misconception"><AlertTriangle size={15} /> <MathText text={fb.misconception} /></p>
                  )}
                  {fb.explanation && <p className="feedback-explanation"><MathText text={fb.explanation} /></p>}
                  <CitationList citations={fb.citations} onOpenSource={onOpenSource} compact />
                </article>
              )
            })}
          </div>
        </section>
      </div>
    )
  }

  const analysis = stepAnalysis[q.id]
  const isLast = current === questions.length - 1

  return (
    <div className="quiz-runner">
      <div className="quiz-progress-head">
        <div>
          <span className="kicker">Question {current + 1} of {questions.length}</span>
          <div className="quiz-progress-track"><span style={{ width: `${((current + 1) / questions.length) * 100}%` }} /></div>
        </div>
        <div className="question-dots">
          {questions.map((item, i) => {
            const done = item.type === 'numerical'
              ? numericAnswerString(numeric[item.id] || emptyNumeric()).length > 0
              : (answers[item.id] || '').trim().length > 0
            return (
              <button
                key={item.id}
                type="button"
                className={`question-dot ${i === current ? 'is-current' : ''} ${done ? 'is-done' : ''}`}
                onClick={() => goTo(i)}
                aria-label={`Go to question ${i + 1}${done ? ', answered' : ', blank'}`}
              >{i + 1}</button>
            )
          })}
        </div>
      </div>

      <article className="quiz-card">
        <div className="quiz-card-meta">
          <span className="question-type-pill">{q.type === 'mcq' ? 'Multiple choice' : q.type === 'short' ? 'Short answer' : 'Numerical'}</span>
          <span className="muted small">Difficulty {q.difficulty}/3</span>
        </div>
        <h2 className="quiz-question"><MathText text={q.question} /></h2>

        {q.type === 'mcq' && (
          <div className="option-list">
            {q.options?.map((opt) => (
              <button
                key={opt.id}
                type="button"
                className={`option-button ${answers[q.id] === opt.id ? 'is-selected' : ''}`}
                onClick={() => setShort(opt.id)}
              >
                <span className="option-letter">{opt.id}</span>
                <span><MathText text={opt.text} /></span>
              </button>
            ))}
          </div>
        )}

        {q.type === 'short' && (
          <ShortAnswerField
            value={answers[q.id] || ''}
            onChange={setShort}
            onTranscript={appendShort}
            onSubmit={requestSubmit}
            placeholder="Write your answer in your own words."
          />
        )}

        {q.type === 'numerical' && (
          <>
            <NumericFields parts={numeric[q.id] || emptyNumeric()} onChange={setNum} expectedUnit={q.unit} />
            <div
              className={`photo-work ${photoDrag ? 'is-dragover' : ''}`}
              onDragOver={(e) => {
                if (analysis?.loading) return
                e.preventDefault()
                e.dataTransfer.dropEffect = 'copy'
                if (!photoDrag) setPhotoDrag(true)
              }}
              onDragLeave={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPhotoDrag(false)
              }}
              onDrop={(e) => {
                e.preventDefault()
                setPhotoDrag(false)
                if (analysis?.loading) return
                const files = Array.from(e.dataTransfer.files || [])
                if (!files.length) {
                  notify('Drop a PNG or JPG image of your handwritten steps.')
                  return
                }
                void analyzePhoto(files[0])
              }}
            >
              <div className="photo-work-head">
                <div>
                  <strong><Camera size={16} /> Check your handwritten working</strong>
                  <p className="muted small">Optional: upload or drop a PNG/JPG of your steps. Enter the final value and unit above too.</p>
                </div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => photoRef.current?.click()} disabled={analysis?.loading}>
                  {analysis?.loading ? <><Loader2 size={15} className="spin" /> Reading…</> : 'Upload steps'}
                </button>
                <input
                  ref={photoRef} type="file" hidden accept=".png,.jpg,.jpeg,image/png,image/jpeg"
                  onChange={(e) => { void analyzePhoto(e.target.files?.[0] || null); e.target.value = '' }}
                />
              </div>
              {photoDrag && <span className="photo-drop-hint">Drop your working image here to check it</span>}
              {analysis?.error && (
                <div className="inline-alert steps-error" role="alert">
                  <AlertTriangle size={16} />
                  <span>{analysis.error}</span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm steps-retry"
                    onClick={() => photoRef.current?.click()}
                  >
                    <RotateCcw size={13} /> Try again
                  </button>
                </div>
              )}
              {analysis?.data && (
                <div className={`steps-review verdict-${analysis.data.verdict}`}>
                  <div className="steps-review-head">
                    <strong>{verdictLabels[analysis.data.verdict] || analysis.data.verdict}</strong>
                    {analysis.data.final_value && (
                      <span>Read: <MathText text={`${analysis.data.final_value} ${analysis.data.unit}`} /></span>
                    )}
                  </div>
                  {analysis.data.overall_feedback && <p><MathText text={analysis.data.overall_feedback} /></p>}
                  {analysis.data.transcription && (
                    <details className="steps-transcription" open>
                      <summary>Transcribed working from your photo</summary>
                      <p><MathText text={analysis.data.transcription} /></p>
                    </details>
                  )}
                  {analysis.data.steps.length > 0 && (
                    <ol className="steps-list">
                      {analysis.data.steps.map((s) => (
                        <li key={s.index} className={`step-${s.status}`}>
                          {s.status === 'correct' ? <CheckCircle2 size={16} /> : s.status === 'incorrect' ? <XCircle size={16} /> : <HelpCircle size={16} />}
                          <div>
                            <span><MathText text={s.text} /></span>
                            {s.feedback && <em><MathText text={s.feedback} /></em>}
                          </div>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </article>

      {error && <div className="inline-alert"><AlertTriangle size={16} /> <span>{error}</span></div>}

      {confirmSubmit && unanswered > 0 && (
        <div className="submit-warning" role="alert">
          <span>
            {unanswered} question{unanswered === 1 ? ' is' : 's are'} still blank. Blank answers are scored as incorrect.
          </span>
          <div className="submit-warning-actions">
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setConfirmSubmit(false)}>
              Keep working
            </button>
          </div>
        </div>
      )}

      <div className="quiz-nav">
        <button className="btn btn-quiet" type="button" onClick={() => goTo(current - 1)} disabled={current === 0}>
          <ChevronLeft size={17} /> Previous
        </button>
        <span className="muted small">{answeredCount} of {questions.length} answered</span>
        {isLast ? (
          <button className="btn btn-primary btn-lg" type="button" onClick={requestSubmit} disabled={submitting}>
            {submitting ? 'Checking…' : confirmSubmit && unanswered > 0 ? 'Submit anyway' : 'Submit quiz'} <Send size={16} />
          </button>
        ) : (
          <button className="btn btn-primary" type="button" onClick={() => goTo(current + 1)}>
            Next <ChevronRight size={17} />
          </button>
        )}
      </div>
    </div>
  )
}
