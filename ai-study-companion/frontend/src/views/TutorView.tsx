import { useEffect, useState } from 'react'
import { GraduationCap, MessageCircle, MessageCircleQuestion } from 'lucide-react'
import type { Citation, SubjectSummary } from '../types'
import { AskTutor } from '../components/AskTutor'
import { TeachMeRunner } from '../components/TeachMeRunner'
import { TeachBackRunner } from '../components/TeachBackRunner'
import { stopSpeaking } from '../utils/speech'

export interface TutorIntent {
  mode: 'ask' | 'teach' | 'teachback'
  conceptId?: string
  subjectId?: string
  nonce: number
}

type TutorMode = 'ask' | 'teach' | 'teachback'

interface TutorViewProps {
  studentId: string
  subjects: SubjectSummary[]
  intent?: TutorIntent | null
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onGoToday: () => void
  notify: (message: string) => void
}

const MODES: { id: TutorMode; label: string; icon: React.ReactNode }[] = [
  { id: 'ask', label: 'Ask', icon: <MessageCircle size={16} /> },
  { id: 'teach', label: 'Teach Me', icon: <GraduationCap size={16} /> },
  { id: 'teachback', label: 'Teach It Back', icon: <MessageCircleQuestion size={16} /> },
]

export function TutorView({
  studentId, subjects, intent, onOpenSource, onRefresh, onGoToday, notify,
}: TutorViewProps) {
  const [mode, setMode] = useState<TutorMode>(intent?.mode || 'ask')

  useEffect(() => {
    if (intent?.mode) setMode(intent.mode)
  }, [intent?.nonce])

  // Switching between Ask / Teach Me / Teach It Back stops any read-aloud audio.
  useEffect(() => {
    stopSpeaking()
  }, [mode])

  const teachIntent = intent?.mode === 'teach'
    ? { conceptId: intent.conceptId, subjectId: intent.subjectId, nonce: intent.nonce }
    : null
  const teachBackKey = intent?.mode === 'teachback' ? intent.nonce : 0
  const teachBackSeed = intent?.mode === 'teachback' ? intent.conceptId : undefined

  return (
    <div className="view tutor-view">
      <header className="view-heading compact-heading">
        <div>
          <h1>Tutor</h1>
          <p className="lede">Ask your course material, follow a guided session, or explain a concept in your own words.</p>
        </div>
        <div className="segmented-control" role="tablist" aria-label="Tutor mode">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              role="tab"
              aria-selected={mode === m.id}
              className={mode === m.id ? 'is-active' : ''}
              onClick={() => setMode(m.id)}
            >
              {m.icon}
              {m.label}
            </button>
          ))}
        </div>
      </header>

      <div className={`tab-pane tutor-pane ${mode === 'ask' ? '' : 'is-hidden'}`}>
        <AskTutor
          studentId={studentId}
          subjects={subjects}
          initialSubjectId={intent?.mode === 'ask' ? intent.subjectId || null : null}
          onOpenSource={onOpenSource}
          onRefresh={onRefresh}
          notify={notify}
        />
      </div>

      <div className={`tab-pane tutor-pane ${mode === 'teach' ? '' : 'is-hidden'}`}>
        <TeachMeRunner
          studentId={studentId}
          subjects={subjects}
          intent={teachIntent}
          onOpenSource={onOpenSource}
          onRefresh={onRefresh}
          onGoToday={onGoToday}
          notify={notify}
        />
      </div>

      <div className={`tab-pane tutor-pane ${mode === 'teachback' ? '' : 'is-hidden'}`}>
        <TeachBackRunner
          key={teachBackKey}
          studentId={studentId}
          subjects={subjects}
          initialConceptId={teachBackSeed}
          onOpenSource={onOpenSource}
          onRefresh={onRefresh}
          notify={notify}
        />
      </div>
    </div>
  )
}
