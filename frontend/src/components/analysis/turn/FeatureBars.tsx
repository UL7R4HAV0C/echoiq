import { FEATURE_KEYS, FEATURE_META } from '@/lib/utils'

interface Props {
  raw: Record<string, number>
}

export function FeatureBars({ raw }: Props) {
  return (
    <div className="grid grid-cols-3 gap-2">
      {FEATURE_KEYS.map(key => {
        const meta = FEATURE_META[key]
        const val = raw[key] ?? 0
        const isAlert = (key === 'voice_tremor' && val > 0.3) || (key === 'volume_shift' && val > 0.07)
        return (
          <div
            key={key}
            className={`rounded-lg p-2.5 flex flex-col gap-0.5 ${isAlert ? 'bg-red-50 border border-red-100' : 'bg-slate-50 border border-slate-100'}`}
          >
            <span className={`text-xs ${isAlert ? 'text-red-400' : 'text-slate-400'}`}>{meta.label}</span>
            <div className="flex items-baseline gap-1 mt-0.5">
              <span className={`text-sm font-semibold ${isAlert ? 'text-red-600' : 'text-slate-800'}`}>
                {val.toFixed(meta.decimals)}
              </span>
              {meta.unit && (
                <span className={`text-xs ${isAlert ? 'text-red-400' : 'text-slate-400'}`}>{meta.unit}</span>
              )}
            </div>
            {isAlert && <span className="text-xs text-red-500 font-medium">elevated</span>}
          </div>
        )
      })}
    </div>
  )
}
