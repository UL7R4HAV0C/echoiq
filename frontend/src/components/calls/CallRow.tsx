'use client'
import Link from 'next/link'
import type { CallListItem } from '@/lib/types'
import { getEmotionStyle } from '@/lib/utils'

export function CallRow({ item }: { item: CallListItem }) {
  const emotionStyle = getEmotionStyle(item.dominant_emotion)
  return (
    <Link
      href={`/calls/${item.alert_id}`}
      className="flex items-center gap-4 px-4 py-3 bg-white border border-slate-200 rounded-lg hover:border-blue-300 hover:shadow-sm transition-all cursor-pointer"
    >
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-900 text-sm">{item.alert_id}</span>
          {item.distress_escalation && (
            <span className="text-xs bg-red-100 text-red-700 px-1.5 py-0.5 rounded font-medium">🚨 Escalated</span>
          )}
        </div>
        <div className="text-xs text-slate-500 mt-0.5">
          {item.total_duration} · {item.language_code || 'unknown'} · {item.dialect_group || '—'}
          {item.account_holder_name ? ` · ${item.account_holder_name}` : ''}
        </div>
      </div>

      {item.dominant_emotion && (
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${emotionStyle.bg} ${emotionStyle.text}`}>
          {item.dominant_emotion}
        </span>
      )}

      {item.overall_sentiment && (
        <span className="text-xs text-slate-500 hidden sm:block">{item.overall_sentiment}</span>
      )}

      <span className={`text-xs px-2 py-0.5 rounded ${item.customer_stress === 'high' ? 'bg-red-50 text-red-600' : 'bg-slate-100 text-slate-500'}`}>
        stress: {item.customer_stress || '—'}
      </span>

      <span className="text-slate-400 text-sm">→</span>
    </Link>
  )
}
