import { useEffect, useState } from 'react'
import { BookOpen, CalendarClock, CheckCircle2, X } from 'lucide-react'
import { api } from '../api'
import type { BacklogItem } from '../types'

interface BacklogDrawerProps {
  open: boolean
  items: BacklogItem[]
  onClose: () => void
  onResolved: (item: BacklogItem) => void | Promise<void>
  onRevisit?: (item: BacklogItem) => void
  onError?: (message: string) => void
}

const activityLabels: Record<string, string> = {
  quiz: 'Quiz',
  teach_back: 'Teach It Back',
  lesson: 'Lesson',
  learn: 'Lesson',
  review: 'Review',
  prereq: 'Prerequisite boost',
}

export function BacklogDrawer({ open, items, onClose, onResolved, onRevisit, onError }: BacklogDrawerProps) {
  const [busyId, setBusyId] = useState<number | null>(null)

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const resolve = async (item: BacklogItem) => {
    setBusyId(item.id)
    try {
      const done = await api.resolveBacklog(item.id)
      await onResolved(done)
    } catch (err) {
      onError?.(err instanceof Error ? err.message : 'Could not clear that item.')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="drawer-backdrop" onMouseDown={onClose}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="Backlog" onMouseDown={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <div>
            <h2>Backlog <span className="count-pill">{items.length}</span></h2>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close backlog"><X size={19} /></button>
        </header>

        <p className="drawer-note">
          Skipping a step moves it here. Mark an item cleared after you revisit it.
        </p>

        <div className="drawer-list">
          {items.length === 0 && (
            <div className="empty-state">
              <div className="empty-icon"><CheckCircle2 size={24} /></div>
              <h3>Backlog is clear</h3>
              <p>Nothing is waiting.</p>
            </div>
          )}
          {items.map((item) => (
            <article key={item.id} className="backlog-card" style={{ ['--subject-color' as string]: item.color }}>
              <div className="backlog-card-top">
                <span className="subject-dot" />
                <span className="backlog-subject">{item.subject_name || 'Study'}</span>
                <span className="backlog-type">{activityLabels[item.activity_type] || item.activity_type.replace('_', ' ')}</span>
              </div>
              <h3>{item.title}</h3>
              {item.concept_name && <p className="backlog-concept">{item.concept_name}</p>}
              {item.reason && <p className="backlog-reason">{item.reason}</p>}
              <div className="backlog-card-foot">
                <span className="muted small"><CalendarClock size={13} /> Waiting for a review slot</span>
                <div className="backlog-card-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={busyId === item.id || !onRevisit}
                    onClick={() => onRevisit?.(item)}
                  >
                    <BookOpen size={14} /> Revisit
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={busyId === item.id}
                    onClick={() => resolve(item)}
                  >
                    <CheckCircle2 size={15} />
                    {busyId === item.id ? 'Clearing…' : 'Mark cleared'}
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </aside>
    </div>
  )
}
