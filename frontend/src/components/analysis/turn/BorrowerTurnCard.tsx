'use client'
import { useState } from 'react'
import type { AnalysisTurn, Segment, VoiceFeature } from '@/lib/types'
import { getEmotionStyle, FEATURE_KEYS } from '@/lib/utils'
import { FeatureBars } from './FeatureBars'

interface Props {
  turn: AnalysisTurn
  segment: Segment
  voiceFeature: VoiceFeature | null
  normalisedFeature: Record<string, number> | null
}

export function BorrowerTurnCard({ turn, segment, voiceFeature, normalisedFeature }: Props) {
  const [expanded, setExpanded] = useState(false)
  const emotionStyle = getEmotionStyle(turn.emotion)

  return (
    <div
      className={`
        border rounded-lg border-l-4 bg-white transition-shadow
        ${emotionStyle.leftBorder} ${emotionStyle.border}
        ${turn.distress_flag ? 'ring-1 ring-red-300' : ''}
      `}
    >
      <button
        className="w-full flex items-center gap-3 px-4 py-3 text-left"
        onClick={() => setExpanded(e => !e)}
      >
        <span className="text-xs font-semibold text-blue-600 uppercase tracking-wide shrink-0 w-20">
          Borrower
        </span>
        <span className="text-sm text-slate-800 flex-1 min-w-0 truncate">{segment.text}</span>
        {turn.distress_flag && <span title="Distress escalation">🚨</span>}
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium shrink-0 ${emotionStyle.bg} ${emotionStyle.text}`}>
          {turn.emotion}
        </span>
        <span className="text-slate-300 text-xs shrink-0">{segment.start_time}</span>
        <span className="text-slate-400 text-sm shrink-0">{expanded ? '▲' : '▼'}</span>
      </button>

      {expanded && (
        <div className="px-4 pb-4 border-t border-slate-100 pt-3 flex flex-col gap-3">
          <p className="text-xs text-slate-500 italic">{turn.rationale}</p>

          {segment.audio_flag && (
            <span className="text-xs bg-amber-50 text-amber-700 border border-amber-200 px-2 py-1 rounded">
              ⚑ {segment.audio_flag}
            </span>
          )}

          {voiceFeature && normalisedFeature && (
            <div>
              <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Voice Features</div>
              <FeatureBars
                normalised={normalisedFeature}
                raw={Object.fromEntries(FEATURE_KEYS.map(k => [k, voiceFeature[k] as number]))}
              />
            </div>
          )}

          <div className={`text-xs px-3 py-2 rounded-md ${emotionStyle.bg} ${emotionStyle.text} border ${emotionStyle.border}`}>
            💬 {turn.agent_guidance}
          </div>
        </div>
      )}
    </div>
  )
}
