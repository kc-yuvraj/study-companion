import {
  ArrowRight, BookOpen, CalendarDays, Check, Flame, GraduationCap, Lightbulb,
  MessageCircleQuestion, Sparkles, Target, Timer,
} from 'lucide-react'
import type { DashboardData, SubjectSummary, ViewName, WeakConcept } from '../types'
import { MasteryBar, ProgressRing } from '../components/Bits'
import { examCountdown, longDate, masteryBand, pct, shortDate } from '../lib/format'

interface TodayViewProps {
  dashboard: DashboardData
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onTeachBack: (conceptId?: string) => void
  onGo: (view: ViewName) => void
  onOpenBacklog: () => void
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
            <span className="week-dot">{isActive ? <Check size={13} strokeWidth={3} /> : null}</span>
            <span>{label}</span>
          </div>
        )
      })}
    </div>
  )
}

function SubjectCard({ subject, onStartTeach }: { subject: SubjectSummary; onStartTeach: (conceptId?: string, subjectId?: string) => void }) {
  return (
    <article className="subject-card" style={{ ['--subject-color' as string]: subject.color }}>
      <div className="subject-card-top">
        <div>
          <span className="subject-kicker">{subject.days_to_exam != null ? examCountdown(subject.days_to_exam) : 'Self-paced'}</span>
          <h3>{subject.name}</h3>
        </div>
        <ProgressRing value={subject.mastery} size={58} stroke={6} color={subject.color} />
      </div>
      <div className="subject-card-meta">
        <span>{subject.n_mastered} of {subject.n_concepts} concepts strong</span>
        {subject.exam_date && <span>{shortDate(subject.exam_date)}</span>}
      </div>
      <MasteryBar value={subject.mastery} color={subject.color} thin />
      <button className="text-button" onClick={() => onStartTeach(undefined, subject.subject_id)}>
        Study {subject.short_name} <ArrowRight size={15} />
      </button>
    </article>
  )
}

function WeakCard({ weak, onStartTeach, onTeachBack }: {
  weak: WeakConcept
  onStartTeach: (conceptId?: string, subjectId?: string) => void
  onTeachBack: (conceptId?: string) => void
}) {
  const band = masteryBand(weak.mastery)
  return (
    <article className="weak-card" style={{ ['--subject-color' as string]: weak.color }}>
      <div className="weak-top">
        <span className="subject-dot" />
        <span className="weak-subject">{weak.subject_name}</span>
        <span className={`mastery-number band-${band}`}>{pct(weak.mastery)}</span>
      </div>
      <h3>{weak.name}</h3>
      <MasteryBar value={weak.mastery} color={weak.color} thin />
      {weak.weak_prerequisites.length > 0 ? (
        <p className="weak-prereq">
          <Lightbulb size={14} />
          Stuck? Revisit <strong>{weak.weak_prerequisites[0].name}</strong> first ({pct(weak.weak_prerequisites[0].mastery)}).
        </p>
      ) : (
        <p className="weak-prereq is-ok"><Target size={14} /> Prerequisites look steady.</p>
      )}
      <div className="weak-actions">
        <button className="btn btn-primary btn-sm" onClick={() => onStartTeach(weak.concept_id, weak.subject_id)}>
          Teach me <ArrowRight size={14} />
        </button>
        <button className="btn btn-quiet btn-sm" onClick={() => onTeachBack(weak.concept_id)}>
          <MessageCircleQuestion size={15} /> Teach it back
        </button>
      </div>
    </article>
  )
}

