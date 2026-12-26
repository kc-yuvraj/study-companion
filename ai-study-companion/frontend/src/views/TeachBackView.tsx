import { MessageCircleQuestion, Sparkles } from 'lucide-react'
import { TeachBackRunner } from '../components/TeachBackRunner'
import type { Citation, SubjectSummary } from '../types'

export interface TeachBackIntent {
  conceptId?: string
  nonce: number
}

interface TeachBackViewProps {
  studentId: string
  subjects: SubjectSummary[]
  intent?: TeachBackIntent | null
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  notify: (message: string) => void
}

export function TeachBackView({ studentId, subjects, intent, onOpenSource, onRefresh, notify }: TeachBackViewProps) {
  const initialConceptId = intent?.conceptId || null
  return (
    <div className="view teachback-view">
      <header className="view-heading teachback-view-heading">
        <div>
          <p className="eyebrow"><MessageCircleQuestion size={14} /> Teach It Back</p>
          <h1>Explain it like a teacher.</h1>
          <p className="lede">
            Understanding feels obvious when you read. Explaining it closed-book shows what actually stuck.
          </p>
        </div>
        <div className="teachback-steps">
          <span><strong>1</strong> Explain</span>
          <span><strong>2</strong> See strengths &amp; gaps</span>
          <span><strong>3</strong> One follow-up</span>
        </div>
      </header>

      <div className="teachback-note">
        <Sparkles size={15} />
        <span>You’ll get multiple strengths and gaps when they exist, plus exactly <strong>one</strong> follow-up question. Then compare your version with the original source.</span>
      </div>

      <TeachBackRunner
        key={intent?.nonce ?? 0}
        studentId={studentId}
        subjects={subjects}
        initialConceptId={initialConceptId}
        onOpenSource={onOpenSource}
        onRefresh={onRefresh}
        notify={notify}
      />
    </div>
  )
}
