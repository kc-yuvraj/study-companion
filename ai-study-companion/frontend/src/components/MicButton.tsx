import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, Mic, RefreshCw, Square, Trash2, X } from 'lucide-react'

interface MicButtonProps {
  onTranscript: (text: string) => void
  onError?: (message: string) => void
  language?: string
  label?: string
  disabled?: boolean
  className?: string
}

type SpeechResultLike = { isFinal: boolean; 0: { transcript: string } }
type SpeechEventLike = { resultIndex: number; results: ArrayLike<SpeechResultLike> }
type SpeechRecognitionLike = {
  lang: string
  continuous: boolean
  interimResults: boolean
  maxAlternatives: number
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((event: SpeechEventLike) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
}

function getRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike
    webkitSpeechRecognition?: new () => SpeechRecognitionLike
  }
  return w.SpeechRecognition || w.webkitSpeechRecognition || null
}

function friendlySpeechError(error?: string): string {
  if (error === 'not-allowed' || error === 'service-not-allowed') {
    return 'Microphone permission was blocked. Allow microphone access in your browser, or type instead.'
  }
  if (error === 'no-speech') return 'No speech was detected. Try again, or type instead.'
  if (error === 'audio-capture') return 'No microphone was found. Check your device, or type instead.'
  if (error === 'network') return 'Speech recognition needs a network connection in this browser. Try again, or type instead.'
  if (error === 'aborted') return ''
  return 'Voice input could not start in this browser. You can still type.'
}

