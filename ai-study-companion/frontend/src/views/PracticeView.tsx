import { useEffect, useMemo, useState } from 'react'
import {
  ArrowLeft, BookOpen, CheckCircle2, ClipboardList, Crosshair, GitBranch, Layers, Play, Target, TriangleAlert,
} from 'lucide-react'
import { api } from '../api'
import type { Citation, DashboardData, QuestionPublic, SubjectSummary, ViewName } from '../types'
import { QuizRunner } from '../components/QuizRunner'
import { Flashcards } from '../components/Flashcards'
import { ConceptMap } from '../components/ConceptMap'
import { QUIZ_LENGTH_OPTIONS, usePreferences } from '../lib/preferences'

interface PracticeViewProps {
  studentId: string
  subjects: SubjectSummary[]
  onlineMode?: DashboardData['online_mode']
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onGo: (view: ViewName) => void
  onTeachMe: (conceptId: string) => void
  onTeachBack: (conceptId?: string) => void
  onOpenSubjects: () => void
  notify: (message: string) => void
}

type QuizMode = 'weakness' | 'diagnostic' | 'practice'
type PracticeTab = 'quizzes' | 'flashcards' | 'conceptmap'

const MODES: { id: QuizMode; title: string; description: string; icon: React.ReactNode }[] = [
  { id: 'weakness', title: 'Focus on weak spots', description: 'More questions from your weakest concepts.', icon: <Target size={18} /> },
  { id: 'diagnostic', title: 'Diagnostic check', description: 'Sample each topic to see what you know.', icon: <Crosshair size={18} /> },
  { id: 'practice', title: 'Mixed practice', description: 'A balanced mix across the subject.', icon: <BookOpen size={18} /> },
]

