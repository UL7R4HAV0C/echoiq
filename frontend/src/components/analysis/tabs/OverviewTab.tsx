'use client'
import type { FullResponse, Demographics, CommunicationQuality, Dialect } from '@/lib/types'
import { CONFIDENCE_STYLE, SENTIMENT_STYLE } from '@/lib/utils'

function InfoCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5">
      <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">{title}</h3>
      {children}
    </div>
  )
}

function DialectCard({ dialect }: { dialect: Dialect }) {
  const confStyle = CONFIDENCE_STYLE[dialect.confidence]
  return (
    <InfoCard title="Dialect">
      <div className="flex items-center gap-3 mb-3">
        <span className="text-lg font-semibold text-slate-900">
          {dialect.dialect_group.replace(/_/g, ' ')}
        </span>
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${confStyle.bg} ${confStyle.text}`}>
          {dialect.confidence}
        </span>
      </div>
      {dialect.dialect_markers.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-3">
          {dialect.dialect_markers.map(m => (
            <span key={m} className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded-full">{m}</span>
          ))}
        </div>
      )}
      {dialect.notes && <p className="text-xs text-slate-500 leading-relaxed">{dialect.notes}</p>}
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
  return (
    <InfoCard title="Demographics">
      <div className="flex flex-col gap-3">
        {dims.map(({ key, label }) => {
          const dim = demographics[key]
          const confStyle = CONFIDENCE_STYLE[dim.confidence]
          return (
            <div key={key}>
              <div className="flex items-center justify-between mb-0.5">
                <span className="text-sm text-slate-700">{label}</span>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-slate-900">{dim.value}</span>
                  <span className={`text-xs px-1.5 py-0.5 rounded font-medium ${confStyle.bg} ${confStyle.text}`}>
                    {dim.confidence}
                  </span>
                </div>
              </div>
              <p className="text-xs text-slate-400 italic">{dim.confidence_note}</p>
            </div>
          )
        })}
      </div>
    </InfoCard>
  )
}

function CommunicationCard({ cq }: { cq: CommunicationQuality }) {
  return (
    <InfoCard title="Communication Quality">
      <div className="grid grid-cols-2 gap-3">
        {[
          { label: 'Call Clarity',           value: cq.callClarity },
          { label: 'Customer Stress',        value: cq.customerStress },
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
    </InfoCard>
  )
}

function SummaryCard({ data }: { data: FullResponse }) {
  const summary = data.analysis!.summary
  const sentStyle = SENTIMENT_STYLE[summary.overall_sentiment] ?? { bg: 'bg-gray-50', text: 'text-gray-600' }
  return (
    <InfoCard title="Post-Call Summary">
      <div className="flex items-center gap-2 mb-3">
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${sentStyle.bg} ${sentStyle.text}`}>
          {summary.overall_sentiment}
        </span>
        {summary.distress_escalation && (
          <span className="text-xs bg-red-100 text-red-700 px-2 py-0.5 rounded-full font-medium">
            🚨 Distress Escalation
          </span>
        )}
      </div>
      <p className="text-sm text-slate-700 leading-relaxed mb-4">{summary.narrative}</p>
      {summary.coaching_flags.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Coaching Flags</div>
          <ul className="flex flex-col gap-1.5">
            {summary.coaching_flags.map((flag, i) => (
              <li key={i} className="flex gap-2 text-sm text-slate-700">
                <span className="text-blue-400 shrink-0">•</span>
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
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
      {data.dialect && <DialectCard dialect={data.dialect} />}
      {data.demographics && <DemographicsCard demographics={data.demographics} />}
      {data.communication_quality && <CommunicationCard cq={data.communication_quality} />}
      <SummaryCard data={data} />
    </div>
  )
}
