import { useEffect, useRef, useState } from 'react'
import { Mic, Square } from 'lucide-react'

interface MicButtonProps {
  onTranscript: (text: string) => void
  onError?: (message: string) => void
  language?: string
  label?: string
  disabled?: boolean
  className?: string
}

type SpeechRecognitionLike = {
  lang: string
  continuous: boolean
  interimResults: boolean
  maxAlternatives: number
  start: () => void
  stop: () => void
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
}

export function MicButton({
  onTranscript, onError, language = 'en-IN', label = 'Voice input',
  disabled = false, className = '',
}: MicButtonProps) {
  const [listening, setListening] = useState(false)
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)

  useEffect(() => () => {
    try { recognitionRef.current?.stop() } catch { /* ignore */ }
  }, [])

  const toggle = () => {
    if (disabled) return
    if (listening) {
      try { recognitionRef.current?.stop() } catch { /* ignore */ }
      setListening(false)
      return
    }
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike
      webkitSpeechRecognition?: new () => SpeechRecognitionLike
    }
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition
    if (!Ctor) {
      onError?.('Voice input needs Chrome or Edge. You can still type.')
      return
    }
    try {
      const rec = new Ctor()
      rec.lang = language
      rec.continuous = false
      rec.interimResults = false
      rec.maxAlternatives = 1
      rec.onresult = (event) => {
        let text = ''
        for (let i = 0; i < event.results.length; i += 1) {
          text += event.results[i][0]?.transcript ?? ''
        }
        const clean = text.trim()
        if (clean) onTranscript(clean)
      }
      rec.onerror = (event) => {
        setListening(false)
        const err = event.error || 'unknown'
        if (err === 'not-allowed' || err === 'service-not-allowed') {
          onError?.('Microphone permission was blocked. Allow microphone access or type instead.')
        } else if (err !== 'aborted' && err !== 'no-speech') {
          onError?.('Voice input did not work. Check your microphone or type instead.')
        }
      }
      rec.onend = () => setListening(false)
      recognitionRef.current = rec
      rec.start()
      setListening(true)
    } catch {
      setListening(false)
      onError?.('Voice input could not start in this browser. You can still type.')
    }
  }

  return (
    <button
      type="button"
      className={`mic-button ${listening ? 'is-listening' : ''} ${className}`}
      onClick={toggle}
      title={listening ? 'Stop listening' : `${label} (Chrome/Edge)`}
      aria-label={listening ? 'Stop voice input' : label}
      aria-pressed={listening}
      disabled={disabled}
    >
      {listening ? <Square size={16} fill="currentColor" /> : <Mic size={18} />}
      {listening && <span className="mic-pulse">Listening…</span>}
    </button>
  )
}
