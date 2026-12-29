import { useEffect, useState } from 'react'
import { Loader2, Monitor, Moon, Settings, Square, Sun, Trash2, Volume2, X } from 'lucide-react'
import { api, DEMO_STUDENT_ID } from '../api'
import type { DashboardData } from '../types'
import {
  clearAppLocalCache,
  FLASHCARD_DECK_OPTIONS,
  QUIZ_LENGTH_OPTIONS,
  SPEECH_RATE_OPTIONS,
  usePreferences,
  VOICE_OPTIONS,
  type FlashcardDeckPreference,
  type SpeechRatePreference,
  type ThemePreference,
  type VoicePreference,
} from '../lib/preferences'
import { useSpeech } from '../utils/speech'

interface SettingsModalProps {
  open: boolean
  studentId?: string
  studentName: string
  dailyMinutes: number
  onlineMode: DashboardData['online_mode']
  onClose: () => void
  onUpdated: () => void | Promise<void>
  notify: (message: string, tone?: 'info' | 'success') => void
}

const THEME_OPTIONS: { id: ThemePreference; label: string; icon: React.ReactNode }[] = [
  { id: 'light', label: 'Light', icon: <Sun size={14} /> },
  { id: 'dark', label: 'Dark', icon: <Moon size={14} /> },
  { id: 'system', label: 'System', icon: <Monitor size={14} /> },
]

