import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import {
  loadPreferences,
  VOICE_OPTIONS,
  type SpeechRatePreference,
  type VoicePreference,
} from '../lib/preferences'

/**
 * Shared speech playback helper for the whole app.
 *
 * 1. Preferred: POST /voice/speak (Edge TTS neural voices via the backend, free, no API key).
 * 2. Fallback: the browser's built-in window.speechSynthesis voice when the backend call
 *    fails, the browser is offline, or audio playback is blocked.
 *
 * Only one clip can play at a time. Starting new speech, clicking Stop, or navigating away
 * cancels any active audio and any in-flight synthesis request.
 */

const EDGE_RATE_BY_MULTIPLIER: Record<SpeechRatePreference, string> = {
  0.9: '-10%',
  1.0: '+0%',
  1.15: '+15%',
  1.25: '+25%',
}

export function rateToEdgePercent(rate: SpeechRatePreference): string {
  return EDGE_RATE_BY_MULTIPLIER[rate] ?? '+0%'
}

// ------------------------------------------------------------------ //
// Client-side text cleanup (used for the browser speechSynthesis fallback;
// the backend performs the same normalization for /voice/speak).
// ------------------------------------------------------------------ //

const LATEX_WORDS: [string, string][] = [
  ['\\leftrightarrow', 'corresponds to'], ['\\longrightarrow', 'to'], ['\\rightarrow', 'to'],
  ['\\Rightarrow', 'to'], ['\\Longrightarrow', 'to'], ['\\implies', 'to'], ['\\mapsto', 'maps to'],
  ['\\to', 'to'], ['\\leftarrow', 'to'], ['\\propto', 'proportional to'],
  ['\\approx', 'approximately'], ['\\neq', 'not equal to'], ['\\ne', 'not equal to'],
  ['\\leq', 'less than or equal to'], ['\\le', 'less than or equal to'],
  ['\\geq', 'greater than or equal to'], ['\\ge', 'greater than or equal to'],
  ['\\times', 'times'], ['\\cdot', 'times'], ['\\div', 'divided by'], ['\\pm', 'plus or minus'],
  ['\\infty', 'infinity'], ['\\partial', 'partial'], ['\\nabla', 'del'], ['\\sum', 'sum of'],
  ['\\prod', 'product of'], ['\\int', 'integral of'], ['\\circ', 'degrees'], ['\\degree', 'degrees'],
  ['\\dots', 'and so on'], ['\\ldots', 'and so on'], ['\\cdots', 'and so on'],
  ['\\ln', 'natural log'], ['\\log', 'log'], ['\\sin', 'sine'], ['\\cos', 'cosine'],
  ['\\tan', 'tangent'], ['\\exp', 'exponential'], ['\\lim', 'limit'], ['\\max', 'maximum'], ['\\min', 'minimum'],
  ['\\Delta', 'delta'], ['\\delta', 'delta'], ['\\alpha', 'alpha'], ['\\beta', 'beta'],
  ['\\gamma', 'gamma'], ['\\Gamma', 'gamma'], ['\\epsilon', 'epsilon'], ['\\varepsilon', 'epsilon'],
  ['\\zeta', 'zeta'], ['\\eta', 'eta'], ['\\theta', 'theta'], ['\\Theta', 'theta'],
  ['\\kappa', 'kappa'], ['\\lambda', 'lambda'], ['\\Lambda', 'lambda'], ['\\mu', 'mu'],
  ['\\nu', 'nu'], ['\\xi', 'xi'], ['\\pi', 'pi'], ['\\Pi', 'pi'], ['\\rho', 'rho'],
  ['\\sigma', 'sigma'], ['\\Sigma', 'sigma'], ['\\tau', 'tau'], ['\\phi', 'phi'],
  ['\\varphi', 'phi'], ['\\chi', 'chi'], ['\\psi', 'psi'], ['\\omega', 'omega'], ['\\Omega', 'omega'],
].sort((a, b) => b[0].length - a[0].length) as [string, string][]

