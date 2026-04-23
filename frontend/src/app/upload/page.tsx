'use client'
import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { UploadZone } from '@/components/upload/UploadZone'
import { SampleChips } from '@/components/upload/SampleChips'
import { ProcessingSpinner } from '@/components/upload/ProcessingSpinner'
import { uploadAudio, getFullAnalysis } from '@/lib/api'

type Phase = 'input' | 'uploading' | 'processing'

function generateAlertId(): string {
  const ts = Date.now().toString(36).toUpperCase()
  return `DEMO-${ts}`
}

export default function UploadPage() {
  const router = useRouter()
  const [phase, setPhase] = useState<Phase>('input')
  const [alertId, setAlertId] = useState(generateAlertId)
  const [error, setError] = useState<string | null>(null)

  async function handleFile(file: File) {
    setError(null)
    setPhase('uploading')
    try {
      await uploadAudio(alertId, file)
      setPhase('processing')
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { error_message?: string } } })
        ?.response?.data?.error_message ?? 'Upload failed. Please try again.'
      setError(msg)
      setPhase('input')
    }
  }

  async function handleSampleSelect(sampleAlertId: string) {
    setError(null)
    try {
      const data = await getFullAnalysis(sampleAlertId)
      if (data.analysis) {
        router.push(`/calls/${sampleAlertId}`)
        return
      }
    } catch {
      // not ready yet — fall through to processing spinner
    }
    setAlertId(sampleAlertId)
    setPhase('processing')
  }

  function handleProcessingError(msg: string) {
    setError(msg)
    setPhase('input')
    setAlertId(generateAlertId())
  }

  return (
    <div className="max-w-xl mx-auto px-4 py-12">
      <div className="mb-8">
        <h1 className="text-2xl font-semibold text-slate-900 mb-1">Upload Call Recording</h1>
        <p className="text-sm text-slate-500">WAV or MP3 · up to 10 minutes</p>
      </div>

      {error && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-4 py-3">
          {error}
        </div>
      )}

      {phase === 'input' && (
        <div className="flex flex-col gap-8">
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1">
              Alert ID <span className="text-slate-400 font-normal">(auto-generated, editable)</span>
            </label>
            <input
              type="text"
              value={alertId}
              onChange={e => setAlertId(e.target.value.replace(/[^a-zA-Z0-9_-]/g, ''))}
              className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="DEMO-XXXXX"
            />
          </div>

          <UploadZone onFile={handleFile} />

          <div className="relative">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-slate-200" />
            </div>
            <div className="relative flex justify-center text-xs text-slate-400 uppercase tracking-wide">
              <span className="bg-slate-50 px-3">or</span>
            </div>
          </div>

          <SampleChips onSelect={handleSampleSelect} />
        </div>
      )}

      {phase === 'uploading' && (
        <div className="text-center py-12">
          <div className="inline-block w-8 h-8 border-4 border-blue-200 border-t-blue-600 rounded-full animate-spin mb-4" />
          <p className="text-slate-600 text-sm">Uploading…</p>
        </div>
      )}

      {phase === 'processing' && (
        <ProcessingSpinner alertId={alertId} onError={handleProcessingError} />
      )}
    </div>
  )
}
