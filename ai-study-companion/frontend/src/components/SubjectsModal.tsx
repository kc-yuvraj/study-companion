import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  CheckCircle2, FileText, Loader2, Plus, RotateCcw, Trash2, Upload, X,
} from 'lucide-react'
import { api } from '../api'
import type { LibraryFile, SubjectSummary } from '../types'
import { ProgressBar } from './Bits'
import { shortDate } from '../lib/format'

interface SubjectsModalProps {
  open: boolean
  studentId: string
  onClose: () => void
  onChanged: () => void | Promise<void>
  notify: (message: string, tone?: 'info' | 'success') => void
}

interface UploadState {
  status: 'uploading' | 'done' | 'error'
  progress: number
  message: string
}

const ACCEPTED_EXTS = ['.pdf', '.pptx', '.mp4', '.png', '.jpg', '.jpeg']

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

function extOf(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i).toLowerCase() : ''
}

export function SubjectsModal({ open, studentId, onClose, onChanged, notify }: SubjectsModalProps) {
  const [subjects, setSubjects] = useState<SubjectSummary[]>([])
  const [library, setLibrary] = useState<LibraryFile[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [addName, setAddName] = useState('')
  const [addDate, setAddDate] = useState('')
  const [adding, setAdding] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [dates, setDates] = useState<Record<string, string>>({})
  const [uploads, setUploads] = useState<Record<string, UploadState>>({})
  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({})

  const load = useCallback(async (showSpinner = true) => {
    if (showSpinner) setLoading(true)
    try {
      const [subs, files] = await Promise.all([api.getSubjects(studentId), api.getLibrary()])
      setSubjects(subs)
      setLibrary(files)
      setDates((prev) => {
        const next: Record<string, string> = {}
        subs.forEach((s) => {
          next[s.subject_id] = s.exam_date || prev[s.subject_id] || ''
        })
        return next
      })
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load subjects and resources.')
    } finally {
      if (showSpinner) setLoading(false)
    }
  }, [studentId])

  useEffect(() => {
    if (!open) return
    void load(true)
  }, [open, load])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const enrolled = useMemo(() => subjects.filter((s) => s.enrolled), [subjects])
  const activeRows = useMemo(
    () => enrolled.filter((s) => (s.status ?? 'active') === 'active'),
    [enrolled],
  )
  const completedRows = useMemo(
    () => enrolled.filter((s) => s.status === 'completed'),
    [enrolled],
  )
  const available = useMemo(() => subjects.filter((s) => !s.enrolled), [subjects])
  const subjectName = useCallback((id: string) => (
    subjects.find((s) => s.subject_id === id)?.name || id.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
  ), [subjects])

  if (!open) return null

  const addCustom = async () => {
    const name = addName.trim()
    if (!name) { notify('Enter a subject name.'); return }
    setAdding(true)
    try {
      const payload: { name: string; exam_date?: string } = { name }
      if (addDate) payload.exam_date = addDate
      const subs = await api.addSubject(payload, studentId)
      setSubjects(subs)
      setAddName('')
      setAddDate('')
      await onChanged()
      await load(false)
      notify('Subject added.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not add that subject.')
    } finally {
      setAdding(false)
    }
  }

  const addCatalog = async (subjectId: string) => {
    setBusyId(subjectId)
    try {
      const subs = await api.addSubject({ subject_id: subjectId }, studentId)
      setSubjects(subs)
      await onChanged()
      await load(false)
      notify('Subject added.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not add that subject.')
    } finally {
      setBusyId(null)
    }
  }

  const saveDate = async (subject: SubjectSummary) => {
    const value = dates[subject.subject_id]
    if (!value) { notify('Choose an exam date first.'); return }
    setBusyId(subject.subject_id)
    try {
      await api.addSubject({
        subject_id: subject.subject_id,
        exam_date: value,
        priority: subject.priority || 1,
        daily_minutes: subject.daily_minutes || 45,
      }, studentId)
      await onChanged()
      await load(false)
      notify('Exam date updated.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not update that subject.')
    } finally {
      setBusyId(null)
    }
  }

  const setStatus = async (subject: SubjectSummary, status: 'active' | 'completed') => {
    setBusyId(subject.subject_id)
    try {
      const subs = await api.updateSubjectStatus(subject.subject_id, status, studentId)
      setSubjects(subs)
      await onChanged()
      notify(
        status === 'completed'
          ? 'Marked completed. Progress is kept and it is hidden from Today and the schedule.'
          : 'Subject reactivated.',
        'success',
      )
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not update the subject.')
    } finally {
      setBusyId(null)
    }
  }

  const removeSubject = async (subject: SubjectSummary) => {
    if (!window.confirm(`Remove ${subject.name} from your subject list?`)) return
    setBusyId(subject.subject_id)
    try {
      const subs = await api.removeSubject(subject.subject_id, studentId)
      setSubjects(subs)
      await onChanged()
      await load(false)
      notify('Subject removed.', 'success')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not remove that subject.')
    } finally {
      setBusyId(null)
    }
  }

  const handleUpload = async (subject: SubjectSummary, file: File | null) => {
    if (!file) return
    const ext = extOf(file.name)
    if (!ACCEPTED_EXTS.includes(ext)) {
      notify('Use a PDF, PPTX, MP4, PNG, or JPG/JPEG file.')
      return
    }
    const sid = subject.subject_id
    setUploads((prev) => ({ ...prev, [sid]: { status: 'uploading', progress: 0.02, message: `Uploading ${file.name}…` } }))
    try {
      const job = await api.ingestResource(file, sid)
      let current = job
      while (current.status !== 'done' && current.status !== 'error') {
        setUploads((prev) => ({
          ...prev,
          [sid]: { status: 'uploading', progress: current.progress, message: current.message || 'Indexing…' },
        }))
        await sleep(900)
        current = await api.getIngestJob(job.job_id)
      }
      if (current.status === 'error') {
        setUploads((prev) => ({
          ...prev,
          [sid]: { status: 'error', progress: 1, message: current.message || 'Import failed.' },
        }))
        notify(current.message || 'Could not index that file.')
        return
      }
      setUploads((prev) => ({
        ...prev,
        [sid]: { status: 'done', progress: 1, message: current.message || `${file.name} indexed.` },
      }))
      await load(false)
      await onChanged()
      notify(current.message || `${file.name} indexed.`, 'success')
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not upload that file.'
      setUploads((prev) => ({ ...prev, [sid]: { status: 'error', progress: 1, message } }))
      notify(message)
    }
  }

  const renderManageRow = (subject: SubjectSummary) => {
    const completed = subject.status === 'completed'
    const upload = uploads[subject.subject_id]
    const busy = busyId === subject.subject_id
    return (
      <article key={subject.subject_id} className={`manage-row ${completed ? 'is-completed' : ''}`}>
        <div className="manage-main">
          <div className="manage-top">
            <span className="subject-dot" style={{ background: subject.color }} />
            <strong>{subject.name}</strong>
            <span className={`status-badge ${completed ? 'is-completed' : 'is-active'}`}>
              {completed ? 'Completed' : 'Active'}
            </span>
          </div>
          <div className="manage-meta">
            <span>{subject.n_chunks} indexed chunk{subject.n_chunks === 1 ? '' : 's'}</span>
            <span>{subject.n_concepts} concept{subject.n_concepts === 1 ? '' : 's'}</span>
            {subject.exam_date && <span>Exam {shortDate(subject.exam_date)}</span>}
            <label>
              Exam date
              <input
                type="date"
                value={dates[subject.subject_id] || ''}
                onChange={(e) => setDates((prev) => ({ ...prev, [subject.subject_id]: e.target.value }))}
                disabled={busy}
                aria-label={`Exam date for ${subject.name}`}
              />
            </label>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void saveDate(subject)}
              disabled={busy || (dates[subject.subject_id] || '') === (subject.exam_date || '')}
            >
              Save date
            </button>
          </div>
          {upload && (
            <div className={`upload-progress is-${upload.status}`}>
              <ProgressBar value={upload.progress} thin />
              <span>{upload.message}</span>
            </div>
          )}
        </div>
        <div className="manage-actions">
          {!completed ? (
            <>
              <input
                ref={(el) => { fileInputs.current[subject.subject_id] = el }}
                type="file"
                hidden
                accept={ACCEPTED_EXTS.join(',')}
                onChange={(e) => {
                  const file = e.target.files?.[0] || null
                  e.target.value = ''
                  void handleUpload(subject, file)
                }}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => fileInputs.current[subject.subject_id]?.click()}
                disabled={busy || upload?.status === 'uploading'}
              >
                {upload?.status === 'uploading' ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                {upload?.status === 'uploading' ? 'Indexing…' : 'Upload resource'}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void setStatus(subject, 'completed')}
                disabled={busy || upload?.status === 'uploading'}
              >
                <CheckCircle2 size={14} /> Mark complete
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void setStatus(subject, 'active')}
                disabled={busy}
              >
                <RotateCcw size={14} /> Reactivate
              </button>
              <button
                type="button"
                className="icon-button danger"
                onClick={() => void removeSubject(subject)}
                disabled={busy}
                aria-label={`Remove ${subject.name}`}
                title="Remove subject"
              >
                <Trash2 size={16} />
              </button>
            </>
          )}
        </div>
      </article>
    )
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <div
        className="subjects-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Subjects and resources"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <header className="modal-head">
          <div>
            <p className="kicker">Subjects &amp; Resources</p>
            <h2>Manage what you are studying</h2>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close subjects and resources">
            <X size={19} />
          </button>
        </header>

        <div className="modal-body">
          {error && <div className="inline-alert"><span>{error}</span></div>}

          <section className="modal-section">
            <div className="modal-section-head">
              <h3>Add a subject</h3>
              <span className="muted small">Use any name, or pick one from the built-in library below.</span>
            </div>
            <div className="form-grid">
              <label className="field">
                <span>Subject name</span>
                <input
                  value={addName}
                  onChange={(e) => setAddName(e.target.value)}
                  placeholder="e.g. Organic Chemistry"
                  onKeyDown={(e) => { if (e.key === 'Enter') void addCustom() }}
                  disabled={adding}
                />
              </label>
              <label className="field is-narrow">
                <span>Exam date <em>optional</em></span>
                <input type="date" value={addDate} onChange={(e) => setAddDate(e.target.value)} disabled={adding} />
              </label>
              <button type="button" className="btn btn-primary" onClick={() => void addCustom()} disabled={adding}>
                {adding ? <Loader2 size={15} className="spin" /> : <Plus size={15} />} Add subject
              </button>
            </div>
          </section>

          <section className="modal-section">
            <div className="modal-section-head">
              <h3>Your subjects</h3>
              {loading && <span className="muted small"><Loader2 size={13} className="spin" /> Loading…</span>}
            </div>
            {enrolled.length === 0 && !loading && (
              <p className="muted small">No subjects yet. Add one above to start building your schedule.</p>
            )}
            <div className="subject-manage-list">
              {activeRows.map(renderManageRow)}
              {completedRows.map(renderManageRow)}
            </div>
          </section>

          {available.length > 0 && (
            <section className="modal-section">
              <div className="modal-section-head">
                <h3>Available subjects</h3>
                <span className="muted small">Already have notes indexed.</span>
              </div>
              <div className="available-grid">
                {available.map((s) => (
                  <button
                    key={s.subject_id}
                    type="button"
                    className="available-chip"
                    onClick={() => void addCatalog(s.subject_id)}
                    disabled={busyId === s.subject_id}
                  >
                    <span className="subject-dot" style={{ background: s.color }} />
                    {s.name}
                    <Plus size={14} />
                  </button>
                ))}
              </div>
            </section>
          )}

          <section className="modal-section">
            <div className="modal-section-head">
              <h3>Indexed files</h3>
              <span className="muted small">{library.length} file{library.length === 1 ? '' : 's'}</span>
            </div>
            <div className="library-list">
              {library.length === 0 && <div className="library-empty">No resources uploaded yet. Upload notes under a subject to see them here.</div>}
              {library.map((file) => (
                <div key={`${file.subject_id}:${file.source}`} className="library-row">
                  <div className="library-main">
                    <FileText size={15} />
                    <strong>{file.source}</strong>
                    <span>{file.title}</span>
                  </div>
                  <div className="library-side">
                    <span>{subjectName(file.subject_id)}</span>
                    <span>· {file.type}</span>
                    <span>· {file.n_chunks} chunk{file.n_chunks === 1 ? '' : 's'}</span>
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
