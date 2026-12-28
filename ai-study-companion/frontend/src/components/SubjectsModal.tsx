import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Check, CheckCircle2, FileText, FileUp, Loader2, Pencil, Plus, RotateCcw, Search, Trash2, Upload, X,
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

type ConfirmTarget =
  | { kind: 'subject'; subject: SubjectSummary }
  | { kind: 'resource'; file: LibraryFile }

interface SubjectDraft {
  exam_date: string
  daily_minutes: string
  priority: string
}

function draftFromSubject(s: SubjectSummary): SubjectDraft {
  return {
    exam_date: s.exam_date || '',
    daily_minutes: String(s.daily_minutes || 45),
    priority: String(s.priority || 1),
  }
}

const ACCEPTED_EXTS = ['.pdf', '.pptx', '.mp4', '.png', '.jpg', '.jpeg']
const MAX_UPLOAD_MB = 25
const MAX_FILE_BYTES = MAX_UPLOAD_MB * 1024 * 1024
const MAX_BATCH_FILES = 10

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

function extOf(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i).toLowerCase() : ''
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function validateFiles(files: File[], existing: File[] = []): { valid: File[]; errors: string[] } {
  const valid: File[] = []
  const errors: string[] = []
  const room = Math.max(0, MAX_BATCH_FILES - existing.length)
  const names = new Set(existing.map((f) => f.name.toLowerCase()))
  for (const file of files) {
    if (valid.length >= room) {
      errors.push(`You can add up to ${MAX_BATCH_FILES} files at a time.`)
      break
    }
    if (!ACCEPTED_EXTS.includes(extOf(file.name))) {
      errors.push(`${file.name}: unsupported file type. Use PDF, PPTX, MP4, PNG, or JPG/JPEG.`)
      continue
    }
    if (file.size === 0) {
      errors.push(`${file.name} is empty.`)
      continue
    }
    if (file.size > MAX_FILE_BYTES) {
      errors.push(`${file.name} is ${formatSize(file.size)}; the limit is ${MAX_UPLOAD_MB} MB per file.`)
      continue
    }
    if (names.has(file.name.toLowerCase())) {
      errors.push(`${file.name}: another file with that name is already queued.`)
      continue
    }
    names.add(file.name.toLowerCase())
    valid.push(file)
  }
  return { valid, errors }
}

