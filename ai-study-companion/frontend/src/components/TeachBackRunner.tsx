import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight, CheckCircle2, ChevronDown, CircleAlert, FileText, Lightbulb, RefreshCw,
} from 'lucide-react'
import { api } from '../api'
import type {
  Citation, LessonPayload, SubjectSummary, TeachBackFollowUpOut, TeachBackOut,
} from '../types'
import { MicButton } from './MicButton'
import { MathText } from './MathText'

export interface ConceptOption {
  id: string
  name: string
  subject_id: string
  subject_name: string
  color: string
  mastery?: number | null
}

interface TeachBackRunnerProps {
  studentId: string
  subjects: SubjectSummary[]
  initialConceptId?: string | null
  lockedConceptId?: string | null
  conceptOptions?: ConceptOption[]
  onOpenSource: (citation: Citation) => void
  onRefresh?: () => void | Promise<void>
  onComplete?: () => void | Promise<void>
  completeLabel?: string
  notify: (message: string) => void
}

export function TeachBackRunner({
  studentId, subjects, initialConceptId, lockedConceptId, conceptOptions,
  onOpenSource, onRefresh, onComplete, completeLabel = 'Continue', notify,
}: TeachBackRunnerProps) {
  const [options, setOptions] = useState<ConceptOption[]>(conceptOptions || [])
  const [selectedId, setSelectedId] = useState<string | null>(lockedConceptId || initialConceptId || null)
  const [lesson, setLesson] = useState<LessonPayload | null>(null)
  const [loadingLesson, setLoadingLesson] = useState(false)
  const [lessonError, setLessonError] = useState<string | null>(null)
  const [explanation, setExplanation] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<TeachBackOut | null>(null)
  const [followUpAnswer, setFollowUpAnswer] = useState('')
  const [followUpBusy, setFollowUpBusy] = useState(false)
  const [followUpResult, setFollowUpResult] = useState<TeachBackFollowUpOut | null>(null)
  const [showExcerpt, setShowExcerpt] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (conceptOptions && conceptOptions.length > 0) {
      setOptions(conceptOptions)
      return
    }
    if (lockedConceptId) return
    let alive = true
    const enrolled = subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active' && s.n_concepts > 0)
    Promise.all(enrolled.map((s) => api.getGraph(s.subject_id, studentId).then((g) => ({ subject: s, nodes: g.nodes }))))
      .then((groups) => {
        if (!alive) return
        const all: ConceptOption[] = []
        groups.forEach(({ subject, nodes }) => nodes.forEach((n) => all.push({
          id: n.id, name: n.name, subject_id: subject.subject_id,
          subject_name: subject.name, color: subject.color, mastery: n.mastery,
        })))
        all.sort((a, b) => (a.mastery ?? 0.3) - (b.mastery ?? 0.3))
        setOptions(all)
        setSelectedId((cur) => cur || initialConceptId || all[0]?.id || null)
      })
      .catch(() => { /* handled by empty state */ })
    return () => { alive = false }
  }, [conceptOptions, lockedConceptId, subjects, initialConceptId, studentId])

  useEffect(() => {
    if (lockedConceptId) setSelectedId(lockedConceptId)
  }, [lockedConceptId])

  useEffect(() => {
    if (!lockedConceptId) return
    setResult(null)
    setFollowUpResult(null)
    setExplanation('')
    setFollowUpAnswer('')
    setError(null)
    setShowExcerpt(false)
  }, [lockedConceptId])

  useEffect(() => {
    if (!selectedId) { setLesson(null); return }
    let alive = true
    setLoadingLesson(true)
    setLessonError(null)
    setLesson(null)
    api.getLesson(selectedId, studentId)
      .then((res) => { if (alive) { setLesson(res); setLoadingLesson(false) } })
      .catch((err) => { if (alive) { setLessonError(err instanceof Error ? err.message : 'Could not load concept.'); setLoadingLesson(false) } })
    return () => { alive = false }
  }, [selectedId, studentId])

  // If the selected concept disappears (resource/subject deleted), move to a valid concept and reset stale attempt state.
  useEffect(() => {
    if (lockedConceptId || options.length === 0) return
    if (selectedId && !options.some((o) => o.id === selectedId)) {
      setSelectedId(options[0]?.id || null)
      setResult(null)
      setFollowUpResult(null)
      setExplanation('')
      setFollowUpAnswer('')
      setError(null)
      setShowExcerpt(false)
    }
  }, [options, selectedId, lockedConceptId])

  const selectedOption = useMemo(() => options.find((o) => o.id === selectedId), [options, selectedId])
  const teachBackPrompt = lesson?.lesson.teach_back_prompt
    || (selectedOption ? `Explain ${selectedOption.name}.` : 'Explain the main idea and why it works.')

  const resetForConcept = (id: string) => {
    if (lockedConceptId) return
    setSelectedId(id)
    setResult(null)
    setFollowUpResult(null)
    setExplanation('')
    setFollowUpAnswer('')
    setError(null)
    setShowExcerpt(false)
  }

  const resetAttempt = () => {
    setResult(null)
    setFollowUpResult(null)
    setExplanation('')
    setFollowUpAnswer('')
    setFollowUpBusy(false)
    setError(null)
    setShowExcerpt(false)
  }

  const submitExplanation = async () => {
    if (!selectedId) return
    if (explanation.trim().length < 12) {
      notify('Write or say a little more first.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      setResult(await api.evaluateTeachBack(studentId, selectedId, explanation.trim()))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not evaluate that explanation.')
    } finally {
      setBusy(false)
    }
  }

  const submitFollowUp = async () => {
    if (!result) return
    if (!followUpAnswer.trim()) { notify('Answer the follow-up first.'); return }
    setFollowUpBusy(true)
    setError(null)
    try {
      setFollowUpResult(await api.submitTeachBackFollowUp(result.session_id, followUpAnswer.trim()))
      await onRefresh?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not evaluate the follow-up.')
    } finally {
      setFollowUpBusy(false)
    }
  }

  if (!lockedConceptId && options.length === 0) {
    return (
      <div className="empty-state">
        <h3>No concepts available</h3>
        <p>Add resources to an active subject first, then return here.</p>
      </div>
    )
  }

  return (
    <div className="teachback-runner">
      {!lockedConceptId && (
        <div className="field compact-field teachback-picker">
          <label htmlFor="teachback-concept">Concept</label>
          <div className="select-wrap">
            <select id="teachback-concept" value={selectedId || ''} onChange={(e) => resetForConcept(e.target.value)}>
              {options.map((o) => (
                <option key={o.id} value={o.id}>{o.name} · {o.subject_name}</option>
              ))}
            </select>
            <ChevronDown size={16} />
          </div>
        </div>
      )}

      {selectedId && loadingLesson && <div className="panel skeleton-card"><div className="skeleton-line lg" /><div className="skeleton-line" /></div>}
      {selectedId && lessonError && <div className="alert alert-error">{lessonError}</div>}

      {selectedId && lesson && (
        <article className="panel teachback-card">
          <header className="teachback-head">
            <div>
              <p className="section-label">Teach It Back</p>
              <h2><MathText text={lesson.name} /></h2>
              <p className="teachback-prompt">
                {result ? 'Review your feedback below.' : 'Explain this in your own words without looking at the lesson.'}
              </p>
            </div>
            <span className="meta-text">{lesson.subject.name}</span>
          </header>

          {!result && (
            <>
              <div className="hint-strip">
                <Lightbulb size={15} />
                <span>{teachBackPrompt} A rough answer is fine; you can edit it before submitting.</span>
              </div>
              <label className="field-label" htmlFor="teachback-explanation">Your explanation</label>
              <textarea
                id="teachback-explanation"
                className="answer-textarea is-large"
                rows={7}
                value={explanation}
                onChange={(e) => setExplanation(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                    e.preventDefault()
                    if (!busy) void submitExplanation()
                  }
                }}
                placeholder="Write the main idea, then explain why or how it works. Use an example if you can."
                disabled={busy}
              />
              <div className="textarea-tools">
                <span className="muted small">Type or speak. Ctrl+Enter / Cmd+Enter submits.</span>
                <MicButton
                  onTranscript={(t) => setExplanation((v) => `${v}${v ? ' ' : ''}${t}`)}
                  disabled={busy}
                  label="Dictate your explanation"
                  onError={notify}
                />
              </div>
              {error && <div className="alert alert-error">{error}</div>}
              <div className="form-actions">
                <button className="btn btn-primary" onClick={() => void submitExplanation()} disabled={busy}>
                  {busy ? 'Checking…' : 'Check explanation'} <ArrowRight size={16} />
                </button>
              </div>
            </>
          )}

          {result && (
            <div className="teachback-result">
              <div className="result-toolbar">
                {result.evaluation_mode === 'offline' && (
                  <span className="muted small">AI feedback unavailable — using keyword check.</span>
                )}
                <button className="btn btn-ghost btn-sm result-retry" onClick={resetAttempt}>
                  <RefreshCw size={14} /> Try again
                </button>
              </div>

              <div className="strengths-gaps-grid">
                <section className="feedback-panel strengths-panel">
                  <h3><CheckCircle2 size={17} /> Strengths</h3>
                  <ul>
                    {result.strengths.map((s, i) => <li key={i}><MathText text={s} /></li>)}
                  </ul>
                </section>
                <section className="feedback-panel gaps-panel">
                  <h3><CircleAlert size={17} /> Gaps</h3>
                  {result.gaps.length > 0 ? (
                    <ul>{result.gaps.map((g, i) => <li key={i}><MathText text={g} /></li>)}</ul>
                  ) : (
                    <p className="all-good">No major gaps were found in this explanation.</p>
                  )}
                </section>
              </div>

              <div className="followup-card">
                <div className="section-label">Follow-up question</div>
                <h3><MathText text={result.follow_up} /></h3>
                {!followUpResult ? (
                  <>
                    <textarea
                      className="answer-textarea"
                      rows={3}
                      value={followUpAnswer}
                      onChange={(e) => setFollowUpAnswer(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                          e.preventDefault()
                          if (!followUpBusy) void submitFollowUp()
                        }
                      }}
                      placeholder="Answer in one or two sentences. Ctrl+Enter / Cmd+Enter submits."
                      disabled={followUpBusy}
                    />
                    <div className="form-actions">
                      <button className="btn btn-primary" onClick={() => void submitFollowUp()} disabled={followUpBusy}>
                        {followUpBusy ? 'Checking…' : 'Submit answer'} <ArrowRight size={15} />
                      </button>
                      <MicButton
                        onTranscript={(t) => setFollowUpAnswer((v) => `${v}${v ? ' ' : ''}${t}`)}
                        disabled={followUpBusy}
                        label="Dictate your follow-up answer"
                        onError={notify}
                      />
                    </div>
                  </>
                ) : (
                  <div className={`followup-result ${followUpResult.follow_up_correct ? 'is-correct' : 'is-wrong'}`}>
                    <div className="followup-result-head">
                      {followUpResult.follow_up_correct ? <CheckCircle2 size={18} /> : <CircleAlert size={18} />}
                      <strong>{followUpResult.follow_up_correct ? 'Correct' : 'Needs another look'}</strong>
                    </div>
                    <p><MathText text={followUpResult.feedback} /></p>
                    {followUpResult.cleared_backlog > 0 && (
                      <p className="muted small">Cleared {followUpResult.cleared_backlog} skipped item{followUpResult.cleared_backlog > 1 ? 's' : ''}.</p>
                    )}
                  </div>
                )}
                {error && <div className="alert alert-error">{error}</div>}
              </div>

              <div className="source-compare">
                <button className="text-button" onClick={() => setShowExcerpt((v) => !v)}>
                  <FileText size={14} /> {showExcerpt ? 'Hide excerpt' : 'Show excerpt'}
                </button>
                {result.citations[0] && (
                  <button className="btn btn-ghost btn-sm" onClick={() => onOpenSource(result.citations[0])}>
                    Open full source
                  </button>
                )}
                {showExcerpt && (
                  <blockquote className="source-excerpt">
                    <MathText text={result.source_excerpt || result.citations[0]?.snippet || ''} />
                  </blockquote>
                )}
              </div>

              {followUpResult && onComplete && (
                <footer className="form-actions form-actions-end">
                  <button className="btn btn-primary" onClick={() => void onComplete()}>
                    {completeLabel} <ArrowRight size={16} />
                  </button>
                </footer>
              )}
            </div>
          )}
        </article>
      )}
    </div>
  )
}
