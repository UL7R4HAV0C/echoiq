import { Link } from 'react-router-dom'
import { AlertTriangle } from 'lucide-react'
import type { FullResponse } from '@/lib/types'

export function PageHeader({ data }: { data: FullResponse }) {
  const hasEscalation = data.analysis?.summary?.distress_escalation

  return (
    <div className="bg-brand-50 border-b border-brand-100 px-6 py-5">
      {hasEscalation && (
        <div className="mb-4 bg-red-50 border border-red-200 rounded-lg px-4 py-3 flex items-center gap-2 text-red-700 text-sm font-medium">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          Distress escalation detected — supervisor alert triggered
        </div>
      )}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <div className="flex items-center gap-2 mb-2">
            <span className="font-mono text-lg font-semibold text-slate-900">{data.alert_id}</span>
            {data.call_type && (
              <span className="text-xs bg-brand-100 text-brand-700 px-2 py-0.5 rounded-full font-medium">
                {data.call_type}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 flex-wrap text-sm text-slate-500">
            {data.account_holder_name && (
              <span className="font-medium text-slate-700">{data.account_holder_name}</span>
            )}
            {data.account_holder_name && <span className="text-slate-300">·</span>}
            <span>{data.total_duration}</span>
            {data.call_time && (
              <>
                <span className="text-slate-300">·</span>
                <span>{data.call_time}</span>
              </>
            )}
            {data.communication_quality?.language_detected?.primary_language && (
              <>
                <span className="text-slate-300">·</span>
                <span className="bg-white border border-brand-200 text-brand-600 text-xs px-2 py-0.5 rounded-full">
                  {data.communication_quality.language_detected.primary_language}
                </span>
              </>
            )}
            {data.analysis?.summary?.overall_sentiment && (
              <>
                <span className="text-slate-300">·</span>
                <span className="bg-white border border-slate-200 text-slate-600 text-xs px-2 py-0.5 rounded-full">
                  {data.analysis.summary.overall_sentiment}
                </span>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
