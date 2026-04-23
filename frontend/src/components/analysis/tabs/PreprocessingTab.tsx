'use client'
import type { FullResponse } from '@/lib/types'

export function PreprocessingTab({ data }: { data: FullResponse }) {
  const hasCleanedAudio = !!data.cleaned_audio_url

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div className="bg-white border border-slate-200 rounded-xl p-5">
        <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">
          Audio Preprocessing
        </h3>
        <div className="flex flex-col gap-4 text-sm text-slate-700">
          <div>
            <div className="text-xs text-slate-400 mb-1">Method</div>
            <div>Spectral gating noise reduction (noisereduce) + resampling to 16 kHz via librosa</div>
          </div>
          <div>
            <div className="text-xs text-slate-400 mb-1">Sample Rate</div>
            <div className="flex items-center gap-2">
              <span className="font-mono bg-slate-100 px-2 py-0.5 rounded text-slate-600">original</span>
              <span className="text-slate-400">→</span>
              <span className="font-mono bg-blue-50 px-2 py-0.5 rounded text-blue-600">16 kHz (cleaned)</span>
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-400 mb-1">Cleaned Audio Status</div>
            {hasCleanedAudio ? (
              <span className="text-green-600 font-medium">✓ Cleaned WAV available</span>
            ) : (
              <span className="text-slate-400">Cleaned audio not yet available (voice_features Lambda pending)</span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-2 leading-relaxed">
            GSM/AMR compression artefacts and ambient noise are removed before librosa extracts pitch,
            tremor, and speech-rate features. The cleaned audio is what librosa operates on.
          </p>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl p-5">
        <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">
          Audio Comparison
        </h3>
        <div className="flex flex-col gap-5">
          <div>
            <div className="text-xs font-medium text-slate-500 mb-2">Original Upload</div>
            {data.audio_url ? (
              <audio src={data.audio_url} controls className="w-full" />
            ) : (
              <p className="text-xs text-slate-400">Not available</p>
            )}
          </div>
          <div>
            <div className="text-xs font-medium text-slate-500 mb-2">Cleaned Audio (16 kHz mono)</div>
            {data.cleaned_audio_url ? (
              <audio src={data.cleaned_audio_url} controls className="w-full" />
            ) : (
              <p className="text-xs text-slate-400">
                Not available — voice_features Lambda has not completed yet.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
