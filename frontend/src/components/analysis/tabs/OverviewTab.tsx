import { useMemo } from 'react'
import { ResponsiveBar } from '@nivo/bar'
import { AlertTriangle } from 'lucide-react'
import type { FullResponse, Demographics, CommunicationQuality, Dialect, AnalysisTurn, VoiceFeature } from '@/lib/types'
import { CONFIDENCE_STYLE, SENTIMENT_STYLE, EMOTION_HEX, FEATURE_META, FEATURE_KEYS } from '@/lib/utils'

function InfoCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5">
      <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">{title}</h3>
      {children}
    </div>
  )
}

const EMOTION_ORDER = ['Frustration','Distress','Hostility','Avoidance','Shame','Cooperation','Confusion','Relief','Resignation','Deception']

function avgHalf(turns: AnalysisTurn[]): { probabilities: Record<string, number>; emotion: string; label_time: string } {
  const keys = Object.keys(turns[0].probabilities)
  const probabilities = Object.fromEntries(
    keys.map(k => [k, turns.reduce((s, t) => s + t.probabilities[k as keyof typeof t.probabilities], 0) / turns.length])
  )
  const emotion = Object.entries(probabilities).sort((a, b) => b[1] - a[1])[0][0]
  return { probabilities, emotion, label_time: `${turns[0].start_time} – ${turns[turns.length - 1].end_time}` }
}

function EmotionSnapshot({ turns }: { turns: AnalysisTurn[] }) {
  const mid = Math.ceil(turns.length / 2)
  const firstHalf = avgHalf(turns.slice(0, mid))
  const secondHalf = avgHalf(turns.slice(mid))

  const barData = EMOTION_ORDER.map(emo => ({
    emotion: emo,
    'First Half': Math.round((firstHalf.probabilities[emo] ?? 0) * 100),
    'Second Half': Math.round((secondHalf.probabilities[emo] ?? 0) * 100),
  }))

  return (
    <InfoCard title="Emotion Snapshot">
      <div className="flex items-center gap-5 mb-4">
        <div className="flex items-center gap-1.5">
          <span className="w-3 h-2.5 rounded-sm inline-block" style={{ background: '#2563EB' }} />
          <span className="text-xs text-slate-500">First Half</span>
          <span className="text-xs text-slate-400 ml-1">{firstHalf.label_time}</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-3 h-2.5 rounded-sm inline-block" style={{ background: '#fbbf24' }} />
          <span className="text-xs text-slate-500">Second Half</span>
          <span className="text-xs text-slate-400 ml-1">{secondHalf.label_time}</span>
        </div>
      </div>
      <div style={{ height: EMOTION_ORDER.length * 38 }}>
        <ResponsiveBar
          data={barData}
          keys={['First Half', 'Second Half']}
          indexBy="emotion"
          layout="horizontal"
          groupMode="grouped"
          margin={{ top: 0, right: 40, bottom: 0, left: 90 }}
          padding={0.3}
          innerPadding={3}
          colors={['#2563EB', '#fbbf24']}
          borderRadius={3}
          axisLeft={{ tickSize: 0, tickPadding: 8 }}
          axisBottom={null}
          enableGridY={false}
          enableGridX={false}
          label={d => `${d.value}%`}
          labelPosition="end"
          labelOffset={5}
          labelTextColor="#64748B"
          theme={{
            text: { fill: '#94A3B8', fontSize: 10, fontFamily: 'Space Grotesk, sans-serif' },
            background: '#fff',
          }}
          tooltip={({ id, value, indexValue }) => (
            <div className="bg-white border border-slate-200 rounded-lg px-3 py-2 shadow text-xs">
              <span className="font-semibold text-slate-700">{indexValue}</span>
              <span className="text-slate-400 mx-1.5">·</span>
              <span className="text-slate-500">{id}</span>
              <span className="font-semibold text-slate-800 ml-1.5">{value}%</span>
            </div>
          )}
        />
      </div>
      <div className="flex items-center gap-4 mt-4 pt-3 border-t border-slate-100">
        <div className="flex items-center gap-2 flex-1">
          <span className="text-xs text-slate-400">First Half dominant</span>
          <span
            className="text-xs px-2 py-0.5 rounded-full font-medium text-white"
            style={{ background: EMOTION_HEX[firstHalf.emotion] ?? '#94a3b8' }}
          >
            {firstHalf.emotion}
          </span>
          <span className="text-xs text-slate-400">
            {Math.round((firstHalf.probabilities[firstHalf.emotion] ?? 0) * 100)}%
          </span>
        </div>
        <div className="flex items-center gap-2 flex-1">
          <span className="text-xs text-slate-400">Second Half dominant</span>
          <span
            className="text-xs px-2 py-0.5 rounded-full font-medium text-white"
            style={{ background: EMOTION_HEX[secondHalf.emotion] ?? '#94a3b8' }}
          >
            {secondHalf.emotion}
          </span>
          <span className="text-xs text-slate-400">
            {Math.round((secondHalf.probabilities[secondHalf.emotion] ?? 0) * 100)}%
          </span>
        </div>
      </div>
    </InfoCard>
  )
}

