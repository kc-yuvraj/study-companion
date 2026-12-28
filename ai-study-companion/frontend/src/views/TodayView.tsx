import { useEffect, useMemo, useState } from 'react'
import {
  Archive, ArrowRight, Check, ChevronDown, ChevronUp, Clock3, Flame, FolderOpen, Timer,
} from 'lucide-react'
import { api } from '../api'
import type {
  Citation, DashboardData, PlanDay, StudyPlan, SubjectSummary, ViewName, WeakConcept,
} from '../types'
import { ProgressBar, SourceButton } from '../components/Bits'
import { examCountdown, pct, shortDate } from '../lib/format'
import { MathText } from '../components/MathText'

interface TodayViewProps {
  dashboard: DashboardData
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onTeachBack: (conceptId?: string) => void
  onGo: (view: ViewName) => void
  onOpenBacklog: () => void
  onOpenSubjects: () => void
  onOpenSource: (citation: Citation) => void
}

const activityLabels: Record<string, string> = {
  learn: 'Learn', quiz: 'Quiz', teach_back: 'Teach it back', review: 'Review',
}

function greeting(): string {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

function WeekStreak({ dashboard }: { dashboard: DashboardData }) {
  const { streak } = dashboard
  const start = new Date(`${streak.week_start}T12:00:00`)
  const today = new Date()
  const todayKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  const active = new Set(streak.active_days_this_week)
  const labels = ['M', 'T', 'W', 'T', 'F', 'S', 'S']
  return (
    <div className="week-dots" aria-label="Activity this week">
      {labels.map((label, i) => {
        const d = new Date(start)
        d.setDate(start.getDate() + i)
        const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
        const isActive = active.has(key)
        const isToday = key === todayKey
        const isFuture = d > today && !isToday
        return (
          <div key={i} className={`week-day ${isActive ? 'is-active' : ''} ${isToday ? 'is-today' : ''} ${isFuture ? 'is-future' : ''}`}>
            <span className="week-dot">{isActive ? <Check size={12} strokeWidth={3} /> : null}</span>
            <span>{label}</span>
          </div>
        )
      })}
    </div>
  )
}

function SubjectCard({ subject, onStartTeach }: { subject: SubjectSummary; onStartTeach: (conceptId?: string, subjectId?: string) => void }) {
  const started = (subject.studied_count ?? 0) > 0 || (subject.n_attempts ?? 0) > 0
  const conceptCount = subject.n_concepts
  const statusText = started
    ? `${pct(subject.mastery)} mastery · ${subject.n_mastered} of ${conceptCount} concepts strong`
    : conceptCount > 0
      ? `Not started · ${conceptCount} concept${conceptCount === 1 ? '' : 's'} to cover`
      : 'Not started · upload notes to add concepts'
  return (
    <article className="subject-card" style={{ ['--subject-color' as string]: subject.color }}>
      <div className="subject-card-top">
        <span className="kicker">{subject.days_to_exam != null ? examCountdown(subject.days_to_exam) : 'Self-paced'}</span>
        <h3>{subject.name}</h3>
      </div>
      <ProgressBar value={started ? subject.mastery : 0} thin />
      <div className="subject-card-meta">
        <span>{statusText}</span>
        {subject.exam_date && <span className="subject-card-date">{shortDate(subject.exam_date)}</span>}
      </div>
      <div className="subject-card-foot">
        <button className="text-button" onClick={() => onStartTeach(undefined, subject.subject_id)}>
          Study {subject.short_name} <ArrowRight size={15} />
        </button>
      </div>
    </article>
  )
}

function WeakRow({ weak, onStartTeach, onTeachBack }: {
  weak: WeakConcept
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onTeachBack: (conceptId?: string) => void
}) {
  return (
    <article className="weak-row">
      <div className="weak-row-main">
        <div className="weak-row-top">
          <span className="subject-dot" style={{ background: weak.color }} />
          <strong><MathText text={weak.name} /></strong>
          <span className="kicker">{weak.subject_name}</span>
        </div>
        <div className="weak-row-bar">
          <ProgressBar value={weak.mastery} thin />
          <span>{pct(weak.mastery)}</span>
        </div>
        {weak.weak_prerequisites.length > 0 && (
          <span className="weak-row-meta">
            Revisit <MathText text={weak.weak_prerequisites[0].name} /> first
          </span>
        )}
      </div>
      <div className="weak-row-actions">
        <button className="btn btn-primary btn-sm" onClick={() => onStartTeach(weak.concept_id, weak.subject_id)}>
          Teach me
        </button>
        <button className="btn btn-quiet btn-sm" onClick={() => onTeachBack(weak.concept_id)}>
          Teach it back
        </button>
      </div>
    </article>
  )
}

function DayCard({ day, isToday, onStartTeach, onOpenSource, onManageSubjects }: {
  day: PlanDay
  isToday: boolean
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onOpenSource: (citation: Citation) => void
  onManageSubjects: () => void
}) {
  const first = day.items[0]
  return (
    <article className={`schedule-day ${isToday ? 'is-today' : ''}`}>
      <header className="plan-day-head">
        <div className="plan-day-title">
          {isToday && <span className="kicker">Today</span>}
          <h3>{isToday ? 'Today' : day.weekday} · {shortDate(day.date)}</h3>
        </div>
        <span className="plan-day-minutes"><Clock3 size={14} /> {day.total_minutes} min</span>
      </header>
      {day.items.length === 0 ? (
        <p className="muted small">No sessions scheduled for this day.</p>
      ) : (
        <div className="plan-day-items">
          {day.items.map((item, i) => (
            <div key={`${item.concept_id}-${item.activity}-${i}`} className="plan-item" style={{ ['--subject-color' as string]: item.color }}>
              <span className="subject-dot" />
              <div className="plan-item-main">
                <div className="plan-item-top">
                  <span className={`activity-pill activity-${item.activity}`}>{activityLabels[item.activity] || item.activity}</span>
                  <span className="plan-item-min">{item.minutes} min</span>
                </div>
                <strong><MathText text={item.concept_name} /></strong>
                <span className="plan-item-subject">{item.subject_name}</span>
                <p>{item.reason}</p>
                {item.citation && <SourceButton citation={item.citation} onOpenSource={onOpenSource} />}
              </div>
              {isToday && (i === 0 || item.activity === 'learn' || item.activity === 'review') && (
                <button
                  type="button"
                  className="icon-button plan-start-btn"
                  title={`Start ${item.concept_name}`}
                  aria-label={`Start ${item.concept_name}`}
                  onClick={() => onStartTeach(item.concept_id, item.subject_id)}
                >
                  <ArrowRight size={17} />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {!isToday && first && (
        <div className="plan-day-foot">
          <button type="button" className="text-button" onClick={() => onStartTeach(first.concept_id, first.subject_id)}>
            Start this block early <ArrowRight size={14} />
          </button>
        </div>
      )}
      {isToday && day.items.length === 0 && (
        <button type="button" className="text-button" onClick={onManageSubjects}>
          Manage subjects
        </button>
      )}
    </article>
  )
}

export function TodayView({ dashboard, onStartTeach, onTeachBack, onGo, onOpenBacklog, onOpenSubjects, onOpenSource }: TodayViewProps) {
  const { next_action: action, subjects } = dashboard
  const studentId = dashboard.student.student_id
  const [plan, setPlan] = useState<StudyPlan | null>(null)
  const [showWeek, setShowWeek] = useState(false)
  const [planError, setPlanError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    api.getPlan(studentId)
      .then((res) => { if (alive) { setPlan(res); setPlanError(null) } })
      .catch((err) => { if (alive) setPlanError(err instanceof Error ? err.message : 'Could not load the schedule.') })
    return () => { alive = false }
  }, [studentId, dashboard])

  const activeSubjects = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const todayDay = useMemo(() => plan?.days.find((d) => d.is_today) || plan?.days[0] || null, [plan])
  const restDays = useMemo(
    () => (plan?.days || []).filter((d) => d !== todayDay),
    [plan, todayDay],
  )

  const dateLabel = new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
  const actionSubject = subjects.find((s) => s.subject_id === action.subject_id)?.name
    || activeSubjects[0]?.name
  const runAction = () => {
    if (action.type === 'teach_me' && action.concept_id) {
      onStartTeach(action.concept_id, action.subject_id || undefined)
    } else if (action.type === 'quiz') {
      onGo('practice')
    } else if (action.type === 'manage_subjects') {
      onOpenSubjects()
    } else {
      onStartTeach()
    }
  }
  const showQuizSecondary = action.type !== 'quiz' && action.type !== 'manage_subjects'

  return (
    <div className="view today-view">
      <header className="view-heading today-heading">
        <div>
          <p className="kicker">{dateLabel}</p>
          <h1>{greeting()}, {dashboard.student.name}</h1>
        </div>
      </header>

      <section className="today-top-grid">
        <article className="next-card">
          <span className="next-card-kicker"><Timer size={14} /> Next session</span>
          <h2><MathText text={action.title} /></h2>
          <p><MathText text={action.description} /></p>
          <div className="next-actions">
            <button className="btn btn-primary btn-lg" onClick={runAction} type="button">
              {action.cta} <ArrowRight size={17} />
            </button>
            {showQuizSecondary && (
              <button className="text-button" onClick={() => onGo('practice')} type="button">
                Take a quiz instead
              </button>
            )}
          </div>
          <div className="next-meta">
            <span><Timer size={14} /> About 8–12 minutes</span>
            {actionSubject && <span>{actionSubject}</span>}
          </div>
        </article>

        <aside className="today-side">
          <div className="streak-card">
            <div className="streak-row">
              <Flame size={18} />
              <span className="streak-number">{dashboard.streak.current} <span>{dashboard.streak.current === 1 ? 'day' : 'days'} streak</span></span>
            </div>
            <WeekStreak dashboard={dashboard} />
          </div>

          <div className="side-actions">
            <button type="button" className="side-button" onClick={onOpenSubjects}>
              <FolderOpen size={18} />
              <span>
                Subjects &amp; Resources
                <small>Add subjects, mark complete, upload files</small>
              </span>
            </button>
            <button type="button" className="side-button" onClick={onOpenBacklog}>
              <Archive size={18} />
              <span>
                Backlog
                <small>{dashboard.backlog_count === 0 ? 'Nothing waiting' : `${dashboard.backlog_count} item${dashboard.backlog_count === 1 ? '' : 's'} to revisit`}</small>
              </span>
            </button>
          </div>
        </aside>
      </section>

      <section className="today-section">
        <div className="section-heading">
          <div>
            <h2>Schedule</h2>
            <span className="section-aside">Built from your active subjects, exam dates, and progress.</span>
          </div>
        </div>
        {planError && <div className="inline-alert"><span>{planError}</span></div>}
        {!plan && !planError && <div className="schedule-day"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-line short" /></div>}
        {plan && !todayDay && (
          <div className="schedule-empty">
            <span>No sessions are scheduled yet. Add or reactivate a subject to build your week.</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenSubjects}>
              <FolderOpen size={15} /> Subjects &amp; Resources
            </button>
          </div>
        )}
        {plan && todayDay && (
          <div className="schedule-list">
            <DayCard day={todayDay} isToday onStartTeach={onStartTeach} onOpenSource={onOpenSource} onManageSubjects={onOpenSubjects} />
            {restDays.length > 0 && (
              <div className="schedule-more">
                <button className="text-button" type="button" onClick={() => setShowWeek((v) => !v)} aria-expanded={showWeek}>
                  {showWeek ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                  {showWeek ? 'Hide rest of week' : `Show rest of week (${restDays.length} day${restDays.length === 1 ? '' : 's'})`}
                </button>
                {showWeek && (
                  <div className="schedule-more-list">
                    {restDays.map((day) => (
                      <DayCard key={day.date} day={day} isToday={false} onStartTeach={onStartTeach} onOpenSource={onOpenSource} onManageSubjects={onOpenSubjects} />
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </section>

      <section className="today-section">
        <div className="section-heading">
          <div>
            <h2>Subjects</h2>
            <span className="section-aside">Active subjects only. Completed subjects stay in Subjects &amp; Resources.</span>
          </div>
          <button className="text-button" type="button" onClick={onOpenSubjects}>
            Manage subjects <ArrowRight size={15} />
          </button>
        </div>
        {activeSubjects.length === 0 ? (
          <div className="empty-state">
            <div className="empty-icon"><FolderOpen size={22} /></div>
            <h3>No active subjects</h3>
            <p>Add a subject and upload your notes to get started.</p>
            <button type="button" className="btn btn-primary" onClick={onOpenSubjects}>Add a subject</button>
          </div>
        ) : (
          <div className="subject-grid">
            {activeSubjects.map((s) => (
              <SubjectCard key={s.subject_id} subject={s} onStartTeach={onStartTeach} />
            ))}
          </div>
        )}
      </section>

      <section className="today-section">
        <div className="section-heading">
          <div>
            <h2>Weak topics</h2>
            <span className="section-aside">Topics with the lowest mastery across your active subjects.</span>
          </div>
        </div>
        {dashboard.weak_concepts.length === 0 ? (
          <div className="weak-empty">No weak topics right now. Take a quiz or use Teach It Back to check what stuck.</div>
        ) : (
          <div className="weak-list">
            {dashboard.weak_concepts.map((w) => (
              <WeakRow key={w.concept_id} weak={w} onStartTeach={onStartTeach} onTeachBack={onTeachBack} />
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
