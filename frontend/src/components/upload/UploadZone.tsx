import { useRef, useState, DragEvent } from 'react'
import { Upload } from 'lucide-react'

const AUDIO_EXTENSIONS = ['.mp3', '.wav']

interface Props {
  onFile: (file: File) => void
}

export function UploadZone({ onFile }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function validate(file: File): string | null {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    return AUDIO_EXTENSIONS.includes(ext) ? null : `Unsupported format. Accepted: ${AUDIO_EXTENSIONS.join(', ')}`
  }

  function handleFile(file: File) {
    const err = validate(file)
    if (err) { setError(err); return }
    setError(null)
    onFile(file)
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) handleFile(file)
  }

  return (
    <div>
      <div
        onDragOver={e => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => inputRef.current?.click()}
        className={[
          'border-2 border-dashed rounded-lg p-12 text-center cursor-pointer transition-all',
          dragging
            ? 'border-brand-600 bg-brand-50'
            : 'border-brand-200 bg-white hover:border-brand-400 hover:bg-brand-50',
        ].join(' ')}
      >
        <div className="flex flex-col items-center gap-3">
          <div className="w-12 h-12 bg-brand-50 rounded-lg flex items-center justify-center">
            <Upload className="w-6 h-6 text-brand-600" />
          </div>
          <div>
            <p className="font-semibold text-slate-700">Drop audio file here</p>
            <p className="text-sm text-slate-400 mt-0.5">or click to browse · {AUDIO_EXTENSIONS.join(' · ')}</p>
          </div>
        </div>
      </div>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <input
        ref={inputRef}
        type="file"
        accept={AUDIO_EXTENSIONS.join(',')}
        className="hidden"
        onChange={e => { const f = e.target.files?.[0]; if (f) handleFile(f) }}
      />
    </div>
  )
}