export function PracticeView({
  studentId, subjects, onlineMode, onOpenSource, onRefresh, onGo, onTeachMe, onTeachBack, onOpenSubjects, notify,
}: PracticeViewProps) {
  const active = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const [prefs] = usePreferences()
  const [tab, setTab] = useState<PracticeTab>('quizzes')
  const [phase, setPhase] = useState<'setup' | 'running'>('setup')
  const [subjectId, setSubjectId] = useState<string>(active[0]?.subject_id || '')
  const [mode, setMode] = useState<QuizMode>('weakness')
  const [count, setCount] = useState(() => prefs.quizLength)
  const quizLengths = useMemo(
    () => Array.from(new Set([...QUIZ_LENGTH_OPTIONS, count])).sort((a, b) => a - b),
    [count],
  )

  useEffect(() => {
    setCount(prefs.quizLength)
  }, [prefs.quizLength])
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [quiz, setQuiz] = useState<{ quizId: string; questions: QuestionPublic[] } | null>(null)
  const [quizProgress, setQuizProgress] = useState<{ answered: number; total: number; submitted: boolean } | null>(null)
  const [confirmLeave, setConfirmLeave] = useState(false)
  const selectedSubject = active.find((s) => s.subject_id === subjectId) || null
  const hasQuestionBank = (selectedSubject?.n_questions ?? 0) > 0
  const canGenerateQuestions = !!onlineMode?.live_llm
  const questionsReady = hasQuestionBank || canGenerateQuestions

  useEffect(() => {
    if (!active.some((s) => s.subject_id === subjectId)) {
      setSubjectId(active[0]?.subject_id || '')
    }
  }, [active, subjectId])

  const start = async () => {
    if (!subjectId) { notify('Choose a subject first.'); return }
    if (!questionsReady) {
      setError(`No practice questions are ready for ${selectedSubject?.name || 'this subject'} yet. Questions are generated from uploaded material when AI generation is available — try Flashcards or Concept Map for now.`)
      return
    }
    setStarting(true)
    setError(null)
    try {
      const res = await api.createQuiz({
        student_id: studentId, subject_id: subjectId, n_questions: count,
        types: ['mcq', 'short', 'numerical'], mode, difficulty: 'adaptive',
      })
      if (!res.questions.length) {
        const message = mode === 'diagnostic'
          ? 'No diagnostic questions are ready for this subject yet. Questions are generated from your course material when AI generation is available — wait a moment and try again, or use Flashcards.'
          : 'No practice questions are ready for this subject yet. Questions are generated from your uploaded material when AI generation is available — wait a moment and try again, or use Flashcards.'
        setError(message); return
      }
      setQuiz({ quizId: res.quiz_id, questions: res.questions })
      setQuizProgress(null)
      setConfirmLeave(false)
      setPhase('running')
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not create the quiz.'
      setError(message); notify(message)
    } finally {
      setStarting(false)
    }
  }

  const restart = () => {
    setPhase('setup'); setQuiz(null); setError(null)
    setQuizProgress(null); setConfirmLeave(false)
  }

  const requestLeave = () => {
    if (quizProgress?.submitted) restart()
    else setConfirmLeave(true)
  }

  if (phase === 'running' && quiz) {
    return (
      <div className="view practice-view">
        <header className="view-heading compact-heading">
          <div>
            <p className="kicker">Practice · Quiz</p>
            <h1>{MODES.find((m) => m.id === mode)?.title || 'Quiz'}</h1>
          </div>
          <button type="button" className="btn btn-quiet btn-sm" onClick={requestLeave}><ArrowLeft size={15} /> Leave quiz</button>
        </header>
        {confirmLeave && (
          <div className="leave-confirm" role="alert">
            <div>
              <strong>Leave this unfinished quiz?</strong>
              <p className="small">Your answers so far won&apos;t be saved or graded.</p>
            </div>
            <div className="leave-confirm-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setConfirmLeave(false)}>
                Keep working
              </button>
              <button type="button" className="btn btn-danger btn-sm" onClick={restart}>
                Leave and discard
              </button>
            </div>
          </div>
        )}
        <QuizRunner
          quizId={quiz.quizId}
          questions={quiz.questions}
          studentId={studentId}
          onOpenSource={onOpenSource}
          notify={notify}
          actionLabel="Start another quiz"
          onAction={restart}
          actionBusy={false}
          secondaryLabel="Back to Today"
          onSecondary={() => onGo('today')}
          onSubmitted={onRefresh}
          onProgressChange={setQuizProgress}
        />
      </div>
    )
  }

  return (
    <div className="view practice-view">
      <header className="view-heading">
        <div>
          <h1>Practice</h1>
          <p className="lede">Short quizzes, flashcards, and the concept map for your active subjects.</p>
        </div>
      </header>

      <div className="section-tabs" role="tablist" aria-label="Practice type">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'quizzes'}
          className={tab === 'quizzes' ? 'is-active' : ''}
          onClick={() => setTab('quizzes')}
        >
          <ClipboardList size={16} /> Quizzes
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'flashcards'}
          className={tab === 'flashcards' ? 'is-active' : ''}
          onClick={() => setTab('flashcards')}
        >
          <Layers size={16} /> Flashcards
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'conceptmap'}
          className={tab === 'conceptmap' ? 'is-active' : ''}
          onClick={() => setTab('conceptmap')}
        >
          <GitBranch size={16} /> Concept Map
        </button>
      </div>

      {tab === 'quizzes' && (
        active.length === 0 ? (
          <div className="empty-state">
            <div className="empty-icon"><ClipboardList size={22} /></div>
            <h3>No active subjects</h3>
            <p>Add a subject or reactivate a completed one to start a quiz.</p>
            <button type="button" className="btn btn-primary" onClick={onOpenSubjects}>Subjects &amp; Resources</button>
          </div>
        ) : (
          <>
            <section className="practice-setup-grid">
              <div className="practice-card">
                <span className="kicker">Subject</span>
                <h3>Choose a subject</h3>
                <div className="subject-pick-grid is-single">
                  {active.map((s) => (
                    <button
                      key={s.subject_id}
                      type="button"
                      className={`subject-pick ${subjectId === s.subject_id ? 'is-active' : ''}`}
                      style={{ ['--subject-color' as string]: s.color }}
                      onClick={() => setSubjectId(s.subject_id)}
                      aria-pressed={subjectId === s.subject_id}
                    >
                      <span className="subject-pick-check">{subjectId === s.subject_id ? <CheckCircle2 size={15} /> : null}</span>
                      <span className="subject-dot" />
                      <div>
                        <strong>{s.name}</strong>
                        <span>{s.n_concepts} concepts · {s.n_chunks} note{s.n_chunks === 1 ? '' : 's'} indexed</span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div className="practice-card">
                <span className="kicker">Format</span>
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
                  <span className="kicker">Length</span>
                  {quizLengths.map((n) => (
                    <button key={n} type="button" className={`count-chip ${count === n ? 'is-active' : ''}`} onClick={() => setCount(n)}>
                      {n} questions
                    </button>
                  ))}
                </div>
              </div>
            </section>

            {!questionsReady && selectedSubject && (
              <div className="quiz-guidance" role="status">
                <TriangleAlert size={16} />
                <span>
                  No practice questions are ready for {selectedSubject.name} yet. Questions are generated from
                  uploaded material when AI generation is available. Try Flashcards or Concept Map for now, or
                  check back after adding more notes.
                </span>
              </div>
            )}

            {error && <div className="inline-alert"><TriangleAlert size={16} /><span>{error}</span></div>}

            <div className="practice-start-row">
              <p className="muted small">Questions come from your course material and a verified question bank.</p>
              <button
                type="button"
                className="btn btn-primary btn-lg"
                onClick={() => void start()}
                disabled={starting || !subjectId || !questionsReady}
                title={questionsReady ? undefined : 'No practice questions are available for this subject yet'}
              >
                <Play size={17} fill="currentColor" /> {starting ? 'Preparing…' : 'Start quiz'}
              </button>
            </div>
          </>
        )
      )}

      {tab === 'flashcards' && (
        <Flashcards
          studentId={studentId}
          subjects={subjects}
          onOpenSource={onOpenSource}
          onOpenSubjects={onOpenSubjects}
        />
      )}

      {tab === 'conceptmap' && (
        <ConceptMap
          studentId={studentId}
          subjects={subjects}
          onTeachMe={onTeachMe}
          onTeachBack={onTeachBack}
          onOpenSubjects={onOpenSubjects}
          notify={notify}
        />
      )}
    </div>
  )
}