export function SettingsModal({
  open, studentId = DEMO_STUDENT_ID, studentName, dailyMinutes, onlineMode, onClose, onUpdated, notify,
}: SettingsModalProps) {
  const [prefs, updatePrefs] = usePreferences()
  const [goalDraft, setGoalDraft] = useState(String(dailyMinutes))
  const [goalSaving, setGoalSaving] = useState(false)
  const [goalError, setGoalError] = useState<string | null>(null)
  const [clearConfirm, setClearConfirm] = useState(false)
  const { active: speakingKey, speak, stop: stopSpeech } = useSpeech()

  useEffect(() => {
    if (open) {
      setGoalDraft(String(dailyMinutes))
      setGoalError(null)
      setClearConfirm(false)
    } else {
      stopSpeech()
    }
  }, [open, dailyMinutes, stopSpeech])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const live = onlineMode.mode === 'live'

  const saveGoal = async () => {
    const minutes = Number(goalDraft)
    if (!Number.isFinite(minutes) || minutes < 5 || minutes > 480) {
      setGoalError('Daily study goal must be between 5 and 480 minutes.')
      return
    }
    setGoalSaving(true)
    setGoalError(null)
    try {
      await api.updateStudent(studentId, { daily_minutes: Math.round(minutes) })
      await onUpdated()
      notify('Daily study goal updated.', 'success')
    } catch (err) {
      setGoalError(err instanceof Error ? err.message : 'Could not update the daily study goal.')
    } finally {
      setGoalSaving(false)
    }
  }

  const clearCache = () => {
    const defaults = clearAppLocalCache()
    setClearConfirm(false)
    updatePrefs(defaults)
    notify('Local cache cleared. Preferences were reset on this device.', 'success')
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <div
        className="settings-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Settings"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <header className="modal-head">
          <div>
            <span className="kicker"><Settings size={13} /> Settings</span>
            <h2>Preferences</h2>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close settings">
            <X size={19} />
          </button>
        </header>

        <div className="settings-body">
          <section className="settings-section">
            <div>
              <h3>Theme</h3>
              <p className="muted small">Choose how Study Companion looks on this device.</p>
            </div>
            <div className="segmented-control settings-theme-control" role="group" aria-label="Theme">
              {THEME_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={prefs.theme === opt.id ? 'is-active' : ''}
                  aria-pressed={prefs.theme === opt.id}
                  onClick={() => updatePrefs({ theme: opt.id })}
                >
                  {opt.icon}
                  {opt.label}
                </button>
              ))}
            </div>
          </section>

          <section className="settings-section">
            <div>
              <h3>Study defaults</h3>
              <p className="muted small">Used when you open Practice in a new session.</p>
            </div>
            <div className="settings-grid">
              <label className="field">
                <span>Default Flashcard deck size</span>
                <select
                  value={String(prefs.flashcardDeck)}
                  onChange={(e) => {
                    const raw = e.target.value
                    const value: FlashcardDeckPreference = raw === 'all' ? 'all' : Number(raw) as FlashcardDeckPreference
                    updatePrefs({ flashcardDeck: value })
                  }}
                >
                  {FLASHCARD_DECK_OPTIONS.map((option) => (
                    <option key={String(option)} value={String(option)}>
                      {option === 'all' ? 'All concepts' : `${option} cards`}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Default Quiz length</span>
                <select
                  value={String(prefs.quizLength)}
                  onChange={(e) => updatePrefs({ quizLength: Number(e.target.value) })}
                >
                  {QUIZ_LENGTH_OPTIONS.map((option) => (
                    <option key={option} value={option}>{option} questions</option>
                  ))}
                </select>
              </label>
            </div>
          </section>

          <section className="settings-section">
            <div>
              <h3>Voice</h3>
              <p className="muted small">
                Teacher replies and lessons can be read aloud with a natural neural voice. If the voice server is
                unreachable or you are offline, your browser&apos;s own English voice takes over automatically.
              </p>
            </div>
            <div className="settings-grid">
              <label className="field">
                <span>Teacher voice</span>
                <select
                  value={prefs.voice}
                  onChange={(e) => updatePrefs({ voice: e.target.value as VoicePreference })}
                >
                  {VOICE_OPTIONS.map((option) => (
                    <option key={option.id} value={option.id}>{option.label}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Speech speed</span>
                <select
                  value={String(prefs.speechRate)}
                  onChange={(e) => updatePrefs({ speechRate: Number(e.target.value) as SpeechRatePreference })}
                >
                  {SPEECH_RATE_OPTIONS.map((rate) => (
                    <option key={rate} value={String(rate)}>
                      {rate === 1 ? '1.0×' : `${rate}×`}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={prefs.autoSpeak}
                onChange={(e) => updatePrefs({ autoSpeak: e.target.checked })}
              />
              <span>
                <strong>Voice mode: auto-speak tutor replies and lessons</strong>
                <span className="muted small"> Off by default. When on, microphone questions send automatically and replies are read aloud.</span>
              </span>
            </label>
            <div>
              <button
                type="button"
                className={`btn btn-ghost btn-sm ${speakingKey === 'settings-voice-preview' ? 'is-speaking' : ''}`}
                onClick={() => {
                  if (speakingKey === 'settings-voice-preview') stopSpeech()
                  else speak('settings-voice-preview', 'Hello! This is how I will read your lessons and tutor replies. Entropy measures how energy spreads out.')
                }}
                aria-label={speakingKey === 'settings-voice-preview' ? 'Stop voice preview' : 'Test the selected voice'}
              >
                {speakingKey === 'settings-voice-preview'
                  ? <><Square size={12} fill="currentColor" /> Stop preview</>
                  : <><Volume2 size={14} /> Test voice</>}
              </button>
            </div>
          </section>

          <section className="settings-section">
            <div>
              <h3>Daily study goal</h3>
              <p className="muted small">Saved to {studentName}&apos;s learner profile.</p>
            </div>
            <div className="settings-inline-form">
              <label className="field settings-inline-field">
                <span>Minutes per day</span>
                <input
                  type="number"
                  min={5}
                  max={480}
                  step={5}
                  value={goalDraft}
                  onChange={(e) => { setGoalDraft(e.target.value); setGoalError(null) }}
                  onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void saveGoal() } }}
                  disabled={goalSaving}
                />
              </label>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void saveGoal()}
                disabled={goalSaving || goalDraft === String(dailyMinutes)}
              >
                {goalSaving ? <Loader2 size={14} className="spin" /> : null}
                {goalSaving ? 'Saving…' : 'Save goal'}
              </button>
            </div>
            {goalError && <p className="field-error" role="alert">{goalError}</p>}
          </section>

          <section className="settings-section">
            <div>
              <h3>AI connection</h3>
              <p className="muted small">Controls whether live AI generation is available.</p>
            </div>
            <div className={`settings-status ${live ? 'is-live' : ''}`}>
              <span className={`conn-dot ${live ? 'is-live' : ''}`} aria-hidden="true" />
              <div>
                <strong>{live ? 'AI connected' : 'Local mode'}</strong>
                <span className="muted small">
                  {live
                    ? 'Live AI generation is available for lessons, feedback, and questions.'
                    : 'Using offline fallbacks and authored course content.'}
                </span>
              </div>
            </div>
          </section>

          <section className="settings-section settings-danger-zone">
            <div>
              <h3>Local cache</h3>
              <p className="muted small">
                Clears saved preferences on this device only. Your courses, notes, and progress stay untouched.
              </p>
            </div>
            {!clearConfirm ? (
              <div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClearConfirm(true)}>
                  <Trash2 size={14} /> Clear local cache
                </button>
              </div>
            ) : (
              <div className="settings-confirm" role="alert">
                <span>Reset theme, voice, deck size, quiz length, and daily-goal drafts stored in this browser?</span>
                <div className="settings-confirm-actions">
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClearConfirm(false)}>
                    Cancel
                  </button>
                  <button type="button" className="btn btn-danger btn-sm" onClick={clearCache}>
                    <Trash2 size={14} /> Yes, clear cache
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
