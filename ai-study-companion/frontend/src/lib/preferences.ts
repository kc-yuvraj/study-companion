import { useEffect, useState } from 'react'

export type ThemePreference = 'light' | 'dark' | 'system'
export type FlashcardDeckPreference = 8 | 15 | 30 | 'all'
export type VoicePreference =
  | 'en-IN-NeerjaExpressiveNeural'
  | 'en-IN-PrabhatNeural'
  | 'en-US-AriaNeural'
  | 'en-US-GuyNeural'
export type SpeechRatePreference = 0.9 | 1.0 | 1.15 | 1.25

export interface VoiceOption {
  id: VoicePreference
  label: string
  language: 'en-IN' | 'en-US'
  gender: 'Female' | 'Male'
}

export interface AppPreferences {
  theme: ThemePreference
  flashcardDeck: FlashcardDeckPreference
  quizLength: number
  autoSpeak: boolean
  voice: VoicePreference
  speechRate: SpeechRatePreference
}

export const FLASHCARD_DECK_OPTIONS: FlashcardDeckPreference[] = [8, 15, 30, 'all']
export const QUIZ_LENGTH_OPTIONS = [3, 5, 8, 10]
export const VOICE_OPTIONS: VoiceOption[] = [
  { id: 'en-IN-NeerjaExpressiveNeural', label: 'India English · Female (Neerja, expressive)', language: 'en-IN', gender: 'Female' },
  { id: 'en-IN-PrabhatNeural', label: 'India English · Male (Prabhat)', language: 'en-IN', gender: 'Male' },
  { id: 'en-US-AriaNeural', label: 'US English · Female (Aria)', language: 'en-US', gender: 'Female' },
  { id: 'en-US-GuyNeural', label: 'US English · Male (Guy)', language: 'en-US', gender: 'Male' },
]
export const SPEECH_RATE_OPTIONS: SpeechRatePreference[] = [0.9, 1.0, 1.15, 1.25]

const STORAGE_KEY = 'study-companion:preferences'
const PREFERENCES_EVENT = 'study-companion:preferences-changed'

export const DEFAULT_PREFERENCES: AppPreferences = {
  theme: 'system',
  flashcardDeck: 8,
  quizLength: 5,
  autoSpeak: false,
  voice: 'en-IN-NeerjaExpressiveNeural',
  speechRate: 1.0,
}

let themeListenerAttached = false

function isDarkScheme(): boolean {
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches
  } catch {
    return false
  }
}

function normalizePreferences(raw: unknown): AppPreferences {
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_PREFERENCES }
  const value = raw as Partial<Record<keyof AppPreferences, unknown>>
  const theme: ThemePreference = value.theme === 'light' || value.theme === 'dark' || value.theme === 'system'
    ? value.theme
    : DEFAULT_PREFERENCES.theme
  const deckRaw = value.flashcardDeck
  const flashcardDeck: FlashcardDeckPreference = deckRaw === 'all' || deckRaw === 8 || deckRaw === 15 || deckRaw === 30
    ? deckRaw
    : DEFAULT_PREFERENCES.flashcardDeck
  const quizRaw = Number(value.quizLength)
  const quizLength = QUIZ_LENGTH_OPTIONS.includes(quizRaw) ? quizRaw : DEFAULT_PREFERENCES.quizLength
  const autoSpeak = value.autoSpeak === true
  const voice = VOICE_OPTIONS.some((option) => option.id === value.voice)
    ? value.voice as VoicePreference
    : DEFAULT_PREFERENCES.voice
  const rateRaw = Number(value.speechRate)
  const speechRate = SPEECH_RATE_OPTIONS.includes(rateRaw as SpeechRatePreference)
    ? rateRaw as SpeechRatePreference
    : DEFAULT_PREFERENCES.speechRate
  return { theme, flashcardDeck, quizLength, autoSpeak, voice, speechRate }
}

export function loadPreferences(): AppPreferences {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULT_PREFERENCES }
    return normalizePreferences(JSON.parse(raw))
  } catch {
    return { ...DEFAULT_PREFERENCES }
  }
}

export function applyTheme(theme: ThemePreference): void {
  if (typeof document === 'undefined') return
  const resolve = () => {
    const resolved = theme === 'system' ? (isDarkScheme() ? 'dark' : 'light') : theme
    document.documentElement.dataset.theme = resolved
    document.documentElement.style.colorScheme = resolved
  }
  resolve()
  if (!themeListenerAttached) {
    try {
      const media = window.matchMedia('(prefers-color-scheme: dark)')
      const onChange = () => applyTheme(loadPreferences().theme)
      if (typeof media.addEventListener === 'function') media.addEventListener('change', onChange)
      else if (typeof media.addListener === 'function') media.addListener(onChange)
      themeListenerAttached = true
    } catch {
      themeListenerAttached = true
    }
  }
}

export function savePreferences(next: AppPreferences): void {
  const normalized = normalizePreferences(next)
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(normalized))
  } catch {
    /* localStorage may be unavailable; preferences still apply in memory */
  }
  applyTheme(normalized.theme)
  window.dispatchEvent(new CustomEvent<AppPreferences>(PREFERENCES_EVENT, { detail: normalized }))
}

export function clearAppLocalCache(): AppPreferences {
  try {
    const keys: string[] = []
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i)
      if (key && key.startsWith('study-companion')) keys.push(key)
    }
    keys.forEach((key) => window.localStorage.removeItem(key))
  } catch {
    /* ignore storage access errors */
  }
  const defaults = { ...DEFAULT_PREFERENCES }
  applyTheme(defaults.theme)
  window.dispatchEvent(new CustomEvent<AppPreferences>(PREFERENCES_EVENT, { detail: defaults }))
  return defaults
}

export function usePreferences(): [AppPreferences, (patch: Partial<AppPreferences>) => void] {
  const [prefs, setPrefs] = useState<AppPreferences>(() => loadPreferences())

  useEffect(() => {
    const sync = (event?: Event) => {
      if (event instanceof CustomEvent && event.detail) {
        setPrefs(normalizePreferences(event.detail))
      } else {
        setPrefs(loadPreferences())
      }
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY || event.key === null) sync()
    }
    window.addEventListener(PREFERENCES_EVENT, sync)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(PREFERENCES_EVENT, sync)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const update = (patch: Partial<AppPreferences>) => {
    const current = loadPreferences()
    const next = normalizePreferences({ ...current, ...patch })
    savePreferences(next)
    setPrefs(next)
  }

  return [prefs, update]
}
