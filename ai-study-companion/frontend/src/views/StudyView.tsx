import { useEffect, useState } from 'react'
import { GraduationCap, MessageCircle, Sparkles } from 'lucide-react'
import type { Citation, SubjectSummary, ViewName } from '../types'
import { AskTutor } from '../components/AskTutor'
import { TeachMeRunner, type TeachIntent } from '../components/TeachMeRunner'

interface StudyViewProps {
  studentId: string
  subjects: SubjectSummary[]
  intent?: TeachIntent | null
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onGo: (view: ViewName) => void
  notify: (message: string) => void
}

export function StudyView({ studentId, subjects, intent, onOpenSource, onRefresh, onGo, notify }: StudyViewProps) {
  const [tab, setTab] = useState<'ask' | 'teach'>(intent ? 'teach' : 'ask')

  useEffect(() => {
    if (intent) setTab('teach')
  }, [intent?.nonce])

  return (
    <div className="view study-view">
      <header className="view-heading study-heading">
        <div>
          <p className="eyebrow"><Sparkles size={14} /> Study</p>
          <h1>Learn from your course.</h1>
          <p className="lede">Ask a grounded question, or let the tutor turn a subject into a guided path.</p>
        </div>
        <div className="segmented-control" role="tablist" aria-label="Study mode">
          <button
            role="tab" aria-selected={tab === 'ask'}
            className={tab === 'ask' ? 'is-active' : ''}
            onClick={() => setTab('ask')}
          >
            <MessageCircle size={16} /> Ask the tutor
          </button>
          <button
            role="tab" aria-selected={tab === 'teach'}
            className={tab === 'teach' ? 'is-active' : ''}
            onClick={() => setTab('teach')}
          >
            <GraduationCap size={17} /> Teach Me
          </button>
        </div>
      </header>

      <div className={tab === 'ask' ? 'study-pane is-visible' : 'study-pane is-hidden'}>
        <AskTutor
          studentId={studentId}
          subjects={subjects}
          initialSubjectId={intent?.subjectId || null}
          onOpenSource={onOpenSource}
          onRefresh={onRefresh}
          notify={notify}
        />
      </div>
      <div className={tab === 'teach' ? 'study-pane is-visible' : 'study-pane is-hidden'}>
        <TeachMeRunner
          studentId={studentId}
          subjects={subjects}
          intent={intent}
          onOpenSource={onOpenSource}
          onRefresh={onRefresh}
          onGoToday={() => onGo('today')}
          notify={notify}
        />
      </div>
    </div>
  )
}
