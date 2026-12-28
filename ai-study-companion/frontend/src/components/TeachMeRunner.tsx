import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowRight, BookOpen, Check, CheckCircle2, Circle, GraduationCap,
  ListChecks, Play, RotateCcw, SkipForward, Sparkles, XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { Citation, GraphData, SubjectSummary, TeachMePlan, TeachMeStep } from '../types'
import { LessonCard } from './LessonCard'
import { QuizRunner } from './QuizRunner'
import { TeachBackRunner } from './TeachBackRunner'

export interface TeachIntent {
  conceptId?: string
  subjectId?: string
  nonce: number
}

interface TeachMeRunnerProps {
  studentId: string
  subjects: SubjectSummary[]
  intent?: TeachIntent | null
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onGoToday: () => void
  notify: (message: string) => void
}

interface ConceptMeta {
  id: string
  name: string
  subject_id: string
  mastery: number
}

function QuizTeachStep({
  plan, step, studentId, onOpenSource, notify, onComplete, onSkip, busy,
}: {
  plan: TeachMePlan
  step: TeachMeStep
  studentId: string
  onOpenSource: (c: Citation) => void
  notify: (m: string) => void
  onComplete: () => void | Promise<void>
  onSkip: () => void | Promise<void>
  busy: boolean
}) {
  const [quiz, setQuiz] = useState<{ quiz_id: string; questions: import('../types').QuestionPublic[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const created = useRef(false)

  useEffect(() => {
    if (created.current) return
    created.current = true
    let alive = true
    api.createQuiz({
      student_id: studentId, subject_id: step.subject_id,
      scope: { concepts: [step.concept_id] },
      n_questions: 2,
      types: ['mcq', 'short', 'numerical'],
      mode: 'practice', difficulty: 'adaptive',
    }).then((res) => {
      if (!alive) return
      if (!res.questions.length) setError('No practice questions are available for this concept yet.')
      else setQuiz(res)
    }).catch((err) => {
      if (alive) setError(err instanceof Error ? err.message : 'Could not prepare the quiz.')
    }).finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [plan.plan_id, step.id, step.concept_id, step.subject_id, studentId])

  if (loading) return <div className="quiz-card skeleton-card"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-line short" /></div>
  if (error) {
    return (
      <div className="lesson-error inline-alert">
        <XCircle size={18} /><span>{error}</span>
        <button className="btn btn-quiet btn-sm" onClick={() => void onSkip()} disabled={busy}>Skip for now</button>
      </div>
    )
  }
  if (!quiz) return null
  return (
    <QuizRunner
      quizId={quiz.quiz_id}
      questions={quiz.questions}
      studentId={studentId}
      onOpenSource={onOpenSource}
      notify={notify}
      actionLabel="Continue session"
      onAction={onComplete}
      actionBusy={busy}
    />
  )
}

export function TeachMeRunner({
  studentId, subjects, intent, onOpenSource, onRefresh, onGoToday, notify,
}: TeachMeRunnerProps) {
  const enrolled = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const [graphs, setGraphs] = useState<Record<string, GraphData>>({})
  const [setupSubjects, setSetupSubjects] = useState<Set<string>>(new Set())
  const [selectedConcepts, setSelectedConcepts] = useState<Set<string>>(new Set())
  const [, setConceptsTouched] = useState(false)
  const [plan, setPlan] = useState<TeachMePlan | null>(null)
  const [building, setBuilding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [showPath, setShowPath] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const initializedRef = useRef(false)

  // Load graph concepts with mastery for the picker.
  useEffect(() => {
    let alive = true
    Promise.all(enrolled.map(async (s) => {
      try { return { sid: s.subject_id, graph: await api.getGraph(s.subject_id, studentId) } } catch { return null }
    })).then((rows) => {
      if (!alive) return
      const next: Record<string, GraphData> = {}
      rows.forEach((r) => { if (r) next[r.sid] = r.graph })
      setGraphs(next)
      if (!initializedRef.current) {
        initializedRef.current = true
        const initialSubjects = intent?.subjectId && enrolled.some((s) => s.subject_id === intent.subjectId)
          ? [intent.subjectId]
          : enrolled.map((s) => s.subject_id)
        setSetupSubjects(new Set(initialSubjects))
        if (!intent?.conceptId) {
          const c = new Set<string>()
          initialSubjects.forEach((sid) => (next[sid]?.nodes || []).forEach((n) => c.add(n.id)))
          setSelectedConcepts(c)
          setConceptsTouched(false)
        }
      }
    }).catch(() => { /* setup still shows a helpful empty state */ })
    return () => { alive = false }
  }, [enrolled.map((s) => s.subject_id).join('|')])

  const conceptMeta: ConceptMeta[] = useMemo(() => {
    const out: ConceptMeta[] = []
    enrolled.forEach((s) => {
      (graphs[s.subject_id]?.nodes || []).forEach((n) => {
        out.push({ id: n.id, name: n.name, subject_id: s.subject_id, mastery: n.mastery ?? 0.3 })
      })
    })
    return out
  }, [graphs, enrolled])

  // Recompute concepts when a subject chip is toggled.
  const toggleSubject = (sid: string) => {
    const adding = !setupSubjects.has(sid)
    const nextSubjects = new Set(setupSubjects)
    if (adding) nextSubjects.add(sid); else nextSubjects.delete(sid)
    setSetupSubjects(nextSubjects)
    const nextConcepts = new Set(selectedConcepts)
    ;(graphs[sid]?.nodes || []).forEach((n) => { if (adding) nextConcepts.add(n.id); else nextConcepts.delete(n.id) })
    setSelectedConcepts(nextConcepts)
    setConceptsTouched(true)
  }

  const toggleConcept = (cid: string) => {
    const next = new Set(selectedConcepts)
    if (next.has(cid)) next.delete(cid); else next.add(cid)
    setSelectedConcepts(next)
    setConceptsTouched(true)
  }

  const selectAllInSubjects = () => {
    const next = new Set<string>()
    setupSubjects.forEach((sid) => (graphs[sid]?.nodes || []).forEach((n) => next.add(n.id)))
    setSelectedConcepts(next)
    setConceptsTouched(true)
  }

  const createPlan = async (subjectIds: string[], conceptIds: string[]) => {
    setBuilding(true)
    setError(null)
    try {
      const res = await api.createTeachMePlan(studentId, subjectIds, conceptIds)
      setPlan(res)
      setShowPath(false)
      await onRefresh()
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not build a Teach Me plan.'
      setError(message)
      notify(message)
    } finally {
      setBuilding(false)
    }
  }

  // "Teach me X" from Today auto-creates a focused plan.
  useEffect(() => {
    if (!intent?.conceptId) return
    let alive = true
    setBuilding(true)
    setError(null)
    setPlan(null)
    api.createTeachMePlan(studentId, intent.subjectId ? [intent.subjectId] : [], [intent.conceptId])
      .then(async (res) => { if (alive) { setPlan(res); setShowPath(false); await onRefresh() } })
      .catch((err) => { if (alive) { const message = err instanceof Error ? err.message : 'Could not build a plan.'; setError(message); notify(message) } })
      .finally(() => { if (alive) setBuilding(false) })
    return () => { alive = false }
  }, [intent?.nonce])

  // Subject-only intent: return to setup with that subject pre-selected.
  useEffect(() => {
    if (!intent || intent.conceptId || !intent.subjectId) return
    setPlan(null)
    setSetupSubjects(new Set([intent.subjectId]))
    const next = new Set<string>()
    ;(graphs[intent.subjectId]?.nodes || []).forEach((n) => next.add(n.id))
    if (next.size > 0) {
      setSelectedConcepts(next)
      setConceptsTouched(false)
    }
  }, [intent?.nonce])

  const buildFromSetup = () => {
    const subjectIds = Array.from(setupSubjects)
    if (subjectIds.length === 0) { notify('Choose at least one subject.'); return }
    const chosen = Array.from(selectedConcepts).filter((cid) => conceptMeta.some((c) => c.id === cid && subjectIds.includes(c.subject_id)))
    if (chosen.length === 0) { notify('Choose at least one concept.'); return }
    const allCount = conceptMeta.filter((c) => subjectIds.includes(c.subject_id)).length
    const conceptIds = chosen.length === allCount ? [] : chosen // [] = all concepts in the chosen subjects
    void createPlan(subjectIds, conceptIds)
  }

  const completeCurrentStep = async () => {
    if (!plan?.current_step) return
    setBusy(true)
    try {
      const updated = await api.completeTeachStep(plan.plan_id, plan.current_step.id, studentId)
      setPlan(updated)
      await onRefresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not save that step.')
    } finally {
      setBusy(false)
    }
  }

  const skipCurrentStep = async () => {
    if (!plan?.current_step) return
    setBusy(true)
    try {
      const updated = await api.skipTeachStep(plan.plan_id, plan.current_step.id, studentId)
      setPlan(updated)
      await onRefresh()
      notify('Moved to Backlog.')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not skip that step.')
    } finally {
      setBusy(false)
    }
  }

  const startOver = () => {
    setPlan(null)
    setShowPath(false)
    setError(null)
    setConceptsTouched(false)
    const initial = enrolled.map((s) => s.subject_id)
    setSetupSubjects(new Set(initial))
    const c = new Set<string>()
    initial.forEach((sid) => (graphs[sid]?.nodes || []).forEach((n) => c.add(n.id)))
    setSelectedConcepts(c)
  }

  const current: TeachMeStep | null = plan?.current_step || null
  const stepIndex = plan && current ? plan.steps.findIndex((s) => s.id === current.id) + 1 : 0
  const remainingConcepts = plan?.remaining_concept_ids || []

  const continueNextConcepts = async () => {
    if (!plan || remainingConcepts.length === 0) return
    setBusy(true)
    setError(null)
    try {
      const res = await api.createTeachMePlan(studentId, plan.subject_ids, remainingConcepts)
      setPlan(res)
      setShowPath(false)
      await onRefresh()
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not build the next session.')
    } finally {
      setBusy(false)
    }
  }

  if (building && !plan) {
    return (
      <div className="teach-loading">
        <h3>Building your session…</h3>
        <p>Ordering concepts, adding prerequisite review, and preparing quick checks and teach-backs.</p>
      </div>
    )
  }

  if (!plan) {
    const visibleConcepts = conceptMeta.filter((c) => setupSubjects.has(c.subject_id))
    return (
      <div className="teach-setup">
        <div className="teach-setup-intro">
          <div className="teach-setup-mark"><GraduationCap size={24} /></div>
          <div>
            <p className="kicker">Teach Me</p>
            <h3>Build a study session</h3>
            <p>
              Each session has 5–7 steps: a short lesson, a quick check, and a Teach It Back for up to two concepts. Weak prerequisites are reviewed first, and you can skip anything — skipped steps move to Backlog.
            </p>
          </div>
        </div>

        <div className="setup-block">
          <div className="setup-block-head">
            <div>
              <span className="kicker">Subjects</span>
              <h4>Choose subjects</h4>
            </div>
            <span className="muted small">Pick one subject for exam prep, or mix a few.</span>
          </div>
          <div className="subject-pick-grid">
            {enrolled.map((s) => {
              const active = setupSubjects.has(s.subject_id)
              return (
                <button
                  key={s.subject_id}
                  type="button"
                  className={`subject-pick ${active ? 'is-active' : ''}`}
                  style={{ ['--subject-color' as string]: s.color }}
                  onClick={() => toggleSubject(s.subject_id)}
                  aria-pressed={active}
                >
                  <span className="subject-pick-check">{active ? <Check size={15} /> : null}</span>
                  <span className="subject-dot" />
                  <div>
                    <strong>{s.name}</strong>
                    <span>{s.n_concepts} concepts</span>
                  </div>
                </button>
              )
            })}
            {enrolled.length === 0 && <p className="muted">No active subjects yet. Add or reactivate a subject from Subjects &amp; Resources on Today.</p>}
          </div>
        </div>

        <div className="setup-block">
          <div className="setup-block-head">
            <div>
              <span className="kicker">Concepts</span>
              <h4>All of them, or just the ones you choose</h4>
            </div>
            <button type="button" className="text-button" onClick={selectAllInSubjects} disabled={setupSubjects.size === 0}>
              Select all in chosen subjects
            </button>
          </div>
          {visibleConcepts.length === 0 ? (
            <p className="muted">Choose a subject above to see its concepts.</p>
          ) : (
            <div className="concept-pick-grid">
              {visibleConcepts.map((c) => {
                const checked = selectedConcepts.has(c.id)
                const s = enrolled.find((x) => x.subject_id === c.subject_id)
                return (
                  <button
                    key={c.id}
                    type="button"
                    className={`concept-pick ${checked ? 'is-checked' : ''}`}
                    onClick={() => toggleConcept(c.id)}
                    aria-pressed={checked}
                  >
                    <span className="concept-check">{checked ? <Check size={13} /> : null}</span>
                    <span className="subject-dot" style={{ background: s?.color }} />
                    <span className="concept-pick-name">{c.name}</span>
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {error && <div className="inline-alert"><XCircle size={16} /><span>{error}</span></div>}
        <div className="teach-setup-footer">
          <p className="muted small">
            <ListChecks size={14} /> Later concepts continue in a new session once this one ends.
          </p>
          <button className="btn btn-primary btn-lg" onClick={buildFromSetup} disabled={building || !!intent?.conceptId || enrolled.length === 0}>
            <Play size={17} fill="currentColor" /> {building ? 'Building…' : 'Build session'}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="teach-plan">
      <header className="plan-runner-head">
        <div>
          <p className="kicker"><GraduationCap size={14} /> Teach Me session</p>
          <h2>{plan.completed === plan.total && plan.total > 0 ? 'Session complete' : 'Current step'}</h2>
          <div className="plan-progress-row">
            <div className="plan-progress-track"><span style={{ width: `${plan.total ? ((plan.completed + plan.skipped) / plan.total) * 100 : 0}%` }} /></div>
            <span>{plan.completed} done{plan.skipped > 0 ? ` · ${plan.skipped} in Backlog` : ''} · {plan.total} steps</span>
          </div>
        </div>
        <div className="plan-runner-actions">
          <button type="button" className="btn btn-quiet btn-sm" onClick={() => setShowPath((v) => !v)}>
            <ListChecks size={15} /> {showPath ? 'Hide steps' : 'View steps'}
          </button>
          <button type="button" className="btn btn-quiet btn-sm" onClick={startOver}>
            <RotateCcw size={14} /> New session
          </button>
        </div>
      </header>

      {showPath && (
        <ol className="path-list">
          {plan.steps.map((s) => (
            <li key={s.id} className={`path-item is-${s.status} ${current?.id === s.id ? 'is-current' : ''}`}>
              <span className="path-icon">
                {s.status === 'completed' ? <CheckCircle2 size={16} /> : s.status === 'skipped' ? <SkipForward size={15} /> : s.status === 'pending' && current?.id === s.id ? <Play size={13} /> : <Circle size={15} />}
              </span>
              <span className="path-title">{s.title}</span>
              <span className="path-sub">{s.subject_name} · {s.estimated_minutes} min</span>
            </li>
          ))}
        </ol>
      )}

      {!current && (
        <div className="path-complete-card">
          <div className="path-complete-mark"><CheckCircle2 size={30} /></div>
          <h3>Session complete</h3>
          <p>
            {plan.completed} step{plan.completed === 1 ? '' : 's'} done{plan.skipped > 0 ? `, ${plan.skipped} moved to Backlog` : ''}.
            {remainingConcepts.length > 0 ? ` ${remainingConcepts.length} more concept${remainingConcepts.length === 1 ? '' : 's'} left in this plan.` : ''}
          </p>
          <div className="path-complete-actions">
            {remainingConcepts.length > 0 ? (
              <button className="btn btn-primary btn-lg" onClick={() => void continueNextConcepts()} disabled={busy}>
                {busy ? 'Building…' : 'Continue to next concepts'} <ArrowRight size={17} />
              </button>
            ) : (
              <button className="btn btn-primary btn-lg" onClick={onGoToday}>Back to Today <ArrowRight size={17} /></button>
            )}
            <button className="btn btn-quiet btn-lg" onClick={startOver} disabled={busy}>
              <RotateCcw size={15} /> New session
            </button>
          </div>
        </div>
      )}

      {current && (
        <div className="current-step-wrap">
          <div className="current-step-bar">
            <span className="step-count">Step {stepIndex} of {plan.total}</span>
            {current.is_prerequisite_booster && <span className="booster-pill"><Sparkles size={13} /> Prerequisite boost</span>}
            <span className="subject-dot" style={{ background: current.color }} />
            <span className="current-step-subject">{current.subject_name}</span>
            {current.step_type !== 'lesson' && current.step_type !== 'review' && (
              <button className="text-button skip-link" onClick={() => void skipCurrentStep()} disabled={busy}>
                Skip for now <SkipForward size={14} />
              </button>
            )}
          </div>

          {(current.step_type === 'lesson' || current.step_type === 'review') && (
            <LessonCard
              key={`${current.id}-${current.concept_id}-${current.step_type}`}
              studentId={studentId}
              conceptId={current.concept_id}
              mode={current.step_type === 'review' ? 'review' : 'lesson'}
              titleOverride={current.title}
              onOpenSource={onOpenSource}
              onComplete={completeCurrentStep}
              onSkip={skipCurrentStep}
              completeLabel={current.step_type === 'review' ? 'Finish review' : 'Continue'}
              busy={busy}
            />
          )}

          {current.step_type === 'quiz' && (
            <div className="step-runner-card">
              <div className="step-runner-title"><BookOpen size={18} /> <h3>{current.title}</h3></div>
              <QuizTeachStep
                key={current.id}
                plan={plan}
                step={current}
                studentId={studentId}
                onOpenSource={onOpenSource}
                notify={notify}
                onComplete={completeCurrentStep}
                onSkip={skipCurrentStep}
                busy={busy}
              />
            </div>
          )}

          {current.step_type === 'teach_back' && (
            <TeachBackRunner
              key={current.id}
              studentId={studentId}
              subjects={subjects}
              lockedConceptId={current.concept_id}
              onOpenSource={onOpenSource}
              onRefresh={onRefresh}
              onComplete={completeCurrentStep}
              completeLabel="Continue session"
              notify={notify}
            />
          )}
        </div>
      )}
    </div>
  )
}
