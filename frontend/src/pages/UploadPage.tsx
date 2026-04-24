import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { UploadZone, type UploadMode } from '@/components/upload/UploadZone'
import { ProcessingSpinner } from '@/components/upload/ProcessingSpinner'
import { uploadAudio, uploadTranscript } from '@/lib/api'

type Phase = 'input' | 'uploading' | 'processing'

function generateAlertId(): string {
  const ts = Date.now().toString(36).toUpperCase()
  return `DEMO-${ts}`
}

export function UploadPage() {
  const navigate = useNavigate()
  const [phase, setPhase] = useState<Phase>('input')
  const [alertId, setAlertId] = useState(generateAlertId)
  const [mode, setMode] = useState<UploadMode>('audio')
  const [error, setError] = useState<string | null>(null)

  async function handleFile(file: File) {
    setError(null)
    setPhase('uploading')
    try {
      if (mode === 'audio') {
        await uploadAudio(alertId, file)
      } else {
        const text = await file.text()
        let parsed: object
        try {
          parsed = JSON.parse(text)
        } catch {
          setError('Invalid JSON file. Please upload a valid transcript JSON.')
          setPhase('input')
          return
        }
        await uploadTranscript(alertId, parsed)
      }
      setPhase('processing')
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { error_message?: string } } })
        ?.response?.data?.error_message ?? 'Upload failed. Please try again.'
      setError(msg)
      setPhase('input')
    }
  }

  function handleProcessingError(msg: string) {
    setError(msg)
    setPhase('input')
    setAlertId(generateAlertId())
  }

  return (
    <main className="max-w-lg mx-auto px-6 py-12">
      <div className="mb-8">
        <h1 className="text-2xl font-semibold text-slate-900 mb-1">Upload Call</h1>
        <p className="text-sm text-slate-400">Audio recording or transcript JSON</p>
      </div>

      {error && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 text-sm rounded-xl px-4 py-3">
          {error}
        </div>
      )}

      {phase === 'input' && (
        <div className="flex flex-col gap-6">
          <div>
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              Account Number{' '}
              <span className="text-slate-400 font-normal">(auto-generated, editable)</span>
            </label>
            <input
              type="text"
              value={alertId}
              onChange={e => setAlertId(e.target.value.replace(/[^a-zA-Z0-9_-]/g, ''))}
              className="w-full border border-slate-200 rounded-lg px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-brand-500 transition-colors"
              placeholder="DEMO-XXXXX"
            />
          </div>

          {/* Mode toggle */}
          <div className="flex gap-2 bg-slate-100 rounded-lg p-1">
            {(['audio', 'transcript'] as UploadMode[]).map(m => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={[
                  'flex-1 py-2 px-4 text-sm font-medium rounded-md transition-all',
                  mode === m
                    ? 'bg-white text-brand-600 shadow-sm'
                    : 'text-slate-500 hover:text-slate-700',
                ].join(' ')}
              >
                {m === 'audio' ? 'Audio File' : 'Transcript JSON'}
              </button>
            ))}
          </div>

          <UploadZone mode={mode} onFile={handleFile} />
        </div>
      )}

      {phase === 'uploading' && (
        <div className="flex flex-col items-center justify-center py-16 gap-4">
          <div className="w-12 h-12 border-4 border-brand-200 border-t-brand-600 rounded-full animate-spin" />
          <p className="text-slate-600 text-sm">Uploading…</p>
        </div>
      )}

      {phase === 'processing' && (
        <ProcessingSpinner alertId={alertId} onError={handleProcessingError} />
      )}
    </main>
  )
}
