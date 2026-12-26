import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Archive, BookOpen, CalendarDays, CheckCircle2, ClipboardCheck, Flame, LayoutDashboard,
  MessageCircleQuestion, RefreshCw, Sparkles, XCircle,
} from 'lucide-react'
import { api, DEMO_STUDENT_ID } from './api'
import type {
  BacklogItem, Citation, DashboardData, ViewName,
} from './types'
import { TodayView } from './views/TodayView'
import { StudyView } from './views/StudyView'
import { PracticeView } from './views/PracticeView'
import { TeachBackView, type TeachBackIntent } from './views/TeachBackView'
import { PlanView } from './views/PlanView'
import type { TeachIntent } from './components/TeachMeRunner'
import { SourceModal } from './components/SourceModal'
import { BacklogDrawer } from './components/BacklogDrawer'

const NAV_ITEMS: { id: ViewName; label: string; icon: React.ReactNode }[] = [
  { id: 'today', label: 'Today', icon: <LayoutDashboard size={19} /> },
  { id: 'study', label: 'Study', icon: <BookOpen size={19} /> },
  { id: 'practice', label: 'Practice', icon: <ClipboardCheck size={19} /> },
  { id: 'teachback', label: 'Teach Back', icon: <MessageCircleQuestion size={19} /> },
  { id: 'plan', label: 'Plan', icon: <CalendarDays size={19} /> },
]

interface ToastState { id: number; message: string; tone: 'info' | 'success' }

