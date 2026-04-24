import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { getFullAnalysis } from '@/lib/api'
import { Spinner } from '@/components/ui/Spinner'

interface Props {
  alertId: string
  onError: (msg: string) => void
}

const POLL_INTERVAL_MS = 4000
const TIMEOUT_MS = 3 * 60 * 1000

export function ProcessingSpinner({ alertId, onError }: Props) {
  const navigate = useNavigate()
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
          navigate(`/calls/${alertId}`)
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
  }, [alertId, navigate, onError])

  return (
    <div className="text-center py-16 flex flex-col items-center gap-5">
      <Spinner className="w-12 h-12 border-4" />
      <div>
        <h2 className="text-lg font-semibold text-slate-800 mb-1">Analysing call…</h2>
        <p className="text-sm text-slate-500">This usually takes 60–90 seconds.</p>
        <p className="text-xs text-slate-400 mt-1">Analysis in progress — we'll redirect you when it's ready.</p>
      </div>
      <span className="text-xs text-slate-400 font-mono bg-slate-100 rounded-lg px-3 py-1.5">
        {alertId}
      </span>
    </div>
  )
}
