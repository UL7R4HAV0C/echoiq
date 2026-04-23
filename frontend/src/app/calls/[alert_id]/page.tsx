'use client'
import { useEffect, useState } from 'react'
import { useParams } from 'next/navigation'
import { getFullAnalysis } from '@/lib/api'
import type { FullResponse } from '@/lib/types'
import { PageHeader } from '@/components/analysis/PageHeader'
import { TabBar, type TabId } from '@/components/analysis/TabBar'
import { AudioPlayer } from '@/components/analysis/AudioPlayer'
import { OverviewTab } from '@/components/analysis/tabs/OverviewTab'
import { TurnByTurnTab } from '@/components/analysis/tabs/TurnByTurnTab'
import { EmotionalArcTab } from '@/components/analysis/tabs/EmotionalArcTab'
import { PreprocessingTab } from '@/components/analysis/tabs/PreprocessingTab'

export default function CallAnalysisPage() {
  const { alert_id } = useParams<{ alert_id: string }>()
  const [data, setData] = useState<FullResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<TabId>('overview')

  useEffect(() => {
    getFullAnalysis(alert_id)
      .then(d => { setData(d); setLoading(false) })
      .catch(err => {
        const status = err.response?.status
        setError(status === 404 ? 'Call not found.' : 'Failed to load analysis.')
        setLoading(false)
      })
  }, [alert_id])

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-slate-400">Loading…</div>
  }
  if (error || !data) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <p className="text-slate-600">{error ?? 'Something went wrong.'}</p>
        <a href="/" className="text-blue-600 underline text-sm">← Back to calls</a>
      </div>
    )
  }
  if (!data.analysis) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <p className="text-slate-600">Analysis still processing…</p>
        <button onClick={() => window.location.reload()} className="text-blue-600 underline text-sm">Refresh</button>
      </div>
    )
  }

  return (
    <div className="pb-20">
      <PageHeader data={data} />
      <TabBar active={activeTab} onChange={setActiveTab} />

      <div className="max-w-5xl mx-auto px-4 py-6">
        {activeTab === 'overview'      && <OverviewTab data={data} />}
        {activeTab === 'turns'         && <TurnByTurnTab data={data} />}
        {activeTab === 'arc'           && <EmotionalArcTab data={data} />}
        {activeTab === 'preprocessing' && <PreprocessingTab data={data} />}
      </div>

      {data.audio_url && <AudioPlayer audioUrl={data.audio_url} />}
    </div>
  )
}
