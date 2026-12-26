import { Mic } from 'lucide-react'
import { MicButton } from './MicButton'

export interface NumericParts {
  mantissa: string
  exponent: string
  unit: string
}

export const emptyNumeric = (): NumericParts => ({ mantissa: '', exponent: '', unit: '' })

export function numericAnswerString(parts: NumericParts): string {
  const m = parts.mantissa.trim().replace(',', '.')
  const e = parts.exponent.trim().replace(',', '.')
  const u = parts.unit.trim()
  if (!m) return ''
  const number = e ? `${m}e${e}` : m
  return u ? `${number} ${u}` : number
}

export function numericPreview(parts: NumericParts): string {
  const m = parts.mantissa.trim()
  const e = parts.exponent.trim()
  const u = parts.unit.trim()
  if (!m) return 'Enter a value to preview'
  const base = e ? `${m} × 10^${e}` : m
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
  return (
    <div className="numeric-fields">
      <div className="numeric-row">
        <label className="field field-mantissa">
          <span>Value</span>
          <input
            value={parts.mantissa}
            onChange={(e) => onChange({ ...parts, mantissa: e.target.value })}
            placeholder="e.g. 4.0"
            inputMode="decimal"
            disabled={disabled}
            aria-label="Numerical value"
          />
        </label>
        <span className="times-ten">× 10<sup>^</sup></span>
        <label className="field field-exponent">
          <span>Exponent <em>optional</em></span>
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
        <span>Will submit:</span> <strong>{numericPreview(parts)}</strong>
        {expectedUnit && <span className="unit-hint">Expected unit: {expectedUnit}</span>}
      </div>
    </div>
  )
}

export function ShortAnswerField({
  value, onChange, onTranscript, disabled = false, placeholder = 'Write your answer in your own words…',
}: {
  value: string
  onChange: (v: string) => void
  onTranscript: (t: string) => void
  disabled?: boolean
  placeholder?: string
}) {
  return (
    <div className="short-answer-field">
      <textarea
        className="answer-textarea"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        rows={5}
        disabled={disabled}
      />
      <div className="textarea-tools">
        <span className="muted small"><Mic size={13} /> Speak or type — your words are enough.</span>
        <MicButton onTranscript={onTranscript} disabled={disabled} label="Dictate your answer" />
      </div>
    </div>
  )
}
