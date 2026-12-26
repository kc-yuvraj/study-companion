import { useMemo, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowRight, Camera, CheckCircle2, ChevronLeft, ChevronRight,
  HelpCircle, Loader2, Send, XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { Citation, QuestionPublic, SubmitOut, VisionSteps } from '../types'
import { CitationList, ProgressRing } from './Bits'
import { MicButton } from './MicButton'
import { NumericFields, ShortAnswerField, emptyNumeric, numericAnswerString, type NumericParts } from './AnswerInputs'
import { masteryBand, pct } from '../lib/format'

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
}

const verdictLabels: Record<string, string> = {
  correct: 'Looks correct',
  partially_correct: 'Partly correct',
  incorrect: 'Needs another look',
  unclear: 'Could not read clearly',
}

export function QuizRunner({
  quizId, questions, studentId, onOpenSource, notify, actionLabel, onAction,
  actionBusy = false, secondaryLabel, onSecondary,
}: QuizRunnerProps) {
  const [current, setCurrent] = useState(0)
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [numeric, setNumeric] = useState<Record<string, NumericParts>>({})
  const [submitting, setSubmitting] = useState(false)
  const [submitted, setSubmitted] = useState<SubmitOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [stepAnalysis, setStepAnalysis] = useState<Record<string, { loading: boolean; data?: VisionSteps; error?: string }>>({})
  const startedAt = useRef(Date.now())
  const photoRef = useRef<HTMLInputElement>(null)

  const q = questions[current]
  const answerValue = q ? (q.type === 'numerical' ? numericAnswerString(numeric[q.id] || emptyNumeric()) : (answers[q.id] || '')) : ''
  const answeredCount = useMemo(() => questions.filter((item) => {
    const val = item.type === 'numerical'
      ? numericAnswerString(numeric[item.id] || emptyNumeric())
      : (answers[item.id] || '').trim()
    return val.length > 0
  }).length, [questions, answers, numeric])

  if (!q) {
    return <div className="empty-state"><h3>No questions available</h3><p>Try a different scope or add more course material.</p></div>
  }

  const setShort = (value: string) => setAnswers((prev) => ({ ...prev, [q.id]: value }))
  const appendShort = (t: string) => setAnswers((prev) => ({ ...prev, [q.id]: `${prev[q.id] || ''}${prev[q.id] ? ' ' : ''}${t}` }))
  const setNum = (parts: NumericParts) => setNumeric((prev) => ({ ...prev, [q.id]: parts }))

  const analyzePhoto = async (file: File | null) => {
    if (!file) return
    if (!['image/png', 'image/jpeg', 'image/jpg'].includes(file.type)) {
      notify('Upload a PNG or JPG photo for step checking.'); return
    }
    if (file.size > 8 * 1024 * 1024) {
      notify('That image is over 8 MB. Try a smaller photo.'); return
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
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not submit the quiz.')
    } finally {
      setSubmitting(false)
    }
  }

  if (submitted) {
    return (
      <div className="quiz-result">
        <div className="result-hero">
          <ProgressRing value={submitted.n_total ? submitted.n_correct / submitted.n_total : 0} size={110} stroke={10} label={`${pct(submitted.score)}`} sublabel="score" />
          <div>
            <p className="eyebrow">Quiz complete</p>
            <h2>{submitted.n_correct} of {submitted.n_total} correct</h2>
            <p className="lede">Every attempt updates your mastery map. Mistakes are information, not a verdict.</p>
            <div className="result-actions">
              {actionLabel && onAction && (
                <button className="btn btn-primary btn-lg" onClick={() => void onAction()} disabled={actionBusy}>
                  {actionBusy ? 'Opening…' : actionLabel} <ArrowRight size={17} />
                </button>
              )}
              {secondaryLabel && onSecondary && (
                <button className="btn btn-quiet btn-lg" onClick={onSecondary}>{secondaryLabel}</button>
              )}
            </div>
          </div>
        </div>

        {submitted.mastery_changes.length > 0 && (
          <section className="result-section">
            <div className="section-heading"><div><p className="eyebrow">Updated mastery</p><h3>What changed</h3></div></div>
            <div className="mastery-change-grid">
              {submitted.mastery_changes.map((ch) => {
                const delta = ch.after - ch.before
                return (
                  <div key={ch.concept_id} className="mastery-change-card">
                    <span>{ch.name}</span>
                    <div className="mastery-change-values">
                      <strong>{pct(ch.before)}</strong>
                      <ArrowRight size={14} />
                      <strong className={`band-${masteryBand(ch.after)}`}>{pct(ch.after)}</strong>
                      <em className={delta >= 0 ? 'is-up' : 'is-down'}>{delta >= 0 ? '+' : ''}{Math.round(delta * 100)} pts</em>
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}

        <section className="result-section">
          <div className="section-heading"><div><p className="eyebrow">Question by question</p><h3>Feedback and sources</h3></div></div>
          <div className="feedback-list">
            {submitted.feedback.map((fb, idx) => {
              const question = questions.find((item) => item.id === fb.question_id)
              let correctDisplay = fb.correct_answer
              if (question?.type === 'mcq') {
                const opt = question.options?.find((o) => o.id === fb.correct_answer)
                if (opt) correctDisplay = `${opt.id}. ${opt.text}`
              } else if (fb.correct_answer && question?.unit) {
                correctDisplay = `${fb.correct_answer} ${question.unit}`
              }
              return (
                <article key={fb.question_id} className={`feedback-card ${fb.correct ? 'is-correct' : 'is-wrong'}`}>
                  <div className="feedback-head">
                    <span className={`feedback-status ${fb.correct ? 'ok' : 'bad'}`}>
                      {fb.correct ? <CheckCircle2 size={17} /> : <XCircle size={17} />}
                      Q{idx + 1} · {pct(fb.score)} credit
                    </span>
                    {question && <span className="feedback-type">{question.type}</span>}
                  </div>
                  {question && <p className="feedback-question">{question.question}</p>}
                  <div className="answer-compare">
                    <div><span>Your answer</span><strong>{fb.your_answer || '— left blank —'}</strong></div>
                    {!fb.correct && <div><span>Correct answer</span><strong>{correctDisplay}</strong></div>}
                  </div>
                  {fb.misconception && <p className="misconception"><AlertTriangle size={15} /> {fb.misconception}</p>}
                  {fb.explanation && <p className="feedback-explanation">{fb.explanation}</p>}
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
          <span className="eyebrow">Question {current + 1} of {questions.length}</span>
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
                className={`question-dot ${i === current ? 'is-current' : ''} ${done ? 'is-done' : ''}`}
                onClick={() => setCurrent(i)}
                aria-label={`Go to question ${i + 1}`}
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
        <h2 className="quiz-question">{q.question}</h2>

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
                <span>{opt.text}</span>
              </button>
            ))}
          </div>
        )}

        {q.type === 'short' && (
          <ShortAnswerField
            value={answers[q.id] || ''}
            onChange={setShort}
            onTranscript={appendShort}
            placeholder="Explain it in your own words. A rough answer is better than a blank one."
          />
        )}

        {q.type === 'numerical' && (
          <>
            <NumericFields parts={numeric[q.id] || emptyNumeric()} onChange={setNum} expectedUnit={q.unit} />
            <div className="photo-work">
              <div className="photo-work-head">
                <div>
                  <strong><Camera size={16} /> Want me to check your working?</strong>
                  <p className="muted small">Optional: upload a PNG/JPG of your handwritten steps. Add the final value + unit above too.</p>
                </div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => photoRef.current?.click()} disabled={analysis?.loading}>
                  {analysis?.loading ? <><Loader2 size={15} className="spin" /> Reading…</> : 'Upload steps'}
                </button>
                <input
                  ref={photoRef} type="file" hidden accept=".png,.jpg,.jpeg,image/png,image/jpeg"
                  onChange={(e) => { void analyzePhoto(e.target.files?.[0] || null); e.target.value = '' }}
                />
              </div>
              {analysis?.error && (
                <div className="inline-alert">
                  <AlertTriangle size={16} />
                  <span>{analysis.error}</span>
                </div>
              )}
              {analysis?.data && (
                <div className={`steps-review verdict-${analysis.data.verdict}`}>
                  <div className="steps-review-head">
                    <strong>{verdictLabels[analysis.data.verdict] || analysis.data.verdict}</strong>
                    {analysis.data.final_value && <span>Read: {analysis.data.final_value} {analysis.data.unit}</span>}
                  </div>
                  {analysis.data.overall_feedback && <p>{analysis.data.overall_feedback}</p>}
                  {analysis.data.steps.length > 0 && (
                    <ol className="steps-list">
                      {analysis.data.steps.map((s) => (
                        <li key={s.index} className={`step-${s.status}`}>
                          {s.status === 'correct' ? <CheckCircle2 size={16} /> : s.status === 'incorrect' ? <XCircle size={16} /> : <HelpCircle size={16} />}
                          <div><span>{s.text}</span>{s.feedback && <em>{s.feedback}</em>}</div>
                        </li>
                      ))}
                    </ol>
                  )}
                  {analysis.data.transcription && (
                    <details><summary>What I read from your photo</summary><p>{analysis.data.transcription}</p></details>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </article>

      {error && <div className="inline-alert"><AlertTriangle size={16} /> <span>{error}</span></div>}

      <div className="quiz-nav">
        <button className="btn btn-quiet" onClick={() => setCurrent((i) => Math.max(0, i - 1))} disabled={current === 0}>
          <ChevronLeft size={17} /> Previous
        </button>
        <span className="muted small">{answeredCount} of {questions.length} answered</span>
        {isLast ? (
          <button className="btn btn-primary btn-lg" onClick={() => void submit()} disabled={submitting}>
            {submitting ? 'Checking…' : 'Submit quiz'} <Send size={16} />
          </button>
        ) : (
          <button className="btn btn-primary" onClick={() => setCurrent((i) => Math.min(questions.length - 1, i + 1))}>
            Next <ChevronRight size={17} />
          </button>
        )}
      </div>
    </div>
  )
}
