import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight, CheckCircle2, ChevronDown, CircleAlert, FileText, Lightbulb, RefreshCw, Sparkles, Target,
} from 'lucide-react'
import { api } from '../api'
import type {
  Citation, LessonPayload, SubjectSummary, TeachBackFollowUpOut, TeachBackOut,
} from '../types'
import { MicButton } from './MicButton'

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

  // Load selectable concepts from enrolled subject graphs when not provided.
  useEffect(() => {
    if (conceptOptions && conceptOptions.length > 0) {
      setOptions(conceptOptions)
      return
    }
    if (lockedConceptId) return
    let alive = true
    const enrolled = subjects.filter((s) => s.enrolled)
    Promise.all(enrolled.map((s) => api.getGraph(s.subject_id, studentId).then((g) => ({
      subject: s,
      nodes: g.nodes,
    })))).then((groups) => {
      if (!alive) return
      const all: ConceptOption[] = []
      groups.forEach(({ subject, nodes }) => {
        nodes.forEach((n) => all.push({
          id: n.id, name: n.name, subject_id: subject.subject_id,
          subject_name: subject.name, color: subject.color, mastery: n.mastery,
        }))
      })
      all.sort((a, b) => (a.mastery ?? 0.3) - (b.mastery ?? 0.3))
      setOptions(all)
      if (!selectedId && all.length > 0) setSelectedId(initialConceptId || all[0].id)
    }).catch(() => { /* leave empty; setup screen handles */ })
    return () => { alive = false }
  }, [conceptOptions, lockedConceptId, subjects, initialConceptId])

  useEffect(() => {
    if (lockedConceptId) {
      setSelectedId(lockedConceptId)
    } else if (initialConceptId && !selectedId) {
      setSelectedId(initialConceptId)
    }
  }, [lockedConceptId, initialConceptId])

  // Reset when the locked concept changes (Teach Me step transition).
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
    api.getLesson(selectedId, studentId)
      .then((res) => { if (alive) { setLesson(res); setLoadingLesson(false) } })
      .catch((err) => { if (alive) { setLessonError(err instanceof Error ? err.message : 'Could not load concept.'); setLoadingLesson(false) } })
    return () => { alive = false }
  }, [selectedId, studentId])

  const selectedOption = useMemo(
    () => options.find((o) => o.id === selectedId) || (lesson ? {
      id: lesson.concept_id, name: lesson.name, subject_id: lesson.subject_id || '',
      subject_name: lesson.subject.name, color: lesson.subject.color, mastery: lesson.mastery,
    } : null),
    [options, selectedId, lesson],
  )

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
      notify('Write or say a little more — even a rough explanation helps.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const res = await api.evaluateTeachBack(studentId, selectedId, explanation.trim())
      setResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not evaluate that explanation.')
    } finally {
      setBusy(false)
    }
  }

  const submitFollowUp = async () => {
    if (!result) return
    if (!followUpAnswer.trim()) { notify('Answer the follow-up first — one sentence is enough.'); return }
    setFollowUpBusy(true)
    setError(null)
    try {
      const res = await api.submitTeachBackFollowUp(result.session_id, followUpAnswer.trim())
      setFollowUpResult(res)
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
        <div className="empty-icon"><Target size={24} /></div>
        <h3>Choose a concept to teach back</h3>
        <p>Add a subject first, then pick a concept. You’ll explain it without notes.</p>
      </div>
    )
  }

  return (
    <div className="teachback-runner">
      {!lockedConceptId && (
        <div className="teachback-picker">
          <label htmlFor="teachback-concept">Concept to explain</label>
          <div className="select-wrap">
            <select id="teachback-concept" value={selectedId || ''} onChange={(e) => resetForConcept(e.target.value)}>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name} · {o.subject_name} · {Math.round((o.mastery ?? 0.3) * 100)}%
                </option>
              ))}
            </select>
            <ChevronDown size={17} />
          </div>
        </div>
      )}

      {!selectedId && <div className="empty-state"><p>Pick a concept above to begin.</p></div>}

      {selectedId && loadingLesson && <div className="teachback-card skeleton-card"><div className="skeleton-line lg" /><div className="skeleton-line" /></div>}

      {selectedId && lessonError && (
        <div className="inline-alert"><CircleAlert size={16} /><span>{lessonError}</span></div>
      )}

      {selectedId && lesson && (
        <>
          <article className="teachback-card">
            <header className="teachback-head">
              <div>
                <p className="eyebrow"><Sparkles size={14} /> Teach it back</p>
                <h2>{lesson.name}</h2>
                <p className="teachback-prompt">
                  {result ? 'Compare your explanation with the feedback below.' : (lesson.lesson.teach_back_prompt || 'Explain this idea in your own words, as if teaching a classmate.')}
                </p>
              </div>
              <span className="subject-pill" style={{ ['--subject-color' as string]: lesson.subject.color }}>
                <span className="subject-dot" /> {lesson.subject.name}
              </span>
            </header>

            {!result && (
              <>
                <div className="teachback-guidance">
                  <Lightbulb size={16} />
                  <span><strong>Closed-book first.</strong> Don’t look at the lesson. A rough, honest explanation is exactly what we need.</span>
                </div>
                <label className="field-label" htmlFor="teachback-explanation">Your explanation</label>
                <div className="teachback-input-wrap">
                  <textarea
                    id="teachback-explanation"
                    className="answer-textarea is-large"
                    rows={7}
                    value={explanation}
                    onChange={(e) => setExplanation(e.target.value)}
                    placeholder="Start with the big idea, then explain why or how it works. Use an example if you can…"
                    disabled={busy}
                  />
                  <div className="textarea-tools">
                    <span className="muted small">Type or use the microphone. Your words, not a textbook quote.</span>
                    <MicButton onTranscript={(t) => setExplanation((v) => `${v}${v ? ' ' : ''}${t}`)} disabled={busy} label="Dictate your answer" onError={notify} />
                  </div>
                </div>
                {error && <div className="inline-alert"><CircleAlert size={16} /><span>{error}</span></div>}
                <div className="teachback-actions">
                  <button className="btn btn-primary btn-lg" onClick={() => void submitExplanation()} disabled={busy}>
                    {busy ? 'Reading your explanation…' : 'Check my explanation'} <ArrowRight size={17} />
                  </button>
                  <span className="muted small">You’ll get multiple strengths and gaps, then exactly one follow-up question.</span>
                </div>
              </>
            )}

            {result && (
              <div className="teachback-result">
                <div className="teachback-metrics">
                  <div className="coverage-block">
                    <span className="eyebrow">Rubric coverage</span>
                    <div className="coverage-row">
                      <strong>{Math.round(result.rubric_coverage * 100)}%</strong>
                      <div className="coverage-bar"><span style={{ width: `${Math.round(result.rubric_coverage * 100)}%` }} /></div>
                    </div>
                    <span className="muted small">Before: {Math.round(result.mastery_before * 100)}% mastery</span>
                  </div>
                  <button className="btn btn-ghost btn-sm" onClick={resetAttempt}>
                    <RefreshCw size={14} /> Explain again
                  </button>
                </div>

                <div className="strengths-gaps-grid">
                  <section className="feedback-panel strengths-panel">
                    <h3><CheckCircle2 size={18} /> What landed</h3>
                    <ul>
                      {result.strengths.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  </section>
                  <section className="feedback-panel gaps-panel">
                    <h3><CircleAlert size={18} /> What to sharpen</h3>
                    {result.gaps.length > 0 ? (
                      <ul>{result.gaps.map((g, i) => <li key={i}>{g}</li>)}</ul>
                    ) : (
                      <p className="all-good">No major gaps detected in this explanation. The follow-up will test whether you can apply it.</p>
                    )}
                  </section>
                </div>

                <div className="followup-card">
                  <div className="eyebrow"><Target size={14} /> One follow-up</div>
                  <h3>{result.follow_up}</h3>
                  {!followUpResult ? (
                    <>
                      <textarea
                        className="answer-textarea"
                        rows={3}
                        value={followUpAnswer}
                        onChange={(e) => setFollowUpAnswer(e.target.value)}
                        placeholder="Answer in one or two sentences…"
                        disabled={followUpBusy}
                      />
                      <div className="followup-actions">
                        <button className="btn btn-primary" onClick={() => void submitFollowUp()} disabled={followUpBusy}>
                          {followUpBusy ? 'Checking…' : 'Submit follow-up'} <ArrowRight size={16} />
                        </button>
                        <MicButton onTranscript={(t) => setFollowUpAnswer((v) => `${v}${v ? ' ' : ''}${t}`)} disabled={followUpBusy} label="Dictate your follow-up" onError={notify} />
                      </div>
                    </>
                  ) : (
                    <div className={`followup-result ${followUpResult.follow_up_correct ? 'is-correct' : 'is-wrong'}`}>
                      <div className="followup-result-head">
                        {followUpResult.follow_up_correct ? <CheckCircle2 size={19} /> : <CircleAlert size={19} />}
                        <strong>{followUpResult.follow_up_correct ? 'Nice — you applied the idea.' : 'Not quite yet.'}</strong>
                      </div>
                      <p>{followUpResult.feedback}</p>
                      <div className="mastery-shift">
                        <span>{lesson.name} mastery</span>
                        <strong>{Math.round(followUpResult.mastery_before * 100)}%</strong>
                        <ArrowRight size={14} />
                        <strong>{Math.round(followUpResult.mastery_after * 100)}%</strong>
                      </div>
                      {followUpResult.cleared_backlog > 0 && (
                        <p className="cleared-note"><CheckCircle2 size={14} /> Cleared {followUpResult.cleared_backlog} backlog item{followUpResult.cleared_backlog > 1 ? 's' : ''}.</p>
                      )}
                    </div>
                  )}
                  {error && <div className="inline-alert"><CircleAlert size={16} /><span>{error}</span></div>}
                </div>

                <div className="source-compare">
                  <button className="source-link" onClick={() => setShowExcerpt((v) => !v)}>
                    <FileText size={15} /> {showExcerpt ? 'Hide' : 'Compare with'} the original source
                  </button>
                  {result.citations[0] && (
                    <button className="btn btn-ghost btn-sm" onClick={() => onOpenSource(result.citations[0])}>
                      View original source
                    </button>
                  )}
                  {showExcerpt && (
                    <blockquote className="source-excerpt">{result.source_excerpt || result.citations[0]?.snippet}</blockquote>
                  )}
                </div>

                {followUpResult && (onComplete || result.evaluation_mode === 'offline') && (
                  <footer className="teachback-footer">
                    {result.evaluation_mode === 'offline' && (
                      <span className="muted small">Offline rubric check. Add an API key for AI-written feedback.</span>
                    )}
                    {onComplete && (
                      <button className="btn btn-primary btn-lg" onClick={() => void onComplete()}>
                        {completeLabel} <ArrowRight size={17} />
                      </button>
                    )}
                  </footer>
                )}
              </div>
            )}
          </article>
        </>
      )}
    </div>
  )
}
