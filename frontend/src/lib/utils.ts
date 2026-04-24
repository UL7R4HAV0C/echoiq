import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'
import type { VoiceFeature } from './types'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export const EMOTION_HEX: Record<string, string> = {
  Frustration: '#f59e0b',
  Distress:    '#ef4444',
  Hostility:   '#dc2626',
  Avoidance:   '#f97316',
  Shame:       '#8b5cf6',
  Cooperation: '#22c55e',
  Confusion:   '#06b6d4',
  Relief:      '#10b981',
  Resignation: '#6b7280',
  Deception:   '#b91c1c',
}

export const EMOTION_STYLE: Record<string, { bg: string; text: string; border: string; leftBorder: string }> = {
  Frustration: { bg: 'bg-amber-50',   text: 'text-amber-700',   border: 'border-amber-200',  leftBorder: 'border-l-amber-400' },
  Distress:    { bg: 'bg-red-50',     text: 'text-red-700',     border: 'border-red-200',    leftBorder: 'border-l-red-500' },
  Hostility:   { bg: 'bg-red-50',     text: 'text-red-800',     border: 'border-red-300',    leftBorder: 'border-l-red-700' },
  Avoidance:   { bg: 'bg-orange-50',  text: 'text-orange-700',  border: 'border-orange-200', leftBorder: 'border-l-orange-400' },
  Shame:       { bg: 'bg-purple-50',  text: 'text-purple-700',  border: 'border-purple-200', leftBorder: 'border-l-purple-400' },
  Cooperation: { bg: 'bg-green-50',   text: 'text-green-700',   border: 'border-green-200',  leftBorder: 'border-l-green-500' },
  Confusion:   { bg: 'bg-cyan-50',    text: 'text-cyan-700',    border: 'border-cyan-200',   leftBorder: 'border-l-cyan-400' },
  Relief:      { bg: 'bg-emerald-50', text: 'text-emerald-700', border: 'border-emerald-200',leftBorder: 'border-l-emerald-500' },
  Resignation: { bg: 'bg-gray-50',    text: 'text-gray-600',    border: 'border-gray-200',   leftBorder: 'border-l-gray-400' },
  Deception:   { bg: 'bg-red-50',     text: 'text-red-700',     border: 'border-red-200',    leftBorder: 'border-l-red-600' },
}

export function getEmotionStyle(emotion: string) {
  return EMOTION_STYLE[emotion] ?? { bg: 'bg-gray-50', text: 'text-gray-600', border: 'border-gray-200', leftBorder: 'border-l-gray-300' }
}

export const FEATURE_META: Record<string, { label: string; unit: string; decimals: number }> = {
  pitch_variance:   { label: 'Pitch Variance',  unit: 'Hz',   decimals: 1 },
  speech_rate:      { label: 'Speech Rate',      unit: 'wps',  decimals: 1 },
  pause_frequency:  { label: 'Pause Frequency',  unit: '/sec', decimals: 2 },
  voice_tremor:     { label: 'Voice Tremor',     unit: '',     decimals: 3 },
  volume_shift:     { label: 'Volume Shift',     unit: '',     decimals: 3 },
  silence_fraction: { label: 'Silence',          unit: '',     decimals: 2 },
}

export const FEATURE_LABELS: Record<string, string> = Object.fromEntries(
  Object.entries(FEATURE_META).map(([k, v]) => [k, v.label])
)

export const FEATURE_KEYS = Object.keys(FEATURE_META) as (keyof Omit<VoiceFeature, 'turn_index'>)[]

export function normaliseFeatures(features: VoiceFeature[]): Array<Record<string, number>> {
  const maxes = Object.fromEntries(
    FEATURE_KEYS.map(k => [k, Math.max(...features.map(f => f[k] as number), 0.001)])
  )
  return features.map(f =>
    Object.fromEntries(FEATURE_KEYS.map(k => [k, (f[k] as number) / maxes[k]]))
  )
}

export const CONFIDENCE_STYLE: Record<string, { bg: string; text: string }> = {
  low:    { bg: 'bg-gray-100',   text: 'text-gray-500' },
  medium: { bg: 'bg-amber-100',  text: 'text-amber-700' },
  high:   { bg: 'bg-green-100',  text: 'text-green-700' },
}

export const SENTIMENT_STYLE: Record<string, { bg: string; text: string }> = {
  Positive: { bg: 'bg-green-50',  text: 'text-green-700' },
  Negative: { bg: 'bg-red-50',    text: 'text-red-700' },
  Neutral:  { bg: 'bg-gray-50',   text: 'text-gray-600' },
  Mixed:    { bg: 'bg-amber-50',  text: 'text-amber-700' },
}
