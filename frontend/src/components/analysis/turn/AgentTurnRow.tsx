import type { Segment } from '@/lib/types'

export function AgentTurnRow({ segment }: { segment: Segment }) {
  return (
    <div className="flex items-start gap-3 py-2.5 px-4 rounded-lg bg-slate-50 border border-slate-100">
      <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide shrink-0 mt-0.5 min-w-[72px] max-w-[100px] truncate">
        {segment.speaker}
      </span>
      <div className="flex-1 min-w-0">
        <span className="text-sm text-slate-600">{segment.text}</span>
        {segment.audio_flag && (
          <span className="ml-2 text-xs bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded">
            ⚑ {segment.audio_flag}
          </span>
        )}
      </div>
      <span className="text-xs text-slate-300 shrink-0">{segment.start_time}</span>
    </div>
  )
}
