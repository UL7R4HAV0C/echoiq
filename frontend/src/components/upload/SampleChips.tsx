import { SAMPLE_CALLS } from '@/lib/sampleCalls'

interface Props {
  onSelect: (alertId: string) => void
}

export function SampleChips({ onSelect }: Props) {
  if (SAMPLE_CALLS.length === 0) return null

  return (
    <div>
      <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">
        Or pick a pre-loaded sample
      </p>
      <div className="flex flex-col gap-2">
        {SAMPLE_CALLS.map(call => (
          <button
            key={call.alert_id}
            onClick={() => onSelect(call.alert_id)}
            className="flex items-center justify-between w-full text-left bg-white border border-slate-200 rounded-lg px-5 py-4 hover:border-brand-300 hover:bg-brand-50 hover:shadow-sm transition-all"
          >
            <div>
              <div className="text-sm font-medium text-slate-800">{call.label}</div>
              <div className="text-xs text-slate-400 mt-0.5">{call.description}</div>
            </div>
            <span className="text-brand-400 text-sm ml-4 font-medium">→</span>
          </button>
        ))}
      </div>
    </div>
  )
}
