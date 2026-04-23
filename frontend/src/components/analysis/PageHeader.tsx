'use client'
import Link from 'next/link'
import type { FullResponse } from '@/lib/types'

export function PageHeader({ data }: { data: FullResponse }) {
  const hasEscalation = data.analysis?.summary?.distress_escalation

  return (
    <div className="bg-white border-b border-slate-200 px-6 py-4">
      {hasEscalation && (
        <div className="mb-3 bg-red-50 border border-red-200 rounded-lg px-4 py-2 flex items-center gap-2 text-red-700 text-sm font-medium">
          🚨 Distress escalation detected — supervisor alert triggered
        </div>
      )}
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <Link href="/" className="text-slate-400 hover:text-slate-600 text-sm">← All Calls</Link>
            <span className="text-slate-200">|</span>
            <span className="font-mono text-sm font-semibold text-slate-900">{data.alert_id}</span>
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <span className="text-slate-500 text-sm">{data.file_name}</span>
            <span className="text-slate-300">·</span>
            <span className="text-slate-500 text-sm">{data.total_duration}</span>
            {data.communication_quality?.language_detected?.primary_language && (
              <>
                <span className="text-slate-300">·</span>
                <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                  {data.communication_quality.language_detected.primary_language}
                </span>
              </>
            )}
            {data.analysis?.summary?.overall_sentiment && (
              <>
                <span className="text-slate-300">·</span>
                <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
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
