import { useMemo, useState } from 'react'
import {
  ArrowLeft, ArrowRight, BookOpen, CheckCircle2, ClipboardList, Crosshair, Play, RefreshCw, Target, TriangleAlert,
} from 'lucide-react'
import { api } from '../api'
import type {
  Citation, QuestionPublic, ReportData, SubjectSummary, ViewName,
} from '../types'
import { QuizRunner } from '../components/QuizRunner'
import { CitationList, ProgressRing } from '../components/Bits'
import { pct } from '../lib/format'

interface PracticeViewProps {
  studentId: string
  subjects: SubjectSummary[]
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onGo: (view: ViewName) => void
  notify: (message: string) => void
}

type QuizMode = 'weakness' | 'diagnostic' | 'practice'

const MODES: { id: QuizMode; title: string; description: string; icon: React.ReactNode }[] = [
  { id: 'weakness', title: 'Target my weak spots', description: 'More questions from your weakest concepts.', icon: <Target size={20} /> },
  { id: 'diagnostic', title: 'Diagnostic check', description: 'Sample each topic to map what you know.', icon: <Crosshair size={20} /> },
  { id: 'practice', title: 'Balanced practice', description: 'A gentle mix across the subject.', icon: <BookOpen size={20} /> },
]

export function PracticeView({ studentId, subjects, onOpenSource, onRefresh, onGo, notify }: PracticeViewProps) {
  const enrolled = useMemo(() => subjects.filter((s) => s.enrolled), [subjects])
  const [phase, setPhase] = useState<'setup' | 'running' | 'report'>('setup')
  const [subjectId, setSubjectId] = useState<string>(enrolled[0]?.subject_id || '')
  const [mode, setMode] = useState<QuizMode>('weakness')
  const [count, setCount] = useState(5)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [quiz, setQuiz] = useState<{ quizId: string; questions: QuestionPublic[] } | null>(null)
  const [report, setReport] = useState<ReportData | null>(null)
  const [reportBusy, setReportBusy] = useState(false)

  const start = async () => {
    if (!subjectId) { notify('Choose a subject first.'); return }
    setStarting(true)
    setError(null)
    try {
      const res = await api.createQuiz({
        student_id: studentId, subject_id: subjectId, n_questions: count,
        types: ['mcq', 'short', 'numerical'], mode, difficulty: 'adaptive',
      })
      if (!res.questions.length) {
        const message = 'No questions are available for this selection yet. Try another subject or mode.'
        setError(message); notify(message); return
      }
      setQuiz({ quizId: res.quiz_id, questions: res.questions })
      setReport(null)
      setPhase('running')
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not create the quiz.'
      setError(message); notify(message)
    } finally {
      setStarting(false)
    }
  }

  const openReport = async () => {
    if (!quiz) return
    setReportBusy(true)
    try {
      const res = await api.getReport(quiz.quizId)
      setReport(res)
      setPhase('report')
      await onRefresh()
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not load the report.')
    } finally {
      setReportBusy(false)
    }
  }

  const restart = () => {
    setPhase('setup'); setQuiz(null); setReport(null); setError(null)
  }

  if (phase === 'running' && quiz) {
    return (
      <div className="view practice-view">
        <header className="view-heading compact-heading">
          <div>
            <p className="eyebrow"><ClipboardList size={14} /> Practice</p>
            <h1>{MODES.find((m) => m.id === mode)?.title || 'Quiz'}</h1>
          </div>
          <button className="btn btn-quiet btn-sm" onClick={restart}><ArrowLeft size={15} /> Leave quiz</button>
        </header>
        <QuizRunner
          quizId={quiz.quizId}
          questions={quiz.questions}
          studentId={studentId}
          onOpenSource={onOpenSource}
          notify={notify}
          actionLabel="See full report"
          onAction={openReport}
          actionBusy={reportBusy}
          secondaryLabel="Start another quiz"
          onSecondary={restart}
        />
      </div>
    )
  }

  if (phase === 'report' && report) {
    return (
      <div className="view practice-view">
        <header className="view-heading compact-heading">
          <div>
            <p className="eyebrow"><ClipboardList size={14} /> Quiz report</p>
            <h1>What the quiz found.</h1>
          </div>
          <div className="heading-actions">
            <button className="btn btn-quiet btn-sm" onClick={restart}><RefreshCw size={14} /> Practice again</button>
            <button className="btn btn-quiet btn-sm" onClick={() => onGo('today')}>Back to Today <ArrowRight size={15} /></button>
          </div>
        </header>

        <section className="report-hero">
          <ProgressRing value={report.score} size={112} stroke={10} label={pct(report.score)} sublabel="score" />
          <div className="report-hero-copy">
            <h2>{report.summary}</h2>
            <div className="topic-score-row">
              {report.by_topic.map((t) => (
                <div key={t.topic} className="topic-score">
                  <span>{t.name}</span>
                  <strong>{pct(t.accuracy)}</strong>
                  <em>{t.n_questions} Q</em>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="report-grid">
          <div className="report-panel">
            <div className="section-heading"><div><p className="eyebrow">Next steps</p><h3>Your short plan</h3></div></div>
            <ol className="next-steps-list">
              {report.next_steps.map((step, i) => (
                <li key={i}><span>{i + 1}</span><p>{step}</p></li>
              ))}
            </ol>
            {Object.keys(report.by_difficulty).length > 0 && (
              <div className="difficulty-breakdown">
                <span className="eyebrow">By difficulty</span>
                {Object.entries(report.by_difficulty).map(([level, score]) => (
                  <div key={level} className="difficulty-row">
                    <span>{level === '1' ? 'Easy' : level === '2' ? 'Medium' : 'Hard'}</span>
                    <div className="difficulty-bar"><span style={{ width: `${Math.round(score * 100)}%` }} /></div>
                    <strong>{pct(score)}</strong>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="report-panel">
            <div className="section-heading"><div><p className="eyebrow">Weak concepts</p><h3>Where to look closer</h3></div></div>
            {report.weak_concepts.length === 0 ? (
              <div className="empty-state compact-empty"><div className="empty-icon"><CheckCircle2 size={22} /></div><h3>No weak concepts flagged</h3><p>Nice. Keep concepts warm with spaced review.</p></div>
            ) : (
              <div className="report-weak-list">
                {report.weak_concepts.map((w) => (
                  <article key={w.concept_id} className="report-weak-card">
                    <div className="report-weak-head">
                      <h4>{w.name}</h4>
                      <span className="mastery-number">{pct(w.mastery)}</span>
                    </div>
                    {w.misconceptions.length > 0 && (
                      <p className="misconception"><TriangleAlert size={14} /> {w.misconceptions[0]}</p>
                    )}
                    <CitationList citations={w.review_citations} onOpenSource={onOpenSource} compact />
                  </article>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    )
  }

  return (
    <div className="view practice-view">
      <header className="view-heading">
        <div>
          <p className="eyebrow"><ClipboardList size={14} /> Practice</p>
          <h1>Practice that checks understanding.</h1>
          <p className="lede">Short quizzes feed your mastery map. A wrong answer tells us which idea to revisit — not that you failed.</p>
        </div>
      </header>

      <section className="practice-setup-grid">
        <div className="practice-card">
          <span className="eyebrow">1 · Subject</span>
          <h3>Pick a subject</h3>
          <div className="subject-pick-grid is-single">
            {enrolled.map((s) => (
              <button
                key={s.subject_id}
                type="button"
                className={`subject-pick ${subjectId === s.subject_id ? 'is-active' : ''}`}
                style={{ ['--subject-color' as string]: s.color }}
                onClick={() => setSubjectId(s.subject_id)}
                aria-pressed={subjectId === s.subject_id}
              >
                <span className="subject-pick-check">{subjectId === s.subject_id ? <CheckCircle2 size={16} /> : null}</span>
                <span className="subject-dot" />
                <div><strong>{s.name}</strong><span>{s.n_concepts} concepts · {Math.round(s.mastery * 100)}% mastery</span></div>
              </button>
            ))}
            {enrolled.length === 0 && <p className="muted">Enroll in a subject from the Plan page first.</p>}
          </div>
        </div>

        <div className="practice-card">
          <span className="eyebrow">2 · Mode</span>
          <h3>Choose the purpose</h3>
          <div className="mode-grid">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`mode-card ${mode === m.id ? 'is-active' : ''}`}
                onClick={() => setMode(m.id)}
                aria-pressed={mode === m.id}
              >
                <span className="mode-icon">{m.icon}</span>
                <div><strong>{m.title}</strong><span>{m.description}</span></div>
              </button>
            ))}
          </div>
          <div className="count-row">
            <span className="eyebrow">Length</span>
            {[3, 5, 8].map((n) => (
              <button key={n} type="button" className={`count-chip ${count === n ? 'is-active' : ''}`} onClick={() => setCount(n)}>{n} questions</button>
            ))}
          </div>
        </div>
      </section>

      {error && <div className="inline-alert"><TriangleAlert size={16} /><span>{error}</span></div>}

      <div className="practice-start-row">
        <p className="muted small">Questions come from your course material and a verified bank. No trick questions.</p>
        <button className="btn btn-primary btn-lg" onClick={() => void start()} disabled={starting || !subjectId}>
          <Play size={17} fill="currentColor" /> {starting ? 'Preparing…' : 'Start quiz'}
        </button>
      </div>
    </div>
  )
}
