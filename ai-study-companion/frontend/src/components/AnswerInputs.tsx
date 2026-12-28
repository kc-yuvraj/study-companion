import { useState } from 'react'
import { MicButton } from './MicButton'
import { normalizeNumericInput, toSuperscript } from '../lib/math'

export interface NumericParts {
  mantissa: string
  exponent: string
  unit: string
}

export const emptyNumeric = (): NumericParts => ({ mantissa: '', exponent: '', unit: '' })

export function numericAnswerString(parts: NumericParts): string {
  const m = normalizeNumericInput(parts.mantissa).replace(/\s+/g, '')
  const e = normalizeNumericInput(parts.exponent).replace(/\s+/g, '')
  const u = parts.unit.trim()
  if (!m) return ''
  const number = e ? `${m}e${e}` : m
  return u ? `${number} ${u}` : number
}

export function numericPreview(parts: NumericParts): string {
  const m = normalizeNumericInput(parts.mantissa)
  const e = normalizeNumericInput(parts.exponent)
  const u = parts.unit.trim()
  if (!m) return 'Enter a value to preview'
  const base = e ? `${m} × 10${toSuperscript(e)}` : m
  return u ? `${base} ${u}` : base
}

export function NumericFields({
  parts, onChange, expectedUnit, disabled = false,
}: {
  parts: NumericParts
  onChange: (parts: NumericParts) => void
  expectedUnit?: string | null
  disabled?: boolean
}) {
  const exp = normalizeNumericInput(parts.exponent)
  return (
    <div className="numeric-fields">
      <div className="numeric-row">
        <label className="field field-mantissa">
          <span>Value</span>
          <input
            value={parts.mantissa}
            onChange={(e) => onChange({ ...parts, mantissa: e.target.value })}
            placeholder="e.g. 4.0 or 1,000"
            inputMode="decimal"
            disabled={disabled}
            aria-label="Numerical value"
          />
        </label>
        <span className="times-ten" aria-hidden="true">
          × 10{exp ? <sup>{exp.replace('-', '−')}</sup> : <sup className="exp-placeholder">n</sup>}
        </span>
        <label className="field field-exponent">
          <span>Power of 10 <em>optional</em></span>
          <input
            value={parts.exponent}
            onChange={(e) => onChange({ ...parts, exponent: e.target.value })}
            placeholder="e.g. -19"
            inputMode="numeric"
            disabled={disabled}
            aria-label="Power of ten exponent (optional)"
          />
        </label>
        <label className="field field-unit">
          <span>Unit {expectedUnit ? <em>required</em> : null}</span>
          <input
            value={parts.unit}
            onChange={(e) => onChange({ ...parts, unit: e.target.value })}
            placeholder={expectedUnit ? `e.g. ${expectedUnit}` : 'unit'}
            disabled={disabled}
            aria-label="Unit"
          />
        </label>
      </div>
      <div className="numeric-preview">
        <span>Preview:</span> <strong>{numericPreview(parts)}</strong>
        {expectedUnit && <span className="unit-hint">Expected unit: {expectedUnit}</span>}
      </div>
    </div>
  )
}

export function ShortAnswerField({
  value, onChange, onTranscript, onSubmit, disabled = false, placeholder = 'Write your answer in your own words…',
}: {
  value: string
  onChange: (v: string) => void
  onTranscript: (t: string) => void
  onSubmit?: () => void
  disabled?: boolean
  placeholder?: string
}) {
  const [micError, setMicError] = useState<string | null>(null)
  return (
    <div className="short-answer-field">
      <textarea
        className="answer-textarea"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
            e.preventDefault()
            if (!disabled) onSubmit?.()
          }
        }}
        placeholder={placeholder}
        rows={5}
        disabled={disabled}
      />
      <div className="textarea-tools">
        <span className="muted small">
          Type, or use the microphone and review the transcript before inserting.{onSubmit ? ' Ctrl+Enter / Cmd+Enter submits.' : ''}
        </span>
        <MicButton
          disabled={disabled}
          label="Dictate your answer"
          onError={(message) => setMicError(message || null)}
          onTranscript={(text) => {
            setMicError(null)
            onTranscript(text)
          }}
        />
      </div>
      {micError && <p className="field-error" role="alert">{micError}</p>}
    </div>
  )
}
