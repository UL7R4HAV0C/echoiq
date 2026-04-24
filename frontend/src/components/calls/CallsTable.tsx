import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Phone, AlertTriangle, TrendingDown, Zap } from 'lucide-react'
import { getList, getSummary } from '@/lib/api'
import type { CallListItem, SummaryResponse } from '@/lib/types'
import { CallCard } from './CallCard'
import { Spinner } from '@/components/ui/Spinner'

const PAGE_SIZE = 25

interface StatCardProps {
  label: string
  value: string | number
  icon: React.ReactNode
  iconBg: string
  iconColor: string
}

function StatCard({ label, value, icon, iconBg, iconColor }: StatCardProps) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5">
      <div className={`w-11 h-11 rounded-lg flex items-center justify-center mb-3 ${iconBg}`}>
        <span className={iconColor}>{icon}</span>
      </div>
      <div className="text-2xl font-semibold text-slate-900 mb-0.5">{value}</div>
      <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">{label}</div>
    </div>
  )
}

export function CallsTable() {
  const [items, setItems] = useState<CallListItem[]>([])
  const [summary, setSummary] = useState<SummaryResponse | null>(null)
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setLoading(true)
    Promise.all([getList(page, PAGE_SIZE), getSummary()])
      .then(([list, sum]) => {
        setItems(list.items)
        setTotal(list.total)
        setSummary(sum)
        setLoading(false)
      })
      .catch(err => {
        setError(err.message ?? 'Failed to load calls')
        setLoading(false)
      })
  }, [page])

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Spinner className="w-8 h-8" />
      </div>
    )
  }

  if (error) {
    return <div className="text-center py-16 text-red-500 text-sm">{error}</div>
  }

  const topEmotion = summary
    ? Object.entries(summary.by_emotion).sort((a, b) => b[1] - a[1])[0]?.[0] ?? '—'
    : '—'

  const totalPages = Math.ceil(total / PAGE_SIZE)

  return (
    <div>
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-5 mb-8">
          <StatCard
            label="Total Calls"
            value={summary.total_cases}
            icon={<Phone className="w-5 h-5" />}
            iconBg="bg-brand-50"
            iconColor="text-brand-600"
          />
          <StatCard
            label="Distress Escalations"
            value={summary.distress_escalation_count}
            icon={<AlertTriangle className="w-5 h-5" />}
            iconBg="bg-red-50"
            iconColor="text-red-500"
          />
          <StatCard
            label="Negative Sentiment"
            value={summary.by_sentiment['Negative'] ?? 0}
            icon={<TrendingDown className="w-5 h-5" />}
            iconBg="bg-amber-50"
            iconColor="text-amber-500"
          />
          <StatCard
            label="Top Emotion"
            value={topEmotion}
            icon={<Zap className="w-5 h-5" />}
            iconBg="bg-brand-100"
            iconColor="text-brand-700"
          />
        </div>
      )}

      {items.length === 0 ? (
        <div className="text-center py-20 text-slate-400">
          <p className="mb-3 text-sm">No calls yet.</p>
          <Link to="/upload" className="text-brand-600 text-sm hover:text-brand-700 font-medium">
            Upload your first call →
          </Link>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {items.map(item => <CallCard key={item.alert_id} item={item} />)}
        </div>
      )}

      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-4 mt-8">
          <button
            disabled={page === 1}
            onClick={() => setPage(p => p - 1)}
            className="px-4 py-2 text-sm border border-slate-200 rounded-lg text-slate-600 hover:border-brand-300 hover:text-brand-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            ← Prev
          </button>
          <span className="text-sm text-slate-500">Page {page} of {totalPages}</span>
          <button
            disabled={page >= totalPages}
            onClick={() => setPage(p => p + 1)}
            className="px-4 py-2 text-sm border border-slate-200 rounded-lg text-slate-600 hover:border-brand-300 hover:text-brand-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            Next →
          </button>
        </div>
      )}
    </div>
  )
}
