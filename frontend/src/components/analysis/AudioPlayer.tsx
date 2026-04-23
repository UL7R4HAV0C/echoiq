'use client'

interface Props {
  audioUrl: string
}

export function AudioPlayer({ audioUrl }: Props) {
  return (
    <div className="fixed bottom-0 left-0 right-0 bg-white border-t border-slate-200 px-6 py-3 flex items-center gap-4 z-50">
      <span className="text-xs font-medium text-slate-500 shrink-0">Original Audio</span>
      <audio
        src={audioUrl}
        controls
        className="flex-1 h-8"
      />
    </div>
  )
}
