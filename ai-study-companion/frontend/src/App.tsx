import { useCallback, useEffect, useRef, useState } from 'react'
import {
  BookOpen, CheckCircle2, ClipboardCheck, Info, LayoutDashboard, RefreshCw, Settings, XCircle,
} from 'lucide-react'
import { api, DEMO_STUDENT_ID } from './api'
import type { BacklogItem, Citation, DashboardData, ViewName } from './types'
import { TodayView } from './views/TodayView'
import { TutorView, type TutorIntent } from './views/TutorView'
import { PracticeView } from './views/PracticeView'
import { SourceModal } from './components/SourceModal'
import { BacklogDrawer } from './components/BacklogDrawer'
import { SubjectsModal } from './components/SubjectsModal'
import { ProfilePanel } from './components/ProfilePanel'
import { SettingsModal } from './components/SettingsModal'
import { stopSpeaking } from './utils/speech'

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
  const [profileOpen, setProfileOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [sourceCitation, setSourceCitation] = useState<Citation | null>(null)
  const [tutorIntent, setTutorIntent] = useState<TutorIntent | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const toastTimer = useRef<number | null>(null)
  const backlogRef = useRef<BacklogItem[]>([])

  useEffect(() => { backlogRef.current = backlog }, [backlog])

  const notify = useCallback((message: string, tone: ToastState['tone'] = 'info') => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    setToast({ id: Date.now(), message, tone })
    toastTimer.current = window.setTimeout(() => setToast(null), 4200)
  }, [])

  const refreshDashboard = useCallback(async (silent = true): Promise<BacklogItem[] | null> => {
    try {
      const [dash, items] = await Promise.all([api.getDashboard(DEMO_STUDENT_ID), api.getBacklog(DEMO_STUDENT_ID)])
      setDashboard(dash)
      setBacklog(items)
      setLoadError(null)
      return items
    } catch (err) {
      if (!silent) notify(err instanceof Error ? err.message : 'Could not refresh your data.')
      return null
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

  // Navigating to another view always stops any read-aloud audio.
  useEffect(() => {
    stopSpeaking()
  }, [view])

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
    const items = await refreshDashboard(true)
    if (items) {
      notify(items.length === 0 ? 'Backlog cleared.' : 'Backlog item cleared.', 'success')
      return
    }
    // Refresh failed; optimistically drop one item locally without relying on stale closure state.
    const remaining = Math.max(0, backlogRef.current.length - 1)
    setBacklog((prev) => prev.slice(1))
    notify(remaining === 0 ? 'Backlog cleared.' : 'Backlog item cleared.', 'success')
  }, [notify, refreshDashboard])

  const revisitBacklogItem = useCallback((item: BacklogItem) => {
    setBacklogOpen(false)
    if (item.concept_id) {
      openTeach(item.concept_id, item.subject_id || undefined)
    } else if (item.subject_id) {
      openTeach(undefined, item.subject_id)
    } else {
      go('today')
    }
  }, [go, openTeach])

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
          <strong>Start the Study Companion backend</strong>
          <span>Run the backend server from its project folder, then confirm it is listening on the API port (default 8000).</span>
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
          <button
            type="button"
            className="user-chip"
            onClick={() => { setSettingsOpen(false); setProfileOpen((v) => !v) }}
            aria-expanded={profileOpen}
            aria-haspopup="dialog"
            title="Open profile"
          >
            <span className="user-avatar">{initials}</span>
            <span className="user-name">{dashboard.student.name}</span>
          </button>
          <button
            type="button"
            className="icon-button settings-trigger"
            onClick={() => { setProfileOpen(false); setSettingsOpen(true) }}
            aria-label="Open settings"
            title="Settings"
          >
            <Settings size={18} />
          </button>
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
              onRefresh={() => { void refreshDashboard(true) }}
              onGoToday={() => go('today')}
              notify={notify}
            />
          </div>
        )}

        {view === 'practice' && (
          <PracticeView
            studentId={DEMO_STUDENT_ID}
            subjects={dashboard.subjects}
            onlineMode={dashboard.online_mode}
            onOpenSource={setSourceCitation}
            onRefresh={() => { void refreshDashboard(true) }}
            onGo={go}
            onTeachBack={openTeachBack}
            onTeachMe={(conceptId) => openTeach(conceptId)}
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
        onRevisit={revisitBacklogItem}
        onError={(m) => notify(m)}
      />

      <SubjectsModal
        open={subjectsOpen}
        studentId={DEMO_STUDENT_ID}
        onClose={() => setSubjectsOpen(false)}
        onChanged={() => { void refreshDashboard(true) }}
        notify={notify}
      />

      <ProfilePanel
        open={profileOpen}
        studentId={DEMO_STUDENT_ID}
        studentName={dashboard.student.name}
        subjects={dashboard.subjects}
        onClose={() => setProfileOpen(false)}
        onOpenSubjects={() => { setProfileOpen(false); setSubjectsOpen(true) }}
        onUpdated={() => { void refreshDashboard(true) }}
        notify={notify}
      />

      <SettingsModal
        open={settingsOpen}
        studentId={DEMO_STUDENT_ID}
        studentName={dashboard.student.name}
        dailyMinutes={dashboard.student.daily_minutes ?? 60}
        onlineMode={dashboard.online_mode}
        onClose={() => setSettingsOpen(false)}
        onUpdated={() => { void refreshDashboard(true) }}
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