const VOICE_KEYS = FEATURE_KEYS

function NotAvailableCard({ title }: { title: string }) {
  return (
    <InfoCard title={title}>
      <div className="flex flex-col items-center justify-center py-6 gap-1.5">
        <span className="text-sm text-slate-400 font-medium">Not available</span>
        <span className="text-xs text-slate-300">Requires audio — transcript-only analysis</span>
      </div>
    </InfoCard>
  )
}

function VoiceFeatureCard({ voiceFeatures }: { voiceFeatures: VoiceFeature[] }) {
  const { rows, count } = useMemo(() => {
    const n = voiceFeatures.length
    if (n === 0) return { rows: [], count: 0 }

    const avgs = Object.fromEntries(
      VOICE_KEYS.map(k => [k, voiceFeatures.reduce((sum, f) => sum + (f[k] as number), 0) / n])
    )

    return {
      count: n,
      rows: VOICE_KEYS.map(k => {
        const meta = FEATURE_META[k]
        const val = avgs[k]
        const isAlert = (k === 'voice_tremor' && val > 0.3) || (k === 'volume_shift' && val > 0.07)
        return {
          key: k,
          label: meta.label,
          display: val.toFixed(meta.decimals) + (meta.unit ? ` ${meta.unit}` : ''),
          isAlert,
        }
      }),
    }
  }, [voiceFeatures])

  if (count === 0) return null

  return (
    <InfoCard title="Overall Voice Features — Borrower (Librosa)">
      <div className="grid grid-cols-3 gap-3">
        {rows.map(({ key, label, display, isAlert }) => {
          const [val, unit] = display.split(' ')
          return (
            <div
              key={key}
              className={`rounded-xl p-3.5 flex flex-col gap-1 ${isAlert ? 'bg-red-50 border border-red-100' : 'bg-slate-50 border border-slate-100'}`}
            >
              <span className="text-xs text-slate-400 font-medium">{label}</span>
              <div className="flex items-baseline gap-1.5 mt-1">
                <span className={`text-xl font-semibold ${isAlert ? 'text-red-600' : 'text-slate-800'}`}>{val}</span>
                {unit && <span className={`text-xs ${isAlert ? 'text-red-400' : 'text-slate-400'}`}>{unit}</span>}
              </div>
              {isAlert && <span className="text-xs text-red-500 font-medium">elevated</span>}
            </div>
          )
        })}
      </div>
      <ul className="mt-4 pt-3 border-t border-slate-100 flex flex-col gap-1 list-disc list-inside">
        <li className="text-xs text-slate-400">Averaged across all turns with audio data</li>
        <li className="text-xs text-slate-400">wps = words per second</li>
        <li className="text-xs text-slate-400">/sec = per second</li>
      </ul>
    </InfoCard>
  )
}

const INFERENCE_DISCLAIMER = "Probabilistic agent guidance only — not a factual determination, never a basis for differential borrower treatment."

function DisclaimerFooter() {
  return (
    <div className="flex items-start gap-2 mt-4 pt-3 border-t border-red-100 bg-red-50 rounded-lg px-3 py-2.5">
      <AlertTriangle className="w-3.5 h-3.5 text-red-500 shrink-0 mt-0.5" />
      <p className="text-xs text-red-600 leading-relaxed">{INFERENCE_DISCLAIMER}</p>
    </div>
  )
}

function DialectCard({ dialect }: { dialect: Dialect }) {
  const confStyle = CONFIDENCE_STYLE[dialect.confidence]
  const confDot: Record<string, string> = { high: 'bg-green-400', medium: 'bg-amber-400', low: 'bg-slate-300' }

  return (
    <InfoCard title="Dialect">
      {/* Group name + confidence */}
      <div className="bg-brand-50 border border-brand-100 rounded-xl px-4 py-3 mb-4 flex items-center justify-between">
        <span className="text-base font-semibold text-brand-900">
          {dialect.dialect_group.replace(/_/g, ' ')}
        </span>
        <div className="flex items-center gap-1.5">
          <span className={`w-2 h-2 rounded-full ${confDot[dialect.confidence]}`} />
          <span className={`text-xs font-medium ${confStyle.text}`}>{dialect.confidence} confidence</span>
        </div>
      </div>

      {/* Markers */}
      {dialect.dialect_markers.length > 0 && (
        <div className="mb-4">
          <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Speech Markers</div>
          <div className="flex flex-wrap gap-1.5">
            {dialect.dialect_markers.map(m => (
              <span key={m} className="text-xs bg-white border border-brand-200 text-brand-700 px-2.5 py-1 rounded-full">{m}</span>
            ))}
          </div>
        </div>
      )}

      {/* Notes */}
      {dialect.notes && (
        <div className="bg-slate-50 border border-slate-100 rounded-xl px-4 py-3 mb-1">
          <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1.5">Evidence</div>
          <p className="text-xs text-slate-600 leading-relaxed">{dialect.notes}</p>
        </div>
      )}

      <DisclaimerFooter />
    </InfoCard>
  )
}