const UNICODE_SPEECH: Record<string, string> = {
  'Δ': ' delta ', '∆': ' delta ', 'Ω': ' omega ', 'η': ' eta ', 'α': ' alpha ', 'β': ' beta ',
  'γ': ' gamma ', 'θ': ' theta ', 'λ': ' lambda ', 'ρ': ' rho ', 'σ': ' sigma ', 'τ': ' tau ',
  'φ': ' phi ', 'ω': ' omega ', 'ν': ' nu ', 'κ': ' kappa ', 'π': ' pi ', 'μ': ' mu ', 'µ': ' mu ',
  '≈': ' approximately ', '→': ' to ', '⇒': ' to ', '⟹': ' to ', '←': ' to ', '↔': ' corresponds to ',
  '≤': ' less than or equal to ', '≥': ' greater than or equal to ', '≠': ' not equal to ',
  '×': ' times ', '·': ' times ', '⋅': ' times ', '∙': ' times ', '÷': ' divided by ',
  '±': ' plus or minus ', '∞': ' infinity ', '∑': ' sum of ', '∫': ' integral of ', '√': ' square root of ',
  '∂': ' partial ', '∇': ' del ', '∝': ' proportional to ', '°': ' degrees ', '²': ' squared ',
  '³': ' cubed ', '−': ' minus ', '•': ' ', '–': ' - ', '—': ' - ',
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function replaceLatexForSpeech(input: string): string {
  let text = input
  for (let i = 0; i < 3; i += 1) {
    const updated = text
      .replace(/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, ' $1 over $2 ')
      .replace(/\\sqrt\s*\{([^{}]*)\}/g, ' square root of $1 ')
      .replace(/\\[dt]?frac\s*(\d)\s*(\d)/g, ' $1 over $2 ')
    if (updated === text) break
    text = updated
  }
  for (let i = 0; i < 2; i += 1) {
    const updated = text.replace(
      /\\(?:text|textrm|textbf|mathrm|mathbf|mathit|mathsf|operatorname|boldsymbol)\s*\{([^{}]*)\}/g,
      ' $1 ',
    )
    if (updated === text) break
    text = updated
  }
  text = text.replace(/\^\s*\{?\s*\\circ\s*\}?/g, ' degrees ')
  text = text.replace(/\\\\/g, ' \n ')
  text = text.replace(/\\(?:left|right|big|Big|bigg|Bigg)\b/g, ' ')
  text = text.replace(/\\(?:quad|qquad|,|;|:|!| )/g, ' ')
  text = text.replace(/\\%/g, ' percent ').replace(/\\&/g, ' and ')
  for (const [command, phrase] of LATEX_WORDS) {
    text = text.replace(new RegExp(`${escapeRegExp(command)}(?![A-Za-z])`, 'g'), ` ${phrase} `)
  }
  text = text.replace(/\\[A-Za-z]+\*?/g, ' ').replace(/\\/g, ' ')
  text = text
    .replace(/\^\s*\{?\s*2\s*\}?\s*/g, ' squared ')
    .replace(/\^\s*\{?\s*3\s*\}?\s*/g, ' cubed ')
    .replace(/\^\s*\{?\s*([^{}\s]+)\s*\}?\s*/g, ' to the power of $1 ')
    .replace(/_\s*\{?\s*([^{}\s]+)\s*\}?\s*/g, ' sub $1 ')
  text = text.replace(/\$+/g, ' ').replace(/[{}]/g, ' ')
  return text
}

export function speechTextFromMarkdown(markdown: string): string {
  let value = (markdown || '').replace(/\r\n?/g, '\n').replace(/\t/g, ' ')
  value = value.replace(/```[\s\S]*?```/g, ' ')
  value = replaceLatexForSpeech(value)
  value = value.replace(/[Δ∆Ωηαβγθλρστφωνκπμµ≈→⇒⟹←↔≤≥≠×·⋅∙÷±∞∑∫√∂∇∝°²³−•–—]/g, (ch) => UNICODE_SPEECH[ch] ?? ch)
  value = value
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\[\d+\]/g, ' ')
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/www\.\S+/g, ' ')
  value = value
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/__(.+?)__/g, '$1')
    .replace(/(^|[^\w*])\*([^*\n]+)\*(?![\w*])/g, '$1$2')
    .replace(/(^|[^\w_])_([^_\n]+)_(?![\w_])/g, '$1$2')
    .replace(/\*\*/g, ' ')
    .replace(/`/g, ' ')
  const lines: string[] = []
  for (const rawLine of value.split('\n')) {
    let line = rawLine
    if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) continue
    if (line.includes('|')) {
      if (/^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(line)) continue
      line = line.trim().replace(/^\|+|\|+$/g, '').replace(/\|/g, ', ')
    }
    line = line
      .replace(/^\s{0,3}#{1,6}\s*/, '')
      .replace(/^\s*>\s?/, '')
      .replace(/^\s*\[[ xX]\]\s*/, '')
      .replace(/^\s*[-*+]\s+/, '')
      .replace(/^\s*(\d+)[.)]\s+/, 'Step $1: ')
      .replace(/[ \t]+/g, ' ')
      .trim()
    if (line) lines.push(line)
  }
  return lines
    .join('\n')
    .replace(/\n{2,}/g, '\n')
    .replace(/[ \t]+/g, ' ')
    .replace(/[ \t]+([,.;:!?])/g, '$1')
    .replace(/([(\[])[ \t]+/g, '$1')
    .trim()
}

// ------------------------------------------------------------------ //
// Playback engine (single active clip; cancels cleanly)
// ------------------------------------------------------------------ //

interface ActivePlayback {
  token: number
  audio: HTMLAudioElement | null
  audioUrl: string | null
  abort: AbortController | null
  settle?: (ok: boolean) => void
}

let current: ActivePlayback | null = null
let tokenCounter = 0
let activeKey: string | null = null
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((listener) => {
    try { listener() } catch { /* ignore listener errors */ }
  })
}

function setActiveKey(key: string | null): void {
  if (activeKey === key) return
  activeKey = key
  emit()
}

export function stopSpeaking(): void {
  tokenCounter += 1
  const playback = current
  current = null
  if (playback) {
    try { playback.abort?.abort() } catch { /* ignore */ }
    playback.settle?.(false)
    if (playback.audio) {
      try {
        playback.audio.onended = null
        playback.audio.onerror = null
        playback.audio.pause()
        playback.audio.currentTime = 0
      } catch { /* ignore */ }
    }
    if (playback.audioUrl) {
      try { URL.revokeObjectURL(playback.audioUrl) } catch { /* ignore */ }
    }
  }
  try {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel()
  } catch { /* ignore */ }
  setActiveKey(null)
}

const FEMALE_HINTS = /(female|woman|aria|jenny|neerja|samantha|zira|susan|heera|swara|kavya|sonia|natasha|libby|michelle|emma|ava|allison|victoria|karen|moira|tessa|fiona|google us english|google uk english female)/i
const MALE_HINTS = /(male|man|guy|prabhat|madhur|david|mark|george|ryan|ravi|alex|daniel|fred|james|thomas|oliver|arthur|gordon|rishi|aaron|eddy|reed|rocko|grandpa|google uk english male)/i

function pickBrowserVoice(voiceId: VoicePreference): { voice: SpeechSynthesisVoice | null; lang: string } {
  const option = VOICE_OPTIONS.find((item) => item.id === voiceId) ?? VOICE_OPTIONS[0]
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return { voice: null, lang: option.language }
  let voices: SpeechSynthesisVoice[] = []
  try { voices = window.speechSynthesis.getVoices() || [] } catch { voices = [] }
  if (!voices.length) return { voice: null, lang: option.language }
  const english = voices.filter((voice) => /^en([-_]|$)/i.test(voice.lang || ''))
  const pool = english.length ? english : voices
  const wantLang = option.language.toLowerCase()
  const wantFemale = option.gender === 'Female'
  let best: SpeechSynthesisVoice | null = null
  let bestScore = -Infinity
  for (const voice of pool) {
    const name = `${voice.name || ''} ${voice.voiceURI || ''}`
    const lang = (voice.lang || '').replace('_', '-').toLowerCase()
    let score = 0
    if (lang === wantLang) score += 60
    else if (wantLang === 'en-in' && lang.startsWith('en-in')) score += 45
    else if (wantLang === 'en-us' && (lang === 'en-us' || lang === 'en')) score += 30
    else if (lang.startsWith('en')) score += 10
    if (wantFemale && FEMALE_HINTS.test(name)) score += 25
    if (!wantFemale && MALE_HINTS.test(name)) score += 25
    if (wantFemale && MALE_HINTS.test(name) && !FEMALE_HINTS.test(name)) score -= 20
    if (!wantFemale && FEMALE_HINTS.test(name) && !MALE_HINTS.test(name)) score -= 20
    if (/(natural|neural|online)/i.test(name)) score += 30
    if (/google/i.test(name)) score += 12
    if (voice.default) score += 4
    if (score > bestScore) { bestScore = score; best = voice }
  }
  return { voice: best, lang: best?.lang || option.language }
}

function speakWithBrowserSynth(
  token: number,
  text: string,
  voiceId: VoicePreference,
  speechRate: SpeechRatePreference,
): boolean {
  if (typeof window === 'undefined' || !('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') {
    return false
  }
  const clean = speechTextFromMarkdown(text)
  if (!clean) return false
  const synth = window.speechSynthesis
  const { voice, lang } = pickBrowserVoice(voiceId)
  const utterance = new SpeechSynthesisUtterance(clean)
  if (voice) utterance.voice = voice
  utterance.lang = lang
  utterance.rate = speechRate
  utterance.pitch = 1
  utterance.volume = 1
  const finish = () => {
    if (token !== tokenCounter || current?.token !== token) return
    current = null
    setActiveKey(null)
  }
  utterance.onend = finish
  utterance.onerror = finish
  current = { token, audio: null, audioUrl: null, abort: null }
  try {
    synth.cancel()
    synth.speak(utterance)
    return true
  } catch {
    finish()
    return false
  }
}

export interface SpeakOptions {
  voice?: VoicePreference
  rate?: SpeechRatePreference
  onError?: (message: string) => void
}

export async function speakText(key: string, text: string, options: SpeakOptions = {}): Promise<void> {
  stopSpeaking()
  const raw = (text || '').trim()
  if (!raw) return
  const prefs = loadPreferences()
  const voiceId = options.voice ?? prefs.voice
  const speechRate = options.rate ?? prefs.speechRate
  tokenCounter += 1
  const token = tokenCounter
  setActiveKey(key)

  const finish = () => {
    if (token !== tokenCounter) return
    if (current?.audioUrl) {
      try { URL.revokeObjectURL(current.audioUrl) } catch { /* ignore */ }
    }
    current = null
    setActiveKey(null)
  }

  // 1) Backend neural voice (Edge TTS). Skipped when the browser reports it is offline.
  const online = typeof navigator === 'undefined' || navigator.onLine !== false
  if (online) {
    const abort = new AbortController()
    const playback: ActivePlayback = { token, audio: null, audioUrl: null, abort }
    current = playback
    try {
      const blob = await api.speak(
        { text: raw, voice: voiceId, rate: rateToEdgePercent(speechRate) },
        abort.signal,
      )
      if (token !== tokenCounter) return
      const url = URL.createObjectURL(blob)
      playback.audioUrl = url
      const audio = new Audio(url)
      audio.preload = 'auto'
      playback.audio = audio
      const played = await new Promise<boolean>((resolve) => {
        let settled = false
        const done = (ok: boolean) => {
          if (settled) return
          settled = true
          playback.settle = undefined
          resolve(ok)
        }
        playback.settle = done
        audio.onended = () => done(true)
        audio.onerror = () => done(false)
        audio.play().catch(() => done(false))
      })
      if (token !== tokenCounter) return
      if (played) {
        finish()
        return
      }
      try { audio.pause() } catch { /* ignore */ }
      try { URL.revokeObjectURL(url) } catch { /* ignore */ }
      if (current === playback) current = null
    } catch (err) {
      if (token !== tokenCounter || (err as { name?: string })?.name === 'AbortError') return
      const playbackNow = current
      if (playbackNow?.audioUrl) {
        try { URL.revokeObjectURL(playbackNow.audioUrl) } catch { /* ignore */ }
      }
      if (current === playback) current = null
    }
  }
  if (token !== tokenCounter) return

  // 2) Offline / backend unavailable fallback: browser speechSynthesis.
  const started = speakWithBrowserSynth(token, raw, voiceId, speechRate)
  if (!started) {
    finish()
    options.onError?.('Voice playback is not available in this browser.')
  }
}

export function useSpeech() {
  const [active, setActive] = useState<string | null>(activeKey)

  useEffect(() => {
    const listener = () => setActive(activeKey)
    listeners.add(listener)
    listener()
    return () => { listeners.delete(listener) }
  }, [])

  const speak = useCallback((key: string, text: string, options?: SpeakOptions) => {
    void speakText(key, text, options)
  }, [])

  const stop = useCallback(() => {
    stopSpeaking()
  }, [])

  return { active, speaking: active !== null, speak, stop }
}
