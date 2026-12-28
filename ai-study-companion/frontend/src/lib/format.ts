import type { Citation } from '../types'

export function pct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '—'
  return `${Math.round(value * 100)}%`
}

export function clampPct(value: number | null | undefined): number {
  if (value == null || Number.isNaN(value)) return 0
  return Math.max(0, Math.min(100, Math.round(value * 100)))
}

export function locationLabel(location: Record<string, number | string> | undefined): string {
  if (!location) return 'source'
  if ('page' in location) return `Page ${location.page}`
  if ('slide' in location) return `Slide ${location.slide}`
  if ('image' in location) return `Image ${location.image}`
  if ('start' in location && 'end' in location) return `${location.start}s–${location.end}s`
  if ('start' in location) return `At ${location.start}s`
  return 'Source'
}

export function citationLabel(c: Citation): string {
  return `${c.source_title} · ${locationLabel(c.location)}`
}

export function shortDate(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function longDate(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
}

export function examCountdown(days: number | null | undefined): string {
  if (days == null) return 'No exam date'
  if (days < 0) return 'Exam passed'
  if (days === 0) return 'Exam today'
  if (days === 1) return 'Exam tomorrow'
  return `${days} days to exam`
}

export function masteryBand(value: number): 'low' | 'mid' | 'high' {
  if (value < 0.4) return 'low'
  if (value < 0.7) return 'mid'
  return 'high'
}

export function uid(prefix = 'id'): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`
}