function DemographicsCard({ demographics }: { demographics: Demographics }) {
  const dims: { key: keyof Demographics; label: string }[] = [
    { key: 'age_bracket',  label: 'Age Bracket' },
    { key: 'gender',       label: 'Gender' },
    { key: 'education',    label: 'Education' },
    { key: 'urban_rural',  label: 'Urban / Rural' },
    { key: 'region',       label: 'Region' },
  ]
  const confDot: Record<string, string> = {
    high:   'bg-green-400',
    medium: 'bg-amber-400',
    low:    'bg-slate-300',
  }
  return (
    <InfoCard title="Demographics">
      <div className="flex flex-col">
        {/* Table header */}
        <div className="flex items-center gap-3 pb-2 mb-1 border-b border-slate-200">
          <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide w-20 shrink-0">Dimension</span>
          <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide flex-1">Value</span>
          <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide w-20 text-right shrink-0">Confidence</span>
        </div>
        <div className="flex flex-col divide-y divide-slate-100">
        {dims.map(({ key, label }) => {
          const dim = demographics[key]
          const confStyle = CONFIDENCE_STYLE[dim.confidence]
          return (
            <div key={key} className="flex items-center gap-3 py-2.5">
              <span className="text-xs text-slate-400 w-20 shrink-0">{label}</span>
              <span className="text-sm font-semibold text-slate-800 flex-1">{dim.value}</span>
              <div className="flex items-center gap-1.5 shrink-0 w-20 justify-end">
                <span className={`w-2 h-2 rounded-full ${confDot[dim.confidence]}`} />
                <span className={`text-xs font-medium ${confStyle.text}`}>{dim.confidence}</span>
              </div>
            </div>
          )
        })}
        </div>
      </div>
      <DisclaimerFooter />
    </InfoCard>
  )
}

