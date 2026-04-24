import { Link } from 'react-router-dom'
import { PhoneCall, Clock, AlertTriangle } from 'lucide-react'
import type { CallListItem } from '@/lib/types'
import { getEmotionStyle, SENTIMENT_STYLE } from '@/lib/utils'
import { cn } from '@/lib/utils'

export function CallCard({ item }: { item: CallListItem }) {
  const emotionStyle = getEmotionStyle(item.dominant_emotion)
  const sentStyle = SENTIMENT_STYLE[item.overall_sentiment] ?? { bg: 'bg-gray-50', text: 'text-gray-600' }

  return (
    <Link
      to={`/calls/${item.alert_id}`}
      className={cn(
        'group flex items-center gap-6 px-6 py-4 bg-white border border-slate-200 rounded-xl',
        'hover:border-brand-200 hover:bg-brand-50 hover:shadow-sm transition-all duration-150',
        item.distress_escalation && 'border-l-4 border-l-red-500',
      )}
    >
      <div className="shrink-0 w-10 h-10 rounded-lg bg-brand-50 flex items-center justify-center">
        <PhoneCall className="w-4 h-4 text-brand-600" strokeWidth={2} />
      </div>

      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-1">
          <span className="font-semibold text-slate-900 text-sm font-mono">{item.alert_id}</span>
          {item.distress_escalation && (
            <span className="inline-flex items-center gap-1 text-xs bg-red-100 text-red-700 px-2 py-0.5 rounded-full font-medium">
              <AlertTriangle className="w-3 h-3" />
              Escalated
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 text-xs text-slate-400 flex-wrap">
          {item.account_holder_name && (
            <span className="text-slate-500 font-medium">{item.account_holder_name}</span>
          )}
          <span className="flex items-center gap-1">
            <Clock className="w-3 h-3" />
            {item.total_duration}
          </span>
          {item.call_time && <span>{item.call_time}</span>}
          {item.language_code && (
            <span className="bg-slate-100 text-slate-500 px-1.5 py-0.5 rounded">{item.language_code}</span>
          )}
          {item.dialect_group && item.dialect_group !== '—' && (
            <span className="bg-brand-50 text-brand-600 px-1.5 py-0.5 rounded">{item.dialect_group}</span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {item.dominant_emotion && (
          <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${emotionStyle.bg} ${emotionStyle.text}`}>
            {item.dominant_emotion}
          </span>
        )}
        {item.overall_sentiment && (
          <span className={`text-xs px-2.5 py-1 rounded-full font-medium hidden sm:inline-flex ${sentStyle.bg} ${sentStyle.text}`}>
            {item.overall_sentiment}
          </span>
        )}
        {item.customer_stress === 'high' && (
          <span className="text-xs px-2 py-1 rounded-full bg-red-50 text-red-600 font-medium hidden md:inline-flex">
            High stress
          </span>
        )}
        {item.coaching_flags_count > 0 && (
          <span className="text-xs px-2 py-1 rounded-full bg-amber-50 text-amber-700 font-medium hidden md:inline-flex">
            {item.coaching_flags_count} flag{item.coaching_flags_count > 1 ? 's' : ''}
          </span>
        )}
      </div>

      <span className="text-slate-300 text-sm group-hover:text-brand-400 transition-colors shrink-0">→</span>
    </Link>
  )
}
