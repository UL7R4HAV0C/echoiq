'use client'
import { useState, useEffect } from 'react'
import { getList, getSummary } from '@/lib/api'
import type { CallListItem, SummaryResponse } from '@/lib/types'
import { CallRow } from './CallRow'

export function CallsTable() {
  const [items, setItems] = useState<CallListItem[]>([])
  const [summary, setSummary] = useState<SummaryResponse | null>(null)
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const PAGE_SIZE = 25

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

  if (loading) return <div className="text-center py-16 text-slate-400">Loading calls…</div>
  if (error) return <div className="text-center py-16 text-red-500">{error}</div>

  return (
    <div>
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-6">
          {[
            { label: 'Total Calls', value: summary.total_cases },
            { label: 'Distress Escalations', value: summary.distress_escalation_count },
            { label: 'Negative Sentiment', value: summary.by_sentiment['Negative'] ?? 0 },
            { label: 'Most Common Emotion', value: Object.entries(summary.by_emotion).sort((a, b) => b[1] - a[1])[0]?.[0] ?? '—' },
          ].map(({ label, value }) => (
            <div key={label} className="bg-white border border-slate-200 rounded-lg p-4">
              <div className="text-xs text-slate-500 uppercase tracking-wide mb-1">{label}</div>
              <div className="text-xl font-semibold text-slate-900">{value}</div>
            </div>
          ))}
        </div>
      )}

      {items.length === 0 ? (
        <div className="text-center py-16 text-slate-400">
          <p className="mb-2">No calls yet.</p>
          <a href="/upload" className="text-blue-600 underline text-sm">Upload your first call →</a>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {items.map(item => <CallRow key={item.alert_id} item={item} />)}
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-center gap-4 mt-6">
          <button
            disabled={page === 1}
            onClick={() => setPage(p => p - 1)}
            className="px-4 py-2 text-sm border rounded disabled:opacity-40"
          >
            ← Prev
          </button>
          <span className="text-sm text-slate-500">Page {page} of {Math.ceil(total / PAGE_SIZE)}</span>
          <button
            disabled={page >= Math.ceil(total / PAGE_SIZE)}
            onClick={() => setPage(p => p + 1)}
            className="px-4 py-2 text-sm border rounded disabled:opacity-40"
          >
            Next →
          </button>
        </div>
      )}
    </div>
  )
}