function CommunicationCard({ cq }: { cq: CommunicationQuality }) {
  const stressColour = cq.customerStress === 'high'
    ? 'text-red-600 bg-red-50'
    : cq.customerStress === 'mild'
      ? 'text-amber-600 bg-amber-50'
      : 'text-green-600 bg-green-50'

  const ld = cq.language_detected

  return (
    <InfoCard title="Communication Quality">
      <div className="grid grid-cols-2 gap-3">
        {[
          { label: 'Call Clarity',           value: cq.callClarity },
          { label: 'Agent Interruptions',    value: String(cq.agentInterruptions) },
          { label: 'Customer Interruptions', value: String(cq.customerInterruptions) },
          { label: 'Background Voices',      value: cq.backgroundVoices ? 'Detected' : 'None' },
          { label: 'Response Latency',       value: cq.responseLatencyRisk },
        ].map(({ label, value }) => (
          <div key={label}>
            <div className="text-xs text-slate-400 mb-0.5">{label}</div>
            <div className="text-sm font-medium text-slate-800">{value}</div>
          </div>
        ))}
        <div>
          <div className="text-xs text-slate-400 mb-0.5">Customer Stress</div>
          <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${stressColour}`}>
            {cq.customerStress}
          </span>
        </div>
        {cq.emotionalAudioCues && (
          <div className="col-span-2">
            <div className="text-xs text-slate-400 mb-0.5">Emotional Audio Cues</div>
            <div className="text-sm text-slate-700">{cq.emotionalAudioCues}</div>
          </div>
        )}
        {cq.toneShifts && (
          <div className="col-span-2">
            <div className="text-xs text-slate-400 mb-0.5">Tone Shifts</div>
            <div className="text-sm text-slate-700">{cq.toneShifts}</div>
          </div>
        )}
      </div>

      {ld && (
        <div className="mt-4 pt-4 border-t border-slate-100">
          <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Language Detection</div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <div className="text-xs text-slate-400 mb-0.5">Primary Language</div>
              <div className="text-sm font-medium text-slate-800">{ld.primary_language}</div>
            </div>
            <div>
              <div className="text-xs text-slate-400 mb-0.5">Code Switching</div>
              <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${ld.code_switching ? 'bg-amber-50 text-amber-700' : 'bg-slate-100 text-slate-500'}`}>
                {ld.code_switching ? 'Detected' : 'None'}
              </span>
            </div>
            {ld.agent_language && (
              <div>
                <div className="text-xs text-slate-400 mb-0.5">Agent Language</div>
                <div className="text-sm font-medium text-slate-800">{ld.agent_language}</div>
              </div>
            )}
            {ld.customer_language && (
              <div>
                <div className="text-xs text-slate-400 mb-0.5">Customer Language</div>
                <div className="text-sm font-medium text-slate-800">{ld.customer_language}</div>
              </div>
            )}
            {ld.languages_detected?.length > 0 && (
              <div className="col-span-2">
                <div className="text-xs text-slate-400 mb-1.5">All Languages Detected</div>
                <div className="flex flex-wrap gap-1.5">
                  {ld.languages_detected.map(lang => (
                    <span key={lang} className="text-xs bg-brand-50 text-brand-600 px-2 py-0.5 rounded-full font-medium">
                      {lang}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </InfoCard>
  )
}

function SupervisorAlertCard({ data }: { data: FullResponse }) {
  const alert = data.analysis?.summary?.supervisor_alert
  if (!alert) return null

  return (
    <InfoCard title="Supervisor Alert">
      <div className="flex items-start gap-3 mb-4">
        <div className="w-9 h-9 bg-red-50 rounded-lg flex items-center justify-center shrink-0">
          <AlertTriangle className="w-4 h-4 text-red-500" />
        </div>
        <div>
          <div className="text-sm font-semibold text-red-700 mb-0.5">Distress Escalation Triggered</div>
          <div className="text-xs text-slate-400">{alert.timestamp} · Turn {alert.turn_index}</div>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 mb-3">
        <div>
          <div className="text-xs text-slate-400 mb-0.5">Distress Score</div>
          <div className="flex items-center gap-2">
            <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div
                className="h-full rounded-full bg-red-400"
                style={{ width: `${Math.round(alert.distress_score * 100)}%` }}
              />
            </div>
            <span className="text-sm font-semibold text-red-600 shrink-0">
              {Math.round(alert.distress_score * 100)}%
            </span>
          </div>
        </div>
      </div>
      <div>
        <div className="text-xs text-slate-400 mb-1">Reason</div>
        <p className="text-sm text-slate-700 leading-relaxed">{alert.reason}</p>
      </div>
    </InfoCard>
  )
}

function SummaryCard({ data }: { data: FullResponse }) {
  const summary = data.analysis!.summary
  const sentStyle = SENTIMENT_STYLE[summary.overall_sentiment] ?? { bg: 'bg-gray-50', text: 'text-gray-600' }
  return (
    <InfoCard title="Post-Call Summary">
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${sentStyle.bg} ${sentStyle.text}`}>
          {summary.overall_sentiment}
        </span>
        {summary.distress_escalation && (
          <span className="text-xs bg-red-100 text-red-700 px-2.5 py-1 rounded-full font-medium">
            Distress Escalation
          </span>
        )}
      </div>
      <p className="text-sm text-slate-700 leading-relaxed mb-4">{summary.narrative}</p>
      {summary.coaching_flags.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Coaching Flags</div>
          <ul className="flex flex-col gap-2">
            {summary.coaching_flags.map((flag, i) => (
              <li key={i} className="flex gap-2 text-sm text-slate-700">
                <span className="text-brand-300 shrink-0 mt-0.5">•</span>
                {flag}
              </li>
            ))}
          </ul>
        </div>
      )}
    </InfoCard>
  )
}

export function OverviewTab({ data }: { data: FullResponse }) {
  const turns = data.analysis!.turns

  return (
    <div className="flex flex-col gap-5">
      {/* Row 1: Summary + Voice Features */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <SummaryCard data={data} />
        {(data.voice_features && data.voice_features.length > 0)
          ? <VoiceFeatureCard voiceFeatures={data.voice_features} />
          : <NotAvailableCard title="Voice Features — Borrower (Librosa)" />
        }
      </div>

      {/* Supervisor alert — full width, only when triggered */}
      {data.analysis?.summary?.supervisor_alert && <SupervisorAlertCard data={data} />}

      {/* Row 2: Dialect + Demographics */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {data.dialect
          ? <DialectCard dialect={data.dialect} />
          : <NotAvailableCard title="Dialect" />
        }
        {data.demographics
          ? <DemographicsCard demographics={data.demographics} />
          : <NotAvailableCard title="Demographics" />
        }
      </div>

      {/* Row 3: Emotion Snapshot + Communication Quality */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {turns.length >= 2 && <EmotionSnapshot turns={turns} />}
        {data.communication_quality
          ? <CommunicationCard cq={data.communication_quality} />
          : <NotAvailableCard title="Communication Quality" />
        }
      </div>
    </div>
  )
}