export function MicButton({
  onTranscript, onError, language = 'en-IN', label = 'Voice input',
  disabled = false, className = '',
}: MicButtonProps) {
  const [open, setOpen] = useState(false)
  const [listening, setListening] = useState(false)
  const [finalText, setFinalText] = useState('')
  const [interimText, setInterimText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [supported, setSupported] = useState(true)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const finalRef = useRef('')
  const interimRef = useRef('')

  const stopRecognition = useCallback((abort = false) => {
    const rec = recognitionRef.current
    if (!rec) return
    try {
      if (abort) rec.abort()
      else rec.stop()
    } catch { /* ignore */ }
  }, [])

  useEffect(() => () => {
    try { recognitionRef.current?.abort() } catch { /* ignore */ }
  }, [])

  // Close on Escape while the preview is open.
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        stopRecognition(true)
        setListening(false)
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, stopRecognition])

  const fail = (message: string) => {
    setError(message)
    setListening(false)
    if (message) onError?.(message)
  }

  const start = () => {
    const Ctor = getRecognitionCtor()
    if (!Ctor) {
      setSupported(false)
      setOpen(true)
      fail('Voice input needs Chrome or Edge. You can still type.')
      return
    }
    setSupported(true)
    setOpen(true)
    setError(null)
    setFinalText('')
    setInterimText('')
    finalRef.current = ''
    interimRef.current = ''
    try {
      const rec = new Ctor()
      rec.lang = language
      rec.continuous = true
      rec.interimResults = true
      rec.maxAlternatives = 1
      rec.onresult = (event) => {
        let finalChunk = ''
        let interimChunk = ''
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const result = event.results[i]
          const text = result?.[0]?.transcript ?? ''
          if (result.isFinal) finalChunk += `${text} `
          else interimChunk += text
        }
        if (finalChunk) {
          finalRef.current = `${finalRef.current}${finalChunk}`.replace(/\s+/g, ' ').trimStart()
          setFinalText(finalRef.current)
        }
        interimRef.current = interimChunk.trim()
        setInterimText(interimRef.current)
      }
      rec.onerror = (event) => {
        const msg = friendlySpeechError(event.error)
        if (msg) fail(msg)
        setListening(false)
      }
      rec.onend = () => {
        setListening(false)
        const combined = `${finalRef.current} ${interimRef.current}`.trim()
        if (combined && !finalRef.current.trim()) {
          // Some browsers end without marking the last chunk final; keep it as editable draft.
          finalRef.current = combined
          setFinalText(combined)
          setInterimText('')
        }
        if (!combined) {
          setError((cur) => cur || 'No speech was detected. Try again, or type instead.')
        }
      }
      recognitionRef.current = rec
      rec.start()
      setListening(true)
    } catch {
      fail('Voice input could not start in this browser. You can still type.')
    }
  }

  const stop = () => {
    stopRecognition(false)
    setListening(false)
    // If the browser is slow to fire onend, still keep any interim text available for editing.
    setTimeout(() => {
      setFinalText((cur) => {
        if (cur.trim()) return cur
        const combined = `${finalRef.current} ${interimRef.current}`.trim()
        return combined
      })
      setInterimText('')
    }, 200)
  }

  const discard = () => {
    stopRecognition(true)
    setListening(false)
    setOpen(false)
    setError(null)
    setFinalText('')
    setInterimText('')
    finalRef.current = ''
    interimRef.current = ''
  }

  const retry = () => {
    stopRecognition(true)
    setOpen(false)
    setError(null)
    // Start a fresh recognition after the old instance is aborted.
    setTimeout(() => start(), 60)
  }

  const insert = () => {
    const text = (finalText || interimRef.current).replace(/\s+/g, ' ').trim()
    if (!text) return
    onTranscript(text)
    discard()
  }

  const liveText = `${finalText}${finalText && interimText ? ' ' : ''}${interimText}`.trim()
  const draft = finalText.trim() || liveText
  const canInsert = !listening && draft.length > 0

  const panel = open ? createPortal(
    <div className="voice-backdrop" role="presentation" onMouseDown={() => { if (!listening) discard() }}>
      <div
        className="voice-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Voice input"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="voice-panel-head">
          <div className={`voice-status ${listening ? 'is-listening' : ''}`}>
            <span className="voice-status-dot" />
            <strong>{listening ? 'Listening…' : error ? 'Voice input problem' : 'Review transcript'}</strong>
          </div>
          <button className="icon-btn" type="button" onClick={discard} aria-label="Close voice input">
            <X size={17} />
          </button>
        </div>

        {supported ? (
          listening ? (
            <div className="voice-live" aria-live="polite">
              {liveText || <span className="muted">Start speaking. Your words will appear here.</span>}
            </div>
          ) : (
            <textarea
              className="voice-draft"
              value={finalText}
              onChange={(e) => {
                setFinalText(e.target.value)
                finalRef.current = e.target.value
                if (error) setError(null)
              }}
              placeholder="Your transcript will appear here. You can edit it before inserting."
              rows={4}
              autoFocus
            />
          )
        ) : (
          <div className="voice-live is-error">{error}</div>
        )}

        {error && supported && <p className="voice-error" role="alert">{error}</p>}
        {!listening && !error && supported && (
          <p className="voice-hint">Edit anything that was misheard. Nothing is added until you press Insert.</p>
        )}

        <div className="voice-actions">
          {listening ? (
            <button className="btn btn-primary" type="button" onClick={stop}>
              <Square size={14} fill="currentColor" /> Stop
            </button>
          ) : (
            <button className="btn btn-primary" type="button" onClick={insert} disabled={!canInsert}>
              <Check size={15} /> Insert
            </button>
          )}
          <button className="btn btn-ghost" type="button" onClick={retry}>
            <RefreshCw size={14} /> Retry
          </button>
          <button className="btn btn-ghost" type="button" onClick={discard}>
            <Trash2 size={14} /> Discard
          </button>
        </div>
      </div>
    </div>,
    document.body,
  ) : null

  return (
    <>
      <button
        type="button"
        className={`mic-button ${listening ? 'is-listening' : ''} ${className}`}
        onClick={() => { if (disabled) return; if (listening) stop(); else start() }}
        title={listening ? 'Stop listening' : `${label} (Chrome/Edge)`}
        aria-label={listening ? 'Stop voice input' : label}
        aria-pressed={listening}
        disabled={disabled}
      >
        {listening ? <Square size={14} fill="currentColor" /> : <Mic size={17} />}
        {listening && <span>Listening…</span>}
      </button>
      {panel}
    </>
  )
}
