import { useState } from 'react'
import { ChevronDown, ChevronUp, AlertTriangle } from 'lucide-react'
import type { AnalysisTurn, Segment, VoiceFeature } from '@/lib/types'
import { getEmotionStyle, FEATURE_KEYS } from '@/lib/utils'
import { FeatureBars } from './FeatureBars'

interface Props {
  turn: AnalysisTurn
  segment: Segment
  voiceFeature: VoiceFeature | null
  normalisedFeature: Record<string, number> | null
}

export function BorrowerTurnCard({ turn, segment, voiceFeature }: Props) {
  const [expanded, setExpanded] = useState(false)
  const emotionStyle = getEmotionStyle(turn.emotion)

  return (
    <div className={[
      'border rounded-lg border-l-4 bg-white transition-shadow',
      emotionStyle.leftBorder, emotionStyle.border,
      turn.distress_flag ? 'ring-1 ring-red-300' : '',
    ].join(' ')}>
      {/* Collapsed header — clickable */}
      <button
        className="w-full flex items-center gap-3 px-5 py-3.5 text-left"
        onClick={() => setExpanded(e => !e)}
      >
        <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide shrink-0 w-14">
          Turn {turn.turn_index}
        </span>
        <span className="text-sm text-slate-800 flex-1 min-w-0 truncate">{segment.text}</span>
        {turn.distress_flag && (
          <AlertTriangle className="w-4 h-4 text-red-500 shrink-0" />
        )}
        <span className={`text-xs px-2.5 py-1 rounded-full font-medium shrink-0 ${emotionStyle.bg} ${emotionStyle.text}`}>
          {turn.emotion}
        </span>
        <span className="text-slate-300 text-xs shrink-0">{segment.start_time}</span>
        {expanded
          ? <ChevronUp className="w-4 h-4 text-slate-400 shrink-0" />
          : <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
        }
      </button>

      {/* Agent guidance — always visible */}
      <div className={`px-5 py-2.5 border-t border-slate-100 flex items-start gap-2 ${emotionStyle.bg}`}>
        <span className={`text-xs font-semibold shrink-0 mt-px ${emotionStyle.text}`}>Recommendation</span>
        <span className="text-xs text-slate-700 leading-relaxed">{turn.agent_guidance}</span>
      </div>

      {/* Expanded detail */}
      {expanded && (
        <div className="px-5 pb-5 border-t border-slate-100 pt-4 flex flex-col gap-3">
          <p className="text-xs text-slate-500 italic">{turn.rationale}</p>
          {segment.audio_flag && (
            <span className="text-xs bg-amber-50 text-amber-700 border border-amber-200 px-2 py-1 rounded-lg">
              ⚑ {segment.audio_flag}
            </span>
          )}
          {voiceFeature && (
            <div>
              <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Voice Features</div>
              <FeatureBars
                raw={Object.fromEntries(FEATURE_KEYS.map(k => [k, voiceFeature[k] as number]))}
              />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