export function SubjectsModal({ open, studentId, onClose, onChanged, notify }: SubjectsModalProps) {
  const [subjects, setSubjects] = useState<SubjectSummary[]>([])
  const [library, setLibrary] = useState<LibraryFile[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [addName, setAddName] = useState('')
  const [addDate, setAddDate] = useState('')
  const [adding, setAdding] = useState(false)
  const [pendingFiles, setPendingFiles] = useState<File[]>([])
  const [pendingDrag, setPendingDrag] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [renameBusy, setRenameBusy] = useState(false)
  const [renameError, setRenameError] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<Record<string, SubjectDraft>>({})
  const dirtyFields = useRef<Record<string, Partial<Record<keyof SubjectDraft, boolean>>>>({})
  const [uploads, setUploads] = useState<Record<string, UploadState>>({})
  const [confirmTarget, setConfirmTarget] = useState<ConfirmTarget | null>(null)
  const [deleteResources, setDeleteResources] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [dragSubjectId, setDragSubjectId] = useState<string | null>(null)
  const [librarySearch, setLibrarySearch] = useState('')
  const [librarySubject, setLibrarySubject] = useState('all')
  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({})
  const newFileInput = useRef<HTMLInputElement | null>(null)

  const load = useCallback(async (showSpinner = true) => {
    if (showSpinner) setLoading(true)
    try {
      const [subs, files] = await Promise.all([api.getSubjects(studentId), api.getLibrary()])
      setSubjects(subs)
      setLibrary(files)
      setDrafts((prev) => {
        const next: Record<string, SubjectDraft> = {}
        subs.forEach((s) => {
          const base = draftFromSubject(s)
          const prevDraft = prev[s.subject_id]
          const dirty = dirtyFields.current[s.subject_id] || {}
          next[s.subject_id] = {
            exam_date: dirty.exam_date && prevDraft ? prevDraft.exam_date : base.exam_date,
            daily_minutes: dirty.daily_minutes && prevDraft ? prevDraft.daily_minutes : base.daily_minutes,
            priority: dirty.priority && prevDraft ? prevDraft.priority : base.priority,
          }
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
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (confirmTarget) {
        if (!deleting) setConfirmTarget(null)
      } else if (!deleting) {
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose, confirmTarget, deleting])

  // Reset transient add-form state each time the modal opens.
  useEffect(() => {
    if (!open) return
    setPendingFiles([])
    setPendingDrag(false)
    setError(null)
    setDragSubjectId(null)
    setLibrarySearch('')
    setLibrarySubject('all')
    setRenamingId(null)
    setRenameDraft('')
    setRenameError(null)
    setRenameBusy(false)
    dirtyFields.current = {}
  }, [open])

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

  const librarySubjects = useMemo(() => {
    const ids = Array.from(new Set(library.map((file) => file.subject_id)))
    return ids
      .map((id) => ({ id, name: subjectName(id) }))
      .sort((a, b) => a.name.localeCompare(b.name))
  }, [library, subjectName])

  const filteredLibrary = useMemo(() => {
    const query = librarySearch.trim().toLowerCase()
    return library.filter((file) => {
      if (librarySubject !== 'all' && file.subject_id !== librarySubject) return false
      if (query) {
        const haystack = `${file.source} ${file.title} ${subjectName(file.subject_id)}`.toLowerCase()
        if (!haystack.includes(query)) return false
      }
      return true
    })
  }, [library, librarySearch, librarySubject, subjectName])

  useEffect(() => {
    if (librarySubject !== 'all' && !library.some((file) => file.subject_id === librarySubject)) {
      setLibrarySubject('all')
    }
  }, [library, librarySubject])

  if (!open) return null

  const queuePendingFiles = (files: File[]) => {
    if (!files.length) return
    const { valid, errors } = validateFiles(files, pendingFiles)
    if (errors.length) notify(errors[0])
    if (valid.length) setPendingFiles((prev) => [...prev, ...valid])
  }

  const uploadFiles = async (subject: SubjectSummary, rawFiles: File[]) => {
    if (!rawFiles.length) return
    const { valid, errors } = validateFiles(rawFiles)
    if (errors.length) notify(errors[0])
    if (!valid.length) return
    const sid = subject.subject_id
    let done = 0
    let lastMessage = ''
    const failures: string[] = []
    for (let i = 0; i < valid.length; i++) {
      const file = valid[i]
      const prefix = valid.length > 1 ? `(${i + 1}/${valid.length}) ` : ''
      setUploads((prev) => ({
        ...prev,
        [sid]: { status: 'uploading', progress: 0.02, message: `${prefix}Uploading ${file.name}…` },
      }))
      try {
        const job = await api.ingestResource(file, sid)
        let current = job
        while (current.status !== 'done' && current.status !== 'error') {
          setUploads((prev) => ({
            ...prev,
            [sid]: {
              status: 'uploading',
              progress: Math.max(0.02, current.progress),
              message: `${prefix}${current.message || 'Indexing…'}`,
            },
          }))
          await sleep(900)
          current = await api.getIngestJob(job.job_id)
        }
        if (current.status === 'error') {
          failures.push(`${file.name}: ${current.message || 'Import failed.'}`)
          continue
        }
        done += 1
        lastMessage = current.message || `${file.name} indexed.`
        setUploads((prev) => ({
          ...prev,
          [sid]: { status: 'uploading', progress: 1, message: `${prefix}${lastMessage}` },
        }))
      } catch (err) {
        failures.push(`${file.name}: ${err instanceof Error ? err.message : 'Could not upload that file.'}`)
      }
    }

    if (done > 0) {
      const message = failures.length
        ? `${done} indexed, ${failures.length} failed. ${failures[0]}`
        : (valid.length > 1 ? `${done} files indexed. ${lastMessage}` : lastMessage)
      setUploads((prev) => ({
        ...prev,
        [sid]: { status: failures.length ? 'error' : 'done', progress: 1, message },
      }))
      await load(false)
      await onChanged()
    } else {
      setUploads((prev) => ({
        ...prev,
        [sid]: { status: 'error', progress: 1, message: failures[0] || 'Upload failed.' },
      }))
    }
    if (failures.length) notify(failures[0])
    else notify(valid.length > 1 ? `${done} files indexed.` : lastMessage, 'success')
  }

  const addCustom = async () => {
    const name = addName.trim()
    if (!name) { notify('Enter a subject name.'); return }
    const queued = pendingFiles
    setAdding(true)
    try {
      const payload: { name: string; exam_date?: string } = { name }
      if (addDate) payload.exam_date = addDate
      const knownIds = new Set(subjects.map((s) => s.subject_id))
      const subs = await api.addSubject(payload, studentId)
      setSubjects(subs)
      setAddName('')
      setAddDate('')
      setPendingFiles([])
      const added = subs.find((s) => s.name.trim().toLowerCase() === name.toLowerCase())
        || subs.find((s) => !knownIds.has(s.subject_id))
      await onChanged()
      await load(false)
      notify('Subject added.', 'success')
      if (added && queued.length > 0) {
        await uploadFiles(added, queued)
      }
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

  const updateDraft = (subject: SubjectSummary, field: keyof SubjectDraft, value: string) => {
    const sid = subject.subject_id
    dirtyFields.current[sid] = { ...(dirtyFields.current[sid] || {}), [field]: true }
    setDrafts((prev) => {
      const base = prev[sid] || draftFromSubject(subject)
      return { ...prev, [sid]: { ...base, [field]: value } }
    })
  }

  const startRename = (subject: SubjectSummary) => {
    setRenamingId(subject.subject_id)
    setRenameDraft(subject.name)
    setRenameError(null)
  }

  const cancelRename = () => {
    if (renameBusy) return
    setRenamingId(null)
    setRenameDraft('')
    setRenameError(null)
  }

  const saveRename = async (subject: SubjectSummary) => {
    if (renameBusy) return
    const trimmed = renameDraft.trim()
    if (!trimmed) {
      setRenameError('Subject name cannot be empty.')
      return
    }
    if (trimmed.length > 120) {
      setRenameError('Keep subject names under 120 characters.')
      return
    }
    if (trimmed === subject.name) {
      setRenamingId(null)
      setRenameDraft('')
      setRenameError(null)
      return
    }
    setRenameBusy(true)
    setRenameError(null)
    try {
      const subs = await api.renameSubject(subject.subject_id, trimmed, studentId)
      setSubjects(subs)
      setRenamingId(null)
      setRenameDraft('')
      await onChanged()
      await load(false)
      notify('Subject renamed.', 'success')
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not rename that subject.'
      setRenameError(message)
      notify(message)
    } finally {
      setRenameBusy(false)
    }
  }

  const saveSubjectSettings = async (subject: SubjectSummary) => {
    const sid = subject.subject_id
    const draft = drafts[sid] || draftFromSubject(subject)
    const mins = Number(draft.daily_minutes)
    const priority = Number(draft.priority)
    if (!Number.isFinite(mins) || mins < 5 || mins > 480) {
      notify('Daily study minutes must be between 5 and 480.')
      return
    }
    if (!Number.isFinite(priority) || priority < 0.1 || priority > 10) {
      notify('Priority must be between 0.1 and 10.')
      return
    }
    if (!draft.exam_date && dirtyFields.current[sid]?.exam_date) {
      notify('Choose an exam date first.')
      return
    }
    setBusyId(sid)
    try {
      const payload: {
        subject_id: string; exam_date?: string; priority: number; daily_minutes: number
      } = {
        subject_id: sid,
        priority,
        daily_minutes: Math.round(mins),
      }
      if (draft.exam_date) payload.exam_date = draft.exam_date
      await api.addSubject(payload, studentId)
      dirtyFields.current[sid] = {}
      await onChanged()
      await load(false)
      notify('Subject settings updated.', 'success')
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

  const askRemoveSubject = (subject: SubjectSummary) => {
    setDeleteResources(false)
    setConfirmTarget({ kind: 'subject', subject })
  }

  const askRemoveResource = (file: LibraryFile) => {
    setConfirmTarget({ kind: 'resource', file })
  }

  const closeConfirm = () => {
    if (!deleting) setConfirmTarget(null)
  }

  const confirmDelete = async () => {
    if (!confirmTarget) return
    setDeleting(true)
    try {
      if (confirmTarget.kind === 'subject') {
        const subject = confirmTarget.subject
        const subs = await api.removeSubject(subject.subject_id, studentId, deleteResources)
        setSubjects(subs)
        delete dirtyFields.current[subject.subject_id]
        notify(
          deleteResources
            ? `${subject.name} and its uploaded resources were deleted.`
            : `${subject.name} removed from your subjects.`,
          'success',
        )
      } else {
        const file = confirmTarget.file
        await api.deleteResource(file.subject_id, file.source)
        notify(`${file.source} deleted.`, 'success')
      }
      setConfirmTarget(null)
      await load(false)
      await onChanged()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not delete that.')
    } finally {
      setDeleting(false)
    }
  }

  const renderManageRow = (subject: SubjectSummary) => {
    const sid = subject.subject_id
    const completed = subject.status === 'completed'
    const upload = uploads[sid]
    const uploading = upload?.status === 'uploading'
    const busy = busyId === sid
    const draft = drafts[sid] || draftFromSubject(subject)
    const dirty = draft.exam_date !== (subject.exam_date || '')
      || draft.daily_minutes !== String(subject.daily_minutes || 45)
      || draft.priority !== String(subject.priority || 1)
    const canDrop = !completed && !busy && !uploading
    const isDragging = dragSubjectId === sid && canDrop
    return (
      <article
        key={sid}
        className={`manage-row ${completed ? 'is-completed' : ''} ${isDragging ? 'is-dragover' : ''}`}
        onDragOver={canDrop ? (e) => {
          e.preventDefault()
          if (dragSubjectId !== sid) setDragSubjectId(sid)
        } : undefined}
        onDragLeave={canDrop ? (e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setDragSubjectId((cur) => (cur === sid ? null : cur))
          }
        } : undefined}
        onDrop={canDrop ? (e) => {
          e.preventDefault()
          e.stopPropagation()
          setDragSubjectId(null)
          void uploadFiles(subject, Array.from(e.dataTransfer.files || []))
        } : undefined}
      >
        <div className="manage-main">
          <div className="manage-top">
            <span className="subject-dot" style={{ background: subject.color }} />
            {renamingId === sid ? (
              <span className="rename-inline">
                <input
                  className="rename-input"
                  value={renameDraft}
                  onChange={(e) => { setRenameDraft(e.target.value); setRenameError(null) }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') { e.preventDefault(); void saveRename(subject) }
                    else if (e.key === 'Escape') { e.preventDefault(); cancelRename() }
                  }}
                  disabled={renameBusy}
                  maxLength={120}
                  autoFocus
                  aria-label={`Rename ${subject.name}`}
                />
                <button
                  type="button"
                  className="icon-button"
                  onClick={() => void saveRename(subject)}
                  disabled={renameBusy}
                  aria-label="Save subject name"
                  title="Save (Enter)"
                >
                  {renameBusy ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
                </button>
                <button
                  type="button"
                  className="icon-button"
                  onClick={cancelRename}
                  disabled={renameBusy}
                  aria-label="Cancel rename"
                  title="Cancel (Esc)"
                >
                  <X size={15} />
                </button>
                {renameError && <span className="field-error rename-error" role="alert">{renameError}</span>}
              </span>
            ) : (
              <>
                <strong>{subject.name}</strong>
                <button
                  type="button"
                  className="icon-button rename-trigger"
                  onClick={() => startRename(subject)}
                  disabled={busy || uploading}
                  aria-label={`Rename ${subject.name}`}
                  title="Rename subject"
                >
                  <Pencil size={14} />
                </button>
              </>
            )}
            <span className={`status-badge ${completed ? 'is-completed' : 'is-active'}`}>
              {completed ? 'Completed' : 'Active'}
            </span>
          </div>
          <div className="manage-meta">
            <span>{subject.n_chunks} note{subject.n_chunks === 1 ? '' : 's'} indexed</span>
            <span>{subject.n_concepts} concept{subject.n_concepts === 1 ? '' : 's'}</span>
            {subject.exam_date && <span>Exam {shortDate(subject.exam_date)}</span>}
            <label>
              Exam date
              <input
                type="date"
                value={draft.exam_date}
                onChange={(e) => updateDraft(subject, 'exam_date', e.target.value)}
                disabled={busy}
                aria-label={`Exam date for ${subject.name}`}
              />
            </label>
            <label>
              Daily min
              <input
                type="number"
                min={5}
                max={480}
                step={5}
                value={draft.daily_minutes}
                onChange={(e) => updateDraft(subject, 'daily_minutes', e.target.value)}
                disabled={busy}
                aria-label={`Daily study minutes for ${subject.name}`}
              />
            </label>
            <label>
              Priority
              <input
                type="number"
                min={0.1}
                max={10}
                step={0.1}
                value={draft.priority}
                onChange={(e) => updateDraft(subject, 'priority', e.target.value)}
                disabled={busy}
                title="Higher priority is scheduled sooner (default 1)"
                aria-label={`Priority for ${subject.name}`}
              />
            </label>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void saveSubjectSettings(subject)}
              disabled={busy || !dirty}
            >
              Save changes
            </button>
            {isDragging && <span className="drop-hint">Drop files to upload</span>}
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
                ref={(el) => { fileInputs.current[sid] = el }}
                type="file"
                hidden
                multiple
                accept={ACCEPTED_EXTS.join(',')}
                onChange={(e) => {
                  const files = Array.from(e.target.files || [])
                  e.target.value = ''
                  void uploadFiles(subject, files)
                }}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => fileInputs.current[sid]?.click()}
                disabled={busy || uploading}
                title="Upload files, or drop them directly on this subject card"
              >
                {uploading ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                {uploading ? 'Indexing…' : 'Upload resource'}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void setStatus(subject, 'completed')}
                disabled={busy || uploading}
              >
                <CheckCircle2 size={14} /> Mark complete
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void setStatus(subject, 'active')}
              disabled={busy}
            >
              <RotateCcw size={14} /> Reactivate
            </button>
          )}
          <button
            type="button"
            className="icon-button danger"
            onClick={() => askRemoveSubject(subject)}
            disabled={busy || uploading}
            aria-label={`Delete ${subject.name}`}
            title="Delete subject"
          >
            <Trash2 size={16} />
          </button>
        </div>
      </article>
    )
  }

  return (
    <>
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

              <div
                className={`upload-dropzone ${pendingDrag ? 'is-dragging' : ''}`}
                onDragOver={(e) => { e.preventDefault(); if (!adding) setPendingDrag(true) }}
                onDragLeave={(e) => {
                  if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPendingDrag(false)
                }}
                onDrop={(e) => {
                  e.preventDefault()
                  setPendingDrag(false)
                  if (!adding) queuePendingFiles(Array.from(e.dataTransfer.files || []))
                }}
              >
                <FileUp size={20} />
                <div>
                  <strong>Drop resources here</strong>
                  <span>
                    PDF, PPTX, MP4, PNG, JPG/JPEG. Up to {MAX_BATCH_FILES} files, {MAX_UPLOAD_MB} MB each.
                    They upload after the subject is added.
                  </span>
                </div>
                <input
                  ref={newFileInput}
                  type="file"
                  hidden
                  multiple
                  accept={ACCEPTED_EXTS.join(',')}
                  onChange={(e) => {
                    const files = Array.from(e.target.files || [])
                    e.target.value = ''
                    queuePendingFiles(files)
                  }}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => newFileInput.current?.click()}
                  disabled={adding}
                >
                  Choose files
                </button>
              </div>
              {pendingFiles.length > 0 && (
                <div className="pending-files">
                  <div className="pending-files-head">
                    <span>{pendingFiles.length} file{pendingFiles.length === 1 ? '' : 's'} queued</span>
                    <span className="muted small">Uploads automatically after the subject is added.</span>
                  </div>
                  {pendingFiles.map((file, index) => (
                    <div key={`${file.name}-${file.size}-${index}`} className="pending-file-row">
                      <FileText size={14} />
                      <span className="pending-file-name">{file.name}</span>
                      <span className="muted small">{formatSize(file.size)}</span>
                      <button
                        type="button"
                        className="icon-button danger"
                        onClick={() => setPendingFiles((prev) => prev.filter((_, i) => i !== index))}
                        disabled={adding}
                        aria-label={`Remove ${file.name}`}
                      >
                        <X size={14} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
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
                <span className="muted small">
                  {filteredLibrary.length === library.length
                    ? `${library.length} file${library.length === 1 ? '' : 's'}`
                    : `${filteredLibrary.length} of ${library.length} files`}
                </span>
              </div>
              {library.length > 0 && (
                <div className="picker-controls library-filters">
                  <label className="field compact-field picker-search-field">
                    <span>Search files</span>
                    <div className="search-input-wrap">
                      <Search size={15} />
                      <input
                        type="search"
                        value={librarySearch}
                        onChange={(e) => setLibrarySearch(e.target.value)}
                        placeholder="Search by file, title, or subject"
                      />
                    </div>
                  </label>
                  <label className="field compact-field">
                    <span>Subject</span>
                    <select value={librarySubject} onChange={(e) => setLibrarySubject(e.target.value)}>
                      <option value="all">All subjects</option>
                      {librarySubjects.map((s) => (
                        <option key={s.id} value={s.id}>{s.name}</option>
                      ))}
                    </select>
                  </label>
                </div>
              )}
              <div className="library-list">
                {library.length === 0 && <div className="library-empty">No resources uploaded yet. Upload notes under a subject to see them here.</div>}
                {library.length > 0 && filteredLibrary.length === 0 && (
                  <div className="library-empty">No files match your search or subject filter.</div>
                )}
                {filteredLibrary.map((file) => (
                  <div key={`${file.subject_id}:${file.source}`} className="library-row">
                    <div className="library-main">
                      <FileText size={15} />
                      <strong>{file.source}</strong>
                      <span>{file.title}</span>
                    </div>
                    <div className="library-side">
                      <span>{subjectName(file.subject_id)}</span>
                      <span>· {file.type}</span>
                      <span>· {file.n_chunks} note{file.n_chunks === 1 ? '' : 's'}</span>
                      <button
                        type="button"
                        className="icon-button danger library-delete"
                        onClick={() => askRemoveResource(file)}
                        aria-label={`Delete ${file.source}`}
                        title="Delete resource"
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      </div>

      {confirmTarget && (
        <div className="confirm-overlay" role="presentation" onMouseDown={closeConfirm}>
          <div
            className="confirm-dialog"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="confirm-delete-title"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <h3 id="confirm-delete-title">
              {confirmTarget.kind === 'subject'
                ? `Delete ${confirmTarget.subject.name}?`
                : `Delete ${confirmTarget.file.source}?`}
            </h3>
            {confirmTarget.kind === 'subject' ? (
              <>
                <p className="muted small">
                  This removes the subject from your list. Progress history is kept unless you also remove its resources.
                </p>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={deleteResources}
                    onChange={(e) => setDeleteResources(e.target.checked)}
                    disabled={deleting}
                  />
                  <span>Also delete uploaded files and indexed notes for this subject</span>
                </label>
              </>
            ) : (
              <p className="muted small">
                This removes the uploaded file, its indexed notes, and concepts that no other resource uses.
              </p>
            )}
            <div className="form-actions confirm-actions">
              <button type="button" className="btn btn-ghost" onClick={closeConfirm} disabled={deleting}>
                Cancel
              </button>
              <button type="button" className="btn btn-danger" onClick={() => void confirmDelete()} disabled={deleting}>
                {deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
                {deleting ? 'Deleting…' : confirmTarget.kind === 'subject' ? 'Delete subject' : 'Delete file'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