export function TodayView({ dashboard, onStartTeach, onTeachBack, onGo, onOpenBacklog }: TodayViewProps) {
  const { next_action: action, next_exam: exam, stuck } = dashboard
  const demo = dashboard.online_mode.mode === 'demo'
  const today = new Date()
  const dateLabel = today.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })

  const runAction = () => {
    if (action.type === 'teach_me' && action.concept_id) {
      onStartTeach(action.concept_id, action.subject_id || undefined)
    } else if (action.type === 'quiz') {
      onGo('practice')
    } else {
      onStartTeach()
    }
  }

  return (
    <div className="view today-view">
      <header className="view-heading today-heading">
        <div>
          <p className="eyebrow"><Sparkles size={14} /> {dateLabel}</p>
          <h1>{greeting()}, {dashboard.student.name}.</h1>
          <p className="lede">One clear next step. Take it, then decide whether to keep going.</p>
        </div>
        {exam && (
          <div className="exam-pill">
            <CalendarDays size={17} />
            <div>
              <span>{exam.name} exam</span>
              <strong>{examCountdown(exam.days_to_exam)}</strong>
            </div>
          </div>
        )}
      </header>

      <section className="today-hero-grid">
        <article className="next-card">
          <div className="next-card-orbit orbit-one" />
          <div className="next-card-orbit orbit-two" />
          <div className="next-card-content">
            <span className="eyebrow light"><Target size={14} /> Your next best step</span>
            <h2>{action.title}</h2>
            <p>{action.description}</p>
            {stuck && (
              <div className="why-box">
                <Lightbulb size={17} />
                <span>
                  <strong>Why this?</strong> {stuck.prerequisite.name} is at {pct(stuck.prerequisite.mastery)} mastery and feeds {stuck.concept.name}.
                </span>
              </div>
            )}
            <div className="next-card-actions">
              <button className="btn btn-cream btn-lg" onClick={runAction}>
                {action.cta} <ArrowRight size={18} />
              </button>
              <button className="btn btn-on-dark btn-lg" onClick={() => onGo('practice')}>
                <BookOpen size={17} /> Quick quiz instead
              </button>
            </div>
            <div className="next-card-meta">
              <span><Timer size={14} /> About 8–12 minutes</span>
              <span><GraduationCap size={14} /> {dashboard.subjects.find((s) => s.subject_id === action.subject_id)?.name || dashboard.subjects.find((s) => s.enrolled)?.name || 'Your course'}</span>
            </div>
          </div>
        </article>

        <aside className="today-side">
          <div className="streak-card">
            <div className="streak-card-head">
              <div>
                <span className="eyebrow"><Flame size={14} /> Active study streak</span>
                <div className="streak-number">{dashboard.streak.current} <span>{dashboard.streak.current === 1 ? 'day' : 'days'}</span></div>
              </div>
              <div className="streak-flame"><Flame size={25} /></div>
            </div>
            <WeekStreak dashboard={dashboard} />
            <p className="streak-caption">
              {dashboard.streak.today_active
                ? 'Today counts. Your consistency is building.'
                : 'Any active step today keeps the streak alive. A missed day is not a failure.'}
            </p>
          </div>

          <button className="mini-backlog" onClick={onOpenBacklog}>
            <div>
              <span className="eyebrow">Backlog</span>
              <strong>{dashboard.backlog_count === 0 ? 'All caught up' : `${dashboard.backlog_count} item${dashboard.backlog_count === 1 ? '' : 's'} to revisit`}</strong>
            </div>
            <ArrowRight size={18} />
          </button>

          {demo && (
            <div className="demo-note">
              <Sparkles size={15} />
              <span><strong>Demo mode.</strong> Retrieval, quizzes, Teach It Back, and planning work offline. Live AI explanations switch on when the API keys are added.</span>
            </div>
          )}
        </aside>
      </section>

      <section className="today-section">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Your subjects</p>
            <h2>Keep every exam in view</h2>
          </div>
          <button className="text-button" onClick={() => onGo('plan')}>Open study plan <ArrowRight size={15} /></button>
        </div>
        <div className="subject-grid">
          {dashboard.subjects.filter((s) => s.enrolled).map((s) => (
            <SubjectCard key={s.subject_id} subject={s} onStartTeach={onStartTeach} />
          ))}
        </div>
      </section>

      <section className="today-section">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Where to focus</p>
            <h2>Don’t just re-read. Close the gap.</h2>
          </div>
          <span className="section-aside">Mastery combines quiz answers, Teach It Back, and forgetting over time.</span>
        </div>
        <div className="weak-grid">
          {dashboard.weak_concepts.map((w) => (
            <WeakCard key={w.concept_id} weak={w} onStartTeach={onStartTeach} onTeachBack={onTeachBack} />
          ))}
        </div>
      </section>
    </div>
  )
}
