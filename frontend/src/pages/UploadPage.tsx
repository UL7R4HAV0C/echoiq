import { useState } from 'react'
import { ChevronDown, ChevronUp, Plus, X } from 'lucide-react'
import { UploadZone } from '@/components/upload/UploadZone'
import { ProcessingSpinner } from '@/components/upload/ProcessingSpinner'
import { uploadAudio, postMetadata } from '@/lib/api'

type Phase = 'input' | 'uploading' | 'processing'

interface MetadataRow {
  key: string
  value: string
}

function generateAlertId(): string {
  const ts = Date.now().toString(36).toUpperCase()
  return `DEMO-${ts}`
}

export function UploadPage() {
  const [phase, setPhase] = useState<Phase>('input')
  const [alertId, setAlertId] = useState(generateAlertId)
  const [error, setError] = useState<string | null>(null)
  const [metaOpen, setMetaOpen] = useState(false)
  const [metadataRows, setMetadataRows] = useState<MetadataRow[]>([{ key: '', value: '' }])

  function addRow() {
    setMetadataRows(r => [...r, { key: '', value: '' }])
  }

  function removeRow(i: number) {
    setMetadataRows(r => r.filter((_, idx) => idx !== i))
  }

  function updateRow(i: number, field: 'key' | 'value', val: string) {
    setMetadataRows(r => r.map((row, idx) => idx === i ? { ...row, [field]: val } : row))
  }

  async function handleFile(file: File) {
    setError(null)
    setPhase('uploading')
    try {
      await uploadAudio(alertId, file)

      const validRows = metadataRows.filter(r => r.key.trim() && r.value.trim())
      if (validRows.length > 0) {
        const payload = Object.fromEntries(validRows.map(r => [r.key.trim(), r.value.trim()]))
        await postMetadata(alertId, payload)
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
        <p className="text-sm text-slate-400">Audio recording (.mp3, .wav)</p>
      </div>

      {error && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 text-sm rounded-xl px-4 py-3">
          {error}
        </div>
      )}

      {phase === 'input' && (
        <div className="flex flex-col gap-6">
          {/* Alert ID */}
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

          {/* Upload zone */}
          <UploadZone onFile={handleFile} />

          {/* Optional metadata */}
          <div className="border border-slate-200 rounded-xl overflow-hidden">
            <button
              type="button"
              onClick={() => setMetaOpen(o => !o)}
              className="w-full flex items-center justify-between px-5 py-4 text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors"
            >
              <span>
                Metadata{' '}
                <span className="text-slate-400 font-normal">(optional)</span>
              </span>
              {metaOpen
                ? <ChevronUp className="w-4 h-4 text-slate-400" />
                : <ChevronDown className="w-4 h-4 text-slate-400" />}
            </button>

            {metaOpen && (
              <div className="px-5 pb-5 border-t border-slate-100 bg-white">
                <p className="text-xs text-slate-400 mt-4 mb-3">
                  Any key–value pairs will be attached to this call and surfaced in the analysis.
                </p>

                <table className="w-full border-collapse">
                  <thead>
                    <tr>
                      <th className="text-left text-xs font-medium text-slate-500 pb-2 pr-2 w-1/2">Key</th>
                      <th className="text-left text-xs font-medium text-slate-500 pb-2 pr-2 w-1/2">Value</th>
                      <th className="w-7" />
                    </tr>
                  </thead>
                  <tbody>
                    {metadataRows.map((row, i) => (
                      <tr key={i}>
                        <td className="pr-2 pb-2">
                          <input
                            type="text"
                            value={row.key}
                            onChange={e => updateRow(i, 'key', e.target.value)}
                            placeholder="e.g. call_type"
                            className="w-full border border-slate-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-brand-500 transition-colors"
                          />
                        </td>
                        <td className="pr-2 pb-2">
                          <input
                            type="text"
                            value={row.value}
                            onChange={e => updateRow(i, 'value', e.target.value)}
                            placeholder="Value"
                            className="w-full border border-slate-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-brand-500 transition-colors"
                          />
                        </td>
                        <td className="pb-2 w-7 align-middle">
                          <button
                            type="button"
                            onClick={() => removeRow(i)}
                            className="flex items-center justify-center text-slate-400 hover:text-red-500 transition-colors"
                            aria-label="Remove row"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                <button
                  type="button"
                  onClick={addRow}
                  className="mt-3 flex items-center gap-1.5 text-sm text-brand-600 hover:text-brand-700 font-medium transition-colors"
                >
                  <Plus className="w-4 h-4" />
                  Add field
                </button>
              </div>
            )}
          </div>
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
