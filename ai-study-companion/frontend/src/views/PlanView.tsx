import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight, BookOpen, CalendarDays, Check, Clock3, Edit3, GraduationCap, Plus, RotateCcw,
  Save, Sparkles, Trash2, X,
} from 'lucide-react'
import { api, DEMO_STUDENT_ID } from '../api'
import type { Citation, DashboardData, StudyPlan, SubjectSummary, ViewName } from '../types'
import { MasteryBar, SourceButton } from '../components/Bits'
import { examCountdown, pct, shortDate } from '../lib/format'

interface PlanViewProps {
  studentId?: string
  dashboard: DashboardData
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onOpenBacklog: () => void
  notify: (message: string) => void
}

const activityLabels: Record<string, string> = {
  learn: 'Learn', quiz: 'Quiz', teach_back: 'Teach it back', review: 'Review',
}

interface EditRow {
  exam_date: string
  daily_minutes: number
  priority: number
}

export function PlanView({
  studentId = DEMO_STUDENT_ID, dashboard, onOpenSource, onRefresh, onStartTeach, onOpenBacklog, notify,
}: PlanViewProps) {
  const [subjects, setSubjects] = useState<SubjectSummary[]>([])
  const [plan, setPlan] = useState<StudyPlan | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [rows, setRows] = useState<Record<string, EditRow>>({})
  const [savingId, setSavingId] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const [subs, nextPlan] = await Promise.all([api.getSubjects(studentId), api.getPlan(studentId)])
      setSubjects(subs)
      setPlan(nextPlan)
      const nextRows: Record<string, EditRow> = {}
      subs.forEach((s) => {
        nextRows[s.subject_id] = {
          exam_date: s.exam_date || '',
          daily_minutes: s.daily_minutes || 45,
          priority: s.priority || 1,
        }
      })
      setRows(nextRows)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load your plan.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [studentId])

  const enrolled = useMemo(() => subjects.filter((s) => s.enrolled), [subjects])
  const available = useMemo(() => subjects.filter((s) => !s.enrolled), [subjects])

  const saveSubject = async (sid: string) => {
    const row = rows[sid]
    if (!row) return
    if (!row.exam_date) { notify('Choose an exam date first. Even an estimate is fine — you can change it.'); return }
    if (!row.daily_minutes || row.daily_minutes < 10) { notify('Give this subject at least 10 minutes a day.'); return }
    setSavingId(sid)
    try {
      await api.addSubject({
        subject_id: sid, exam_date: row.exam_date,
        daily_minutes: row.daily_minutes, priority: row.priority,
      }, studentId)
      await load()
      await onRefresh()
      notify('Timetable updated. Your plan was rebuilt.')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not update that subject.')
    } finally {
      setSavingId(null)
    }
  }

  const addSubject = async (sid: string) => {
    setSavingId(sid)
    try {
      await api.addSubject({ subject_id: sid, daily_minutes: 45, priority: 1.0 }, studentId)
      await load()
      await onRefresh()
      setEditing(true)
      notify('Subject added. Set its exam date to tune the plan.')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not add that subject.')
    } finally {
      setSavingId(null)
    }
  }

  const removeSubject = async (sid: string) => {
    setSavingId(sid)
    try {
      await api.removeSubject(sid, studentId)
      await load()
      await onRefresh()
      notify('Subject removed from your active plan.')
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not remove that subject.')
    } finally {
      setSavingId(null)
    }
  }

  if (loading && !plan) {
    return <div className="view plan-view"><div className="plan-loading"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-card" /></div></div>
  }

  if (error) {
    return (
      <div className="view plan-view">
        <div className="inline-alert"><span>{error}</span><button className="btn btn-ghost btn-sm" onClick={() => void load()}><RotateCcw size={14} /> Retry</button></div>
      </div>
    )
  }

  return (
    <div className="view plan-view">
      <header className="view-heading">
        <div>
          <p className="eyebrow"><CalendarDays size={14} /> Plan</p>
          <h1>A timetable that adapts to you.</h1>
          <p className="lede">Exam dates, mastery, and prerequisites shape the plan. Miss a day or learn faster — it recalculates.</p>
        </div>
        <button className={`btn ${editing ? 'btn-soft' : 'btn-ghost'} btn-sm`} onClick={() => setEditing((v) => !v)}>
          {editing ? <X size={15} /> : <Edit3 size={15} />} {editing ? 'Done editing' : 'Edit timetable'}
        </button>
      </header>

      {dashboard.backlog_count > 0 && (
        <button className="plan-backlog-banner" onClick={onOpenBacklog}>
          <span><strong>{dashboard.backlog_count} skipped item{dashboard.backlog_count === 1 ? '' : 's'}</strong> are waiting in your Backlog. They’ll be slotted into review time, not forgotten.</span>
          <ArrowRight size={17} />
        </button>
      )}

      {enrolled.length > 0 && (
        <section className="plan-subjects-row">
          {enrolled.map((s) => (
            <article key={s.subject_id} className="plan-subject-card" style={{ ['--subject-color' as string]: s.color }}>
              <div className="plan-subject-top">
                <span className="subject-dot" />
                <span className="plan-subject-name">{s.name}</span>
                <span className="plan-subject-exam">{s.exam_date ? shortDate(s.exam_date) : 'No date'}</span>
              </div>
              <div className="plan-subject-days">
                <strong>{s.days_to_exam != null && s.days_to_exam >= 0 ? s.days_to_exam : '—'}</strong>
                <span>{s.days_to_exam === 1 ? 'day left' : 'days left'}</span>
              </div>
              <div className="plan-subject-meta">
                <span>{pct(s.mastery)} mastery</span>
                <span>{s.n_mastered}/{s.n_concepts} strong</span>
                <span>{s.daily_minutes} min/day</span>
              </div>
              <MasteryBar value={s.mastery} color={s.color} thin />
            </article>
          ))}
        </section>
      )}

      {editing && (
        <section className="timetable-editor">
          <div className="section-heading">
            <div><p className="eyebrow">Timetable editor</p><h2>Your subjects, your deadlines</h2></div>
            <span className="muted small">Use one subject for focused exam prep, or several for a balanced week.</span>
          </div>

          {enrolled.length === 0 && <p className="muted">You have no active subjects yet. Add one below to build your first plan.</p>}

          <div className="timetable-rows">
            {enrolled.map((s) => {
              const row = rows[s.subject_id] || { exam_date: s.exam_date || '', daily_minutes: s.daily_minutes || 45, priority: s.priority || 1 }
              return (
                <div key={s.subject_id} className="timetable-row" style={{ ['--subject-color' as string]: s.color }}>
                  <div className="timetable-subject"><span className="subject-dot" /><strong>{s.name}</strong></div>
                  <label className="field compact-field">
                    <span>Exam date</span>
                    <input
                      type="date" value={row.exam_date}
                      onChange={(e) => setRows((prev) => ({ ...prev, [s.subject_id]: { ...row, exam_date: e.target.value } }))}
                    />
                  </label>
                  <label className="field compact-field narrow-field">
                    <span>Min/day</span>
                    <input
                      type="number" min={10} max={240} step={5} value={row.daily_minutes}
                      onChange={(e) => setRows((prev) => ({ ...prev, [s.subject_id]: { ...row, daily_minutes: Number(e.target.value) } }))}
                    />
                  </label>
                  <label className="field compact-field narrow-field">
                    <span>Priority</span>
                    <select
                      value={row.priority}
                      onChange={(e) => setRows((prev) => ({ ...prev, [s.subject_id]: { ...row, priority: Number(e.target.value) } }))}
                    >
                      <option value={1.2}>High</option>
                      <option value={1}>Normal</option>
                      <option value={0.8}>Low</option>
                    </select>
                  </label>
                  <div className="timetable-row-actions">
                    <button className="btn btn-primary btn-sm" onClick={() => void saveSubject(s.subject_id)} disabled={savingId === s.subject_id}>
                      <Save size={14} /> {savingId === s.subject_id ? 'Saving…' : 'Save'}
                    </button>
                    <button className="icon-button danger" onClick={() => void removeSubject(s.subject_id)} disabled={savingId === s.subject_id} aria-label={`Remove ${s.name}`} title="Remove subject">
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>

          {available.length > 0 && (
            <div className="available-subjects">
              <span className="eyebrow">Available in the demo library</span>
              <div className="available-row">
                {available.map((s) => (
                  <button key={s.subject_id} className="available-subject" onClick={() => void addSubject(s.subject_id)} disabled={savingId === s.subject_id}>
                    <span className="subject-dot" style={{ background: s.color }} />
                    <span>{s.name}</span>
                    <Plus size={15} />
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {enrolled.length === 0 && !editing && (
        <div className="empty-state plan-empty">
          <div className="empty-icon"><GraduationCap size={26} /></div>
          <h3>Add a subject to build your plan</h3>
          <p>Pick one subject and a deadline, or mix a few. You can change it anytime.</p>
          <div className="available-row">
            {available.map((s) => (
              <button key={s.subject_id} className="btn btn-primary" onClick={() => void addSubject(s.subject_id)} disabled={savingId === s.subject_id}>
                <Plus size={15} /> Add {s.name}
              </button>
            ))}
          </div>
        </div>
      )}

      {plan && enrolled.length > 0 && (
        <>
          <div className="plan-notes">
            <Sparkles size={15} />
            <div>
              {plan.notes.length > 0
                ? plan.notes.map((n, i) => <span key={i}>{n}</span>)
                : <span>Your daily blocks balance weak concepts, prerequisites, and spaced review.</span>}
              <span className="muted small">Plans are generated on the fly from your current mastery and deadlines.</span>
            </div>
          </div>

          <section className="plan-days">
            {plan.days.map((day) => (
              <article key={day.date} className={`plan-day ${day.is_today ? 'is-today' : ''}`}>
                <header className="plan-day-head">
                  <div>
                    <span className="eyebrow">{day.is_today ? 'Today' : day.weekday}</span>
                    <h3>{shortDate(day.date)}</h3>
                  </div>
                  <span className="plan-day-minutes"><Clock3 size={14} /> {day.total_minutes} min</span>
                </header>
                <div className="plan-day-items">
                  {day.items.map((item, i) => (
                    <div key={`${item.concept_id}-${item.activity}-${i}`} className="plan-item" style={{ ['--subject-color' as string]: item.color }}>
                      <span className="subject-dot" />
                      <div className="plan-item-main">
                        <div className="plan-item-top">
                          <span className={`activity-pill activity-${item.activity}`}>{activityLabels[item.activity] || item.activity}</span>
                          <span className="plan-item-min">{item.minutes} min</span>
                        </div>
                        <strong>{item.concept_name}</strong>
                        <span className="plan-item-subject">{item.subject_name}</span>
                        <p>{item.reason}</p>
                        {item.citation && (
                          <SourceButton citation={item.citation} onOpenSource={onOpenSource} />
                        )}
                      </div>
                      {day.is_today && (i === 0 || item.activity === 'learn' || item.activity === 'review') && (
                        <button
                          className="icon-button plan-start-btn"
                          title={`Teach me ${item.concept_name}`}
                          onClick={() => onStartTeach(item.concept_id, item.subject_id)}
                        >
                          <ArrowRight size={17} />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                {!day.is_today && (
                  <div className="plan-day-foot">
                    <button className="text-button" onClick={() => onStartTeach(day.items[0]?.concept_id, day.items[0]?.subject_id)}>
                      Start this block early <ArrowRight size={14} />
                    </button>
                  </div>
                )}
              </article>
            ))}
          </section>
        </>
      )}
    </div>
  )
}
