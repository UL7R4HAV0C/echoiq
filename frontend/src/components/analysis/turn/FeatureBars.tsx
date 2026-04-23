import { FEATURE_KEYS, FEATURE_LABELS } from '@/lib/utils'

interface Props {
  normalised: Record<string, number>
  raw: Record<string, number>
}

export function FeatureBars({ normalised, raw }: Props) {
  return (
    <div className="grid grid-cols-3 gap-x-4 gap-y-2">
      {FEATURE_KEYS.map(key => {
        const pct = Math.round((normalised[key] ?? 0) * 100)
        const rawVal = ((raw[key] as number) ?? 0).toFixed(3)
        const isAlert = (key === 'voice_tremor' || key === 'volume_shift') && pct > 70
        return (
          <div key={key} title={`${FEATURE_LABELS[key]}: ${rawVal}`}>
            <div className="text-xs text-slate-400 mb-0.5">{FEATURE_LABELS[key]}</div>
            <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${isAlert ? 'bg-red-400' : 'bg-blue-400'}`}
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}
