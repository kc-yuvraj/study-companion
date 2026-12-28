import { useEffect, useMemo, useState } from 'react'
import { BookOpen, CheckCircle2, FolderOpen, Loader2, X } from 'lucide-react'
import { api } from '../api'
import type { SubjectSummary } from '../types'

interface ProfilePanelProps {
  open: boolean
  studentId: string
  studentName: string
  subjects: SubjectSummary[]
  onClose: () => void
  onOpenSubjects: () => void
  onUpdated: () => void | Promise<void>
  notify: (message: string, tone?: 'info' | 'success') => void
}

export function ProfilePanel({
  open, studentId, studentName, subjects, onClose, onOpenSubjects, onUpdated, notify,
}: ProfilePanelProps) {
  const [draft, setDraft] = useState(studentName)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      setDraft(studentName)
      setError(null)
    }
  }, [open, studentName])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const activeSubjects = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const masteredCount = useMemo(
    () => activeSubjects.reduce((sum, s) => sum + (s.n_mastered || 0), 0),
    [activeSubjects],
  )

  if (!open) return null

  const trimmed = draft.trim()
  const canSave = trimmed.length > 0 && trimmed !== studentName.trim() && !saving

  const saveName = async () => {
    if (!trimmed) { setError('Display name cannot be empty.'); return }
    if (!canSave) return
    setSaving(true)
    setError(null)
    try {
      await api.updateStudent(studentId, { name: trimmed })
      await onUpdated()
      notify('Profile updated.', 'success')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update your profile.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <div className="profile-backdrop" onMouseDown={onClose} />
      <aside className="profile-popover" role="dialog" aria-label="Profile" onMouseDown={(e) => e.stopPropagation()}>
        <header className="profile-head">
          <div>
            <span className="kicker">Profile</span>
            <h3>{studentName}</h3>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close profile">
            <X size={17} />
          </button>
        </header>

        <div className="profile-stats">
          <div className="profile-stat">
            <BookOpen size={16} />
            <strong>{activeSubjects.length}</strong>
            <span>Active subject{activeSubjects.length === 1 ? '' : 's'}</span>
          </div>
          <div className="profile-stat">
            <CheckCircle2 size={16} />
            <strong>{masteredCount}</strong>
            <span>Mastered concept{masteredCount === 1 ? '' : 's'}</span>
          </div>
        </div>

        <form
          className="profile-form"
          onSubmit={(e) => { e.preventDefault(); void saveName() }}
        >
          <label className="field">
            <span>Display name</span>
            <input
              value={draft}
              onChange={(e) => { setDraft(e.target.value); setError(null) }}
              placeholder="Your name"
              maxLength={80}
              disabled={saving}
            />
          </label>
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="profile-form-actions">
            <button type="submit" className="btn btn-primary btn-sm" disabled={!canSave}>
              {saving ? <Loader2 size={14} className="spin" /> : null}
              {saving ? 'Saving…' : 'Save name'}
            </button>
          </div>
        </form>

        <button
          type="button"
          className="side-button profile-subjects-link"
          onClick={onOpenSubjects}
        >
          <FolderOpen size={18} />
          <span>
            Subjects &amp; Resources
            <small>Manage subjects, upload files, rename subjects</small>
          </span>
        </button>
      </aside>
    </>
  )
}