export default function App() {
  const [view, setView] = useState<ViewName>('today')
  const [visitedStudy, setVisitedStudy] = useState(false)
  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [backlog, setBacklog] = useState<BacklogItem[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [initialLoading, setInitialLoading] = useState(true)
  const [backlogOpen, setBacklogOpen] = useState(false)
  const [sourceCitation, setSourceCitation] = useState<Citation | null>(null)
  const [studyIntent, setStudyIntent] = useState<TeachIntent | null>(null)
  const [teachBackIntent, setTeachBackIntent] = useState<TeachBackIntent | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const toastTimer = useRef<number | null>(null)

  const notify = useCallback((message: string, tone: ToastState['tone'] = 'info') => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    setToast({ id: Date.now(), message, tone })
    toastTimer.current = window.setTimeout(() => setToast(null), 4200)
  }, [])

  const refreshDashboard = useCallback(async (silent = true) => {
    if (!silent) setInitialLoading(true)
    try {
      const [dash, items] = await Promise.all([api.getDashboard(DEMO_STUDENT_ID), api.getBacklog(DEMO_STUDENT_ID)])
      setDashboard(dash)
      setBacklog(items)
      setLoadError(null)
    } catch (err) {
      if (!dashboard) {
        setLoadError(err instanceof Error ? err.message : 'Could not reach the Study Companion server.')
      } else if (!silent) {
        notify(err instanceof Error ? err.message : 'Could not refresh your data.')
      }
    } finally {
      if (!silent) setInitialLoading(false)
    }
  }, [dashboard, notify])

  useEffect(() => {
    setInitialLoading(true)
    api.getDashboard(DEMO_STUDENT_ID)
      .then(async (dash) => {
        const items = await api.getBacklog(DEMO_STUDENT_ID)
        setDashboard(dash)
        setBacklog(items)
        setLoadError(null)
      })
      .catch((err) => setLoadError(err instanceof Error ? err.message : 'Could not reach the Study Companion server.'))
      .finally(() => setInitialLoading(false))
  }, [])

  const go = useCallback((next: ViewName) => {
    if (next === 'study') setVisitedStudy(true)
    setView(next)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const openTeach = useCallback((conceptId?: string, subjectId?: string) => {
    setStudyIntent({ conceptId, subjectId, nonce: Date.now() })
    setVisitedStudy(true)
    setView('study')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const openTeachBack = useCallback((conceptId?: string) => {
    setTeachBackIntent({ conceptId, nonce: Date.now() })
    setView('teachback')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const resolveBacklog = useCallback(async (item: BacklogItem) => {
    await refreshDashboard(true)
    const remaining = backlog.length - 1
    notify(
      remaining === 0 ? 'Backlog cleared. One less thing to carry.' : 'One backlog item cleared.',
      'success',
    )
  }, [backlog.length, notify, refreshDashboard])

  if (initialLoading && !dashboard) {
    return (
      <div className="app-loading">
        <div className="loading-mark"><Sparkles size={28} /></div>
        <h1>Study Companion</h1>
        <p>Waking up your course and mastery map…</p>
        <div className="loading-dots"><span /><span /><span /></div>
      </div>
    )
  }

  if (loadError || !dashboard) {
    return (
      <div className="app-error">
        <div className="error-mark"><XCircle size={30} /></div>
        <h1>Cannot reach Study Companion</h1>
        <p>{loadError || 'The backend server is not responding.'}</p>
        <div className="error-help">
          <strong>Start the backend from the project terminal:</strong>
          <code>cd ai-study-companion\backend</code>
          <code>..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000</code>
        </div>
        <button className="btn btn-primary" onClick={() => { setInitialLoading(true); api.getDashboard(DEMO_STUDENT_ID).then((d) => { setDashboard(d); setLoadError(null); return api.getBacklog(DEMO_STUDENT_ID) }).then(setBacklog).catch((e) => setLoadError(e.message)).finally(() => setInitialLoading(false)) }}>
          <RefreshCw size={16} /> Try again
        </button>
      </div>
    )
  }

  const demoMode = dashboard.online_mode.mode === 'demo'
  const initials = dashboard.student.name.slice(0, 1).toUpperCase()

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button className="brand" onClick={() => go('today')}>
          <span className="brand-mark"><Sparkles size={20} /></span>
          <span className="brand-copy">
            <strong>Study Companion</strong>
            <em>Understand. Don’t just answer.</em>
          </span>
        </button>

        <nav className="side-nav" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${view === item.id ? 'is-active' : ''}`}
              onClick={() => go(item.id)}
              aria-current={view === item.id ? 'page' : undefined}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.id === 'study' && studyIntent && view !== 'study' && <i className="nav-dot" />}
            </button>
          ))}
        </nav>

        <div className="sidebar-spacer" />

        <div className="sidebar-tools">
          <button className={`backlog-button ${backlog.length > 0 ? 'has-items' : ''}`} onClick={() => setBacklogOpen(true)}>
            <span className="backlog-icon"><Archive size={18} /></span>
            <span className="backlog-copy">
              <em>Backlog</em>
              <strong>{backlog.length === 0 ? 'Nothing waiting' : `${backlog.length} to revisit`}</strong>
            </span>
            {backlog.length > 0 && <span className="backlog-count">{backlog.length}</span>}
          </button>

          <div className="streak-mini">
            <span className="streak-mini-icon"><Flame size={18} /></span>
            <div>
              <strong>{dashboard.streak.current} day{dashboard.streak.current === 1 ? '' : 's'}</strong>
              <span>active study streak</span>
            </div>
          </div>

          <div className="profile-chip">
            <span className="profile-avatar">{initials}</span>
            <div>
              <strong>{dashboard.student.name}</strong>
              <span>{dashboard.subjects.filter((s) => s.enrolled).length} subjects · demo learner</span>
            </div>
          </div>

          <div className={`mode-badge ${demoMode ? 'is-demo' : 'is-live'}`} title={demoMode ? 'Retrieval, quizzes, Teach Back and planning are fully local. Add API keys in backend/.env for live LLM answers.' : 'Live LLM provider configured'}>
            <span className="mode-dot" />
            {demoMode ? 'Demo mode · add API keys for live AI' : 'Live AI connected'}
          </div>
        </div>
      </aside>

      <div className="mobile-topbar">
        <button className="brand brand-mobile" onClick={() => go('today')}>
          <span className="brand-mark"><Sparkles size={18} /></span>
          <strong>Study Companion</strong>
        </button>
        <div className="mobile-actions">
          <span className="mobile-streak"><Flame size={16} /> {dashboard.streak.current}</span>
          <button className="mobile-backlog" onClick={() => setBacklogOpen(true)} aria-label="Open backlog">
            <Archive size={18} />
            {backlog.length > 0 && <span>{backlog.length}</span>}
          </button>
        </div>
      </div>

      <main className="app-main">
        {view === 'today' && (
          <TodayView
            dashboard={dashboard}
            onStartTeach={openTeach}
            onTeachBack={openTeachBack}
            onGo={go}
            onOpenBacklog={() => setBacklogOpen(true)}
          />
        )}

        {visitedStudy && (
          <div className={view === 'study' ? '' : 'view-hidden'}>
            <StudyView
              studentId={DEMO_STUDENT_ID}
              subjects={dashboard.subjects}
              intent={studyIntent}
              onOpenSource={setSourceCitation}
              onRefresh={() => refreshDashboard(true)}
              onGo={go}
              notify={notify}
            />
          </div>
        )}

        {view === 'practice' && (
          <PracticeView
            studentId={DEMO_STUDENT_ID}
            subjects={dashboard.subjects}
            onOpenSource={setSourceCitation}
            onRefresh={() => refreshDashboard(true)}
            onGo={go}
            notify={notify}
          />
        )}

        {view === 'teachback' && (
          <TeachBackView
            studentId={DEMO_STUDENT_ID}
            subjects={dashboard.subjects}
            intent={teachBackIntent}
            onOpenSource={setSourceCitation}
            onRefresh={() => refreshDashboard(true)}
            notify={notify}
          />
        )}

        {view === 'plan' && (
          <PlanView
            dashboard={dashboard}
            onOpenSource={setSourceCitation}
            onRefresh={() => refreshDashboard(true)}
            onStartTeach={openTeach}
            onOpenBacklog={() => setBacklogOpen(true)}
            notify={notify}
          />
        )}
      </main>

      <BacklogDrawer
        open={backlogOpen}
        items={backlog}
        onClose={() => setBacklogOpen(false)}
        onResolved={(item) => resolveBacklog(item)}
        onError={(m) => notify(m)}
      />

      {sourceCitation && (
        <SourceModal citation={sourceCitation} onClose={() => setSourceCitation(null)} />
      )}

      {toast && (
        <div key={toast.id} className={`toast ${toast.tone === 'success' ? 'toast-success' : ''}`} role="status">
          {toast.tone === 'success' ? <CheckCircle2 size={17} /> : <Sparkles size={16} />}
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  )
}
