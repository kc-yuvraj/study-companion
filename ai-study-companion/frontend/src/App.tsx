import { useCallback, useEffect, useRef, useState } from 'react'
import {
  BookOpen, CheckCircle2, ClipboardCheck, Info, LayoutDashboard, RefreshCw, XCircle,
} from 'lucide-react'
import { api, DEMO_STUDENT_ID } from './api'
import type { BacklogItem, Citation, DashboardData, ViewName } from './types'
import { TodayView } from './views/TodayView'
import { TutorView, type TutorIntent } from './views/TutorView'
import { PracticeView } from './views/PracticeView'
import { SourceModal } from './components/SourceModal'
import { BacklogDrawer } from './components/BacklogDrawer'
import { SubjectsModal } from './components/SubjectsModal'

const NAV_ITEMS: { id: ViewName; label: string; icon: React.ReactNode }[] = [
  { id: 'today', label: 'Today', icon: <LayoutDashboard size={18} /> },
  { id: 'tutor', label: 'Tutor', icon: <BookOpen size={18} /> },
  { id: 'practice', label: 'Practice', icon: <ClipboardCheck size={18} /> },
]

interface ToastState { id: number; message: string; tone: 'info' | 'success' }

export default function App() {
  const [view, setView] = useState<ViewName>('today')
  const [visitedTutor, setVisitedTutor] = useState(false)
  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [backlog, setBacklog] = useState<BacklogItem[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [initialLoading, setInitialLoading] = useState(true)
  const [backlogOpen, setBacklogOpen] = useState(false)
  const [subjectsOpen, setSubjectsOpen] = useState(false)
  const [sourceCitation, setSourceCitation] = useState<Citation | null>(null)
  const [tutorIntent, setTutorIntent] = useState<TutorIntent | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const toastTimer = useRef<number | null>(null)

  const notify = useCallback((message: string, tone: ToastState['tone'] = 'info') => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    setToast({ id: Date.now(), message, tone })
    toastTimer.current = window.setTimeout(() => setToast(null), 4200)
  }, [])

  const refreshDashboard = useCallback(async (silent = true) => {
    try {
      const [dash, items] = await Promise.all([api.getDashboard(DEMO_STUDENT_ID), api.getBacklog(DEMO_STUDENT_ID)])
      setDashboard(dash)
      setBacklog(items)
      setLoadError(null)
    } catch (err) {
      if (!silent) notify(err instanceof Error ? err.message : 'Could not refresh your data.')
    }
  }, [notify])

  useEffect(() => {
    let alive = true
    setInitialLoading(true)
    Promise.all([api.getDashboard(DEMO_STUDENT_ID), api.getBacklog(DEMO_STUDENT_ID)])
      .then(([dash, items]) => {
        if (!alive) return
        setDashboard(dash)
        setBacklog(items)
        setLoadError(null)
      })
      .catch((err) => {
        if (alive) setLoadError(err instanceof Error ? err.message : 'Could not reach the Study Companion server.')
      })
      .finally(() => { if (alive) setInitialLoading(false) })
    return () => { alive = false }
  }, [])

  const go = useCallback((next: ViewName) => {
    if (next === 'tutor') setVisitedTutor(true)
    setView(next)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const openTeach = useCallback((conceptId?: string, subjectId?: string) => {
    setTutorIntent({ mode: 'teach', conceptId, subjectId, nonce: Date.now() })
    setVisitedTutor(true)
    setView('tutor')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const openTeachBack = useCallback((conceptId?: string) => {
    setTutorIntent({ mode: 'teachback', conceptId, nonce: Date.now() })
    setVisitedTutor(true)
    setView('tutor')
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [])

  const resolveBacklog = useCallback(async () => {
    await refreshDashboard(true)
    notify(backlog.length <= 1 ? 'Backlog cleared.' : 'Backlog item cleared.', 'success')
  }, [backlog.length, notify, refreshDashboard])

  if (initialLoading && !dashboard) {
    return (
      <div className="app-loading">
        <span className="loading-mark"><BookOpen size={26} /></span>
        <h1>Study Companion</h1>
        <p>Loading your courses…</p>
      </div>
    )
  }

  if (loadError || !dashboard) {
    return (
      <div className="app-error">
        <div className="error-mark"><XCircle size={28} /></div>
        <h1>Cannot reach Study Companion</h1>
        <p>{loadError || 'The backend server is not responding.'}</p>
        <div className="error-help">
          <strong>Start the backend from the project terminal:</strong>
          <code>cd ai-study-companion\backend</code>
          <code>..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000</code>
        </div>
        <button
          className="btn btn-primary"
          onClick={() => {
            setInitialLoading(true)
            setLoadError(null)
            Promise.all([api.getDashboard(DEMO_STUDENT_ID), api.getBacklog(DEMO_STUDENT_ID)])
              .then(([d, items]) => { setDashboard(d); setBacklog(items) })
              .catch((e) => setLoadError(e instanceof Error ? e.message : 'Could not reach the server.'))
              .finally(() => setInitialLoading(false))
          }}
        >
          <RefreshCw size={16} /> Try again
        </button>
      </div>
    )
  }

  const live = dashboard.online_mode.mode === 'live'
  const initials = dashboard.student.name.slice(0, 1).toUpperCase()

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => go('today')} type="button">
          <span className="brand-mark"><BookOpen size={18} /></span>
          <span>Study Companion</span>
        </button>

        <nav className="top-nav" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${view === item.id ? 'is-active' : ''}`}
              onClick={() => go(item.id)}
              aria-current={view === item.id ? 'page' : undefined}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="topbar-right">
          <span className={`conn-dot ${live ? 'is-live' : ''}`} title={live ? 'AI provider connected' : 'Local mode'} aria-label={live ? 'AI provider connected' : 'Local mode'} />
          <span className="user-chip">
            <span className="user-avatar">{initials}</span>
            {dashboard.student.name}
          </span>
        </div>
      </header>

      <main className="app-main">
        {view === 'today' && (
          <TodayView
            dashboard={dashboard}
            onStartTeach={openTeach}
            onTeachBack={openTeachBack}
            onGo={go}
            onOpenBacklog={() => setBacklogOpen(true)}
            onOpenSubjects={() => setSubjectsOpen(true)}
            onOpenSource={setSourceCitation}
          />
        )}

        {visitedTutor && (
          <div className={view === 'tutor' ? '' : 'tab-pane is-hidden'}>
            <TutorView
              studentId={DEMO_STUDENT_ID}
              subjects={dashboard.subjects}
              intent={tutorIntent}
              onOpenSource={setSourceCitation}
              onRefresh={() => refreshDashboard(true)}
              onGoToday={() => go('today')}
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
            onTeachBack={openTeachBack}
            onOpenSubjects={() => setSubjectsOpen(true)}
            notify={notify}
          />
        )}
      </main>

      <nav className="bottom-nav" aria-label="Main navigation">
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={view === item.id ? 'is-active' : ''}
            onClick={() => go(item.id)}
            aria-current={view === item.id ? 'page' : undefined}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        ))}
      </nav>

      <BacklogDrawer
        open={backlogOpen}
        items={backlog}
        onClose={() => setBacklogOpen(false)}
        onResolved={() => resolveBacklog()}
        onError={(m) => notify(m)}
      />

      <SubjectsModal
        open={subjectsOpen}
        studentId={DEMO_STUDENT_ID}
        onClose={() => setSubjectsOpen(false)}
        onChanged={() => refreshDashboard(true)}
        notify={notify}
      />

      {sourceCitation && (
        <SourceModal citation={sourceCitation} onClose={() => setSourceCitation(null)} />
      )}

      {toast && (
        <div key={toast.id} className={`toast ${toast.tone === 'success' ? 'toast-success' : ''}`} role="status">
          {toast.tone === 'success' ? <CheckCircle2 size={17} /> : <Info size={16} />}
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  )
}
