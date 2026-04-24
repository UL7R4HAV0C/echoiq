import { useEffect, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { getFullAnalysis } from '@/lib/api'
import type { FullResponse } from '@/lib/types'
import { PageHeader } from '@/components/analysis/PageHeader'
import { TabBar, type TabId } from '@/components/analysis/TabBar'
import { OverviewTab } from '@/components/analysis/tabs/OverviewTab'
import { TurnByTurnTab } from '@/components/analysis/tabs/TurnByTurnTab'
import { EmotionalArcTab } from '@/components/analysis/tabs/EmotionalArcTab'
import { PreprocessingTab } from '@/components/analysis/tabs/PreprocessingTab'
import { BonusTab } from '@/components/analysis/tabs/BonusTab'
import { Spinner } from '@/components/ui/Spinner'

export function CallAnalysisPage() {
  const { alert_id } = useParams<{ alert_id: string }>()
  const [data, setData] = useState<FullResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<TabId>('overview')

  useEffect(() => {
    if (!alert_id) return
    getFullAnalysis(alert_id)
      .then(d => { setData(d); setLoading(false) })
      .catch(err => {
        const status = err.response?.status
        setError(status === 404 ? 'Call not found.' : 'Failed to load analysis.')
        setLoading(false)
      })
  }, [alert_id])

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-4">
        <Spinner />
        <p className="text-sm text-slate-400">Loading analysis…</p>
      </div>
    )
  }
  if (error || !data) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <p className="text-slate-600">{error ?? 'Something went wrong.'}</p>
        <Link to="/" className="text-brand-600 text-sm hover:underline">← Back to calls</Link>
      </div>
    )
  }
  if (!data.analysis) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <p className="text-slate-600">Analysis still processing…</p>
        <button
          onClick={() => window.location.reload()}
          className="text-brand-600 text-sm hover:underline"
        >
          Refresh
        </button>
      </div>
    )
  }

  return (
    <div className="pb-20">
      <PageHeader data={data} />
      <TabBar active={activeTab} onChange={setActiveTab} />
      <div className="max-w-5xl mx-auto px-6 py-6">
        {activeTab === 'overview'      && <OverviewTab data={data} />}
        {activeTab === 'turns'         && <TurnByTurnTab data={data} />}
        {activeTab === 'arc'           && <EmotionalArcTab data={data} />}
        {activeTab === 'preprocessing' && <PreprocessingTab data={data} />}
        {activeTab === 'bonus'         && <BonusTab data={data} />}
      </div>
    </div>
  )
}
