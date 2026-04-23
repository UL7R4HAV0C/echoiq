'use client'
import { useEffect, useRef } from 'react'
import { getFullAnalysis } from '@/lib/api'
import { useRouter } from 'next/navigation'

interface Props {
  alertId: string
  onError: (msg: string) => void
}

const POLL_INTERVAL_MS = 4000
const TIMEOUT_MS = 3 * 60 * 1000

export function ProcessingSpinner({ alertId, onError }: Props) {
  const router = useRouter()
  const startTime = useRef(Date.now())

  useEffect(() => {
    const interval = setInterval(async () => {
      if (Date.now() - startTime.current > TIMEOUT_MS) {
        clearInterval(interval)
        onError('Processing is taking longer than expected. Check back later.')
        return
      }
      try {
        const data = await getFullAnalysis(alertId)
        if (data.analysis !== null && data.analysis !== undefined) {
          clearInterval(interval)
          router.push(`/calls/${alertId}`)
        }
      } catch (err: unknown) {
        const status = (err as { response?: { status?: number } })?.response?.status
        if (status !== 404) {
          clearInterval(interval)
          onError('An error occurred while checking status. Please try again.')
        }
      }
    }, POLL_INTERVAL_MS)

    return () => clearInterval(interval)
  }, [alertId, router, onError])

  return (
    <div className="text-center py-12">
      <div className="inline-block w-10 h-10 border-4 border-blue-200 border-t-blue-600 rounded-full animate-spin mb-6" />
      <h2 className="text-lg font-semibold text-slate-800 mb-2">Analysing call…</h2>
      <p className="text-sm text-slate-500">This usually takes 60–90 seconds.</p>
      <p className="text-xs text-slate-400 mt-1">Running Gemini transcription → librosa features → Claude emotion analysis</p>
      <p className="text-xs text-slate-400 mt-3 font-mono bg-slate-100 rounded px-3 py-1 inline-block">{alertId}</p>
    </div>
  )
}
