import { AlertTriangle, CheckCircle, TrendingUp } from 'lucide-react'
import { useState } from 'react'
import type { FullResponse, DemoTrajectoryPoint, AnalysisTurn } from '@/lib/types'
import { EMOTION_HEX } from '@/lib/utils'

function Section({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-6">
      <div className="mb-5">
        <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide">{title}</h3>
        {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
      </div>
      {children}
    </div>
  )
}

function DistressBarChart({
  turns,
  distressScores,
  distressFlags,
}: {
  turns: AnalysisTurn[]
  distressScores: number[]
  distressFlags: AnalysisTurn[]
}) {
  const [hovered, setHovered] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | null>(null)

  const activeIdx = hovered ?? selected
  const activeTurn = activeIdx !== null ? turns[activeIdx] : null
  const activeScore = activeIdx !== null ? distressScores[activeIdx] : null

  const handleClick = (i: number) => setSelected(selected === i ? null : i)

  return (
    <div>
      <div className="text-xs font-medium text-slate-500 mb-3">Distress intensity — turn by turn</div>
      <div className="flex gap-3">
        {/* Y-axis */}
        <div className="flex flex-col justify-between text-right shrink-0 w-7" style={{ height: 140 }}>
          {['100%', '80%', '60%', '40%', '20%', '0%'].map(l => (
            <span key={l} className={`text-xs leading-none ${l === '80%' ? 'text-red-500 font-medium' : 'text-slate-300'}`}>{l}</span>
          ))}
        </div>

        {/* Bars */}
        <div className="flex-1 flex flex-col gap-1.5">
          <div className="relative flex items-end gap-1" style={{ height: 140 }}>
            {/* 80% threshold line */}
            <div
              className="absolute inset-x-0 border-t-2 border-dashed border-red-400 pointer-events-none z-10"
              style={{ bottom: '80%' }}
            />

            {distressScores.map((score, i) => {
              const pct = Math.round(score * 100)
              const flagged = distressFlags.some(f => f.turn_index === turns[i].turn_index)
              const isActive = activeIdx === i
              const isSelected = selected === i
              return (
                <div
                  key={i}
                  className="flex-1 flex flex-col justify-end h-full cursor-pointer"
                  onMouseEnter={() => setHovered(i)}
                  onMouseLeave={() => setHovered(null)}
                  onClick={() => handleClick(i)}
                >
                  <div
                    className="w-full rounded-t transition-all duration-150"
                    style={{
                      height: `${Math.max(pct, 2)}%`,
                      background: flagged ? '#dc2626' : score >= 0.6 ? '#f87171' : score >= 0.3 ? '#bfdbfe' : '#dbeafe',
                      opacity: activeIdx !== null && !isActive ? 0.45 : 1,
                      outline: isSelected ? '2px solid #1d4ed8' : isActive ? '2px solid #64748b' : 'none',
                      outlineOffset: '1px',
                    }}
                  />
                </div>
              )
            })}
          </div>

          {/* Turn labels + emotion dots */}
          <div className="flex gap-1">
            {turns.map((turn, i) => (
              <div
                key={i}
                className="flex-1 flex flex-col items-center gap-0.5 cursor-pointer"
                onMouseEnter={() => setHovered(i)}
                onMouseLeave={() => setHovered(null)}
                onClick={() => handleClick(i)}
              >
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ background: EMOTION_HEX[turn.emotion] ?? '#94a3b8' }}
                />
                <span className={`text-xs leading-none ${activeIdx === i ? 'text-slate-700 font-semibold' : 'text-slate-400'}`}>
                  T{turn.turn_index + 1}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Detail panel */}
      <div className={`mt-3 rounded-xl border px-4 py-3 transition-all duration-150 ${
        activeTurn
          ? distressFlags.some(f => f.turn_index === activeTurn.turn_index)
            ? 'bg-red-50 border-red-200'
            : 'bg-slate-50 border-slate-100'
          : 'bg-slate-50 border-slate-100 opacity-40'
      }`}>
        {activeTurn && activeScore !== null ? (
          <div className="flex items-start gap-4">
            <div className="flex flex-col gap-0.5 shrink-0">
              <span className="text-xs text-slate-400">Turn</span>
              <span className="text-sm font-bold text-slate-800">T{activeTurn.turn_index + 1}</span>
              <span className="text-xs text-slate-400">{activeTurn.start_time}</span>
            </div>
            <div className="flex flex-col gap-0.5 shrink-0">
              <span className="text-xs text-slate-400">Distress intensity</span>
              <span className={`text-2xl font-bold leading-none ${Math.round(activeScore * 100) >= 80 ? 'text-red-600' : 'text-slate-800'}`}>
                {Math.round(activeScore * 100)}%
              </span>
              {distressFlags.some(f => f.turn_index === activeTurn.turn_index) && (
                <span className="text-xs text-red-600 font-medium flex items-center gap-1 mt-0.5">
                  <AlertTriangle className="w-3 h-3" /> Escalated
                </span>
              )}
            </div>
            <div className="flex flex-col gap-0.5 shrink-0">
              <span className="text-xs text-slate-400">Dominant emotion</span>
              <div className="flex items-center gap-1.5 mt-0.5">
                <span className="w-2.5 h-2.5 rounded-full" style={{ background: EMOTION_HEX[activeTurn.emotion] ?? '#94a3b8' }} />
                <span className="text-sm font-semibold text-slate-700">{activeTurn.emotion}</span>
              </div>
            </div>
            <div className="flex flex-col gap-0.5 flex-1 min-w-0">
              <span className="text-xs text-slate-400">Rationale</span>
              <p className="text-xs text-slate-600 italic leading-relaxed">{activeTurn.rationale}</p>
            </div>
          </div>
        ) : (
          <p className="text-xs text-slate-400 text-center">Click or hover a bar to see turn details</p>
        )}
      </div>

      {/* Legend */}
      <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100">
        <div className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm bg-red-500 shrink-0" />
          <span className="text-xs text-slate-500">Escalated (&gt;80%)</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm bg-red-300 shrink-0" />
          <span className="text-xs text-slate-500">Elevated (30–80%)</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm bg-blue-200 shrink-0" />
          <span className="text-xs text-slate-500">Low (&lt;30%)</span>
        </div>
        <span className="text-xs text-slate-400 ml-auto">Dots = dominant emotion</span>
      </div>
    </div>
  )
}

function DistressEscalationCard({ data }: { data: FullResponse }) {
  const alert = data.analysis?.summary?.supervisor_alert
  const escalated = data.analysis?.summary?.distress_escalation ?? false
  const distressFlags = data.analysis?.turns.filter(t => t.distress_flag) ?? []
  const turns = data.analysis?.turns ?? []

  const hasDistressIntensity = turns.some(t => t.distress_intensity != null)
  const distressScores = turns.map(t => t.distress_intensity ?? 0)
  const maxDistress = Math.max(...distressScores, 0)

  return (
    <Section
      title="Distress Escalation Alert"
      subtitle="Supervisor is notified when distress intensity crosses 0.80 and Distress is the dominant emotion mid-call"
    >
      <div className="flex flex-col gap-6">

        {/* How it works */}
        <div className="grid grid-cols-3 gap-3">
          {[
            {
              step: '1',
              heading: 'Tracked every turn',
              body: 'The system scores borrower distress on every turn of the call, in real time.',
            },
            {
              step: '2',
              heading: 'Threshold at 80%',
              body: 'When distress intensity crosses 80% and Distress is the dominant emotion, the turn is flagged and a supervisor alert is raised.',
            },
            {
              step: '3',
              heading: 'Alert raised',
              body: 'The supervisor receives the turn number, timestamp, distress intensity, and the reason.',
            },
          ].map(({ step, heading, body }) => (
            <div key={step} className="bg-slate-50 border border-slate-100 rounded-xl p-4">
              <div className="w-6 h-6 rounded-full bg-brand-100 text-brand-700 text-xs font-bold flex items-center justify-center mb-2.5">
                {step}
              </div>
              <div className="text-sm font-semibold text-slate-700 mb-1">{heading}</div>
              <div className="text-xs text-slate-500 leading-relaxed">{body}</div>
            </div>
          ))}
        </div>

        {/* Distress score bar chart */}
        {turns.length > 0 && (
          hasDistressIntensity ? (
            <DistressBarChart
              turns={turns}
              distressScores={distressScores}
              distressFlags={distressFlags}
            />
          ) : (
            <div className="flex flex-col items-center justify-center py-8 gap-1.5 bg-slate-50 border border-slate-100 rounded-xl">
              <span className="text-sm text-slate-400 font-medium">Not available</span>
              <span className="text-xs text-slate-300">Distress intensity requires audio — transcript-only analysis</span>
            </div>
          )
        )}

        {/* Result for this call */}
        <div>
          <div className="text-xs font-medium text-slate-400 uppercase tracking-wide mb-2.5">Result for this call</div>
          {escalated ? (
            <div className="flex flex-col gap-3">
              <div className="flex items-center gap-2 bg-red-50 border border-red-200 rounded-xl px-4 py-3">
                <AlertTriangle className="w-4 h-4 text-red-500 shrink-0" />
                <span className="text-sm font-semibold text-red-700">Distress escalation triggered</span>
                <span className="text-xs text-red-500 ml-auto">{distressFlags.length} turn{distressFlags.length !== 1 ? 's' : ''} flagged</span>
              </div>
              {alert && (
                <div className="grid grid-cols-2 gap-3">
                  <div className="bg-white border border-slate-100 rounded-xl p-4">
                    <div className="text-xs text-slate-400 mb-1">Triggered at</div>
                    <div className="text-sm font-semibold text-slate-800">Turn {alert.turn_index} · {alert.timestamp}</div>
                  </div>
                  <div className="bg-white border border-slate-100 rounded-xl p-4">
                    <div className="text-xs text-slate-400 mb-1">Distress intensity at trigger</div>
                    <div className="flex items-center gap-2">
                      <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                        <div className="h-full rounded-full bg-red-500" style={{ width: `${Math.round(alert.distress_score * 100)}%` }} />
                      </div>
                      <span className="text-sm font-bold text-red-600 shrink-0">{Math.round(alert.distress_score * 100)}%</span>
                    </div>
                  </div>
                  <div className="col-span-2 bg-white border border-slate-100 rounded-xl p-4">
                    <div className="text-xs text-slate-400 mb-1">Reason</div>
                    <p className="text-sm text-slate-700 leading-relaxed">{alert.reason}</p>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-2 bg-green-50 border border-green-200 rounded-xl px-4 py-3">
              <CheckCircle className="w-4 h-4 text-green-500 shrink-0" />
              <div>
                <div className="text-sm font-semibold text-green-700">No escalation</div>
                <div className="text-xs text-green-600">
                  Peak distress intensity was {Math.round(maxDistress * 100)}% — stayed below the 80% threshold throughout the call
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </Section>
  )
}

const DIMS = ['age_bracket', 'gender', 'education', 'urban_rural', 'region'] as const
const DIM_LABELS: Record<string, string> = {
  age_bracket: 'Age',
  gender: 'Gender',
  education: 'Education',
  urban_rural: 'Urban / Rural',
  region: 'Region',
}

const CONF_PILL: Record<string, string> = {
  high:   'bg-green-100 text-green-700 border border-green-200',
  medium: 'bg-amber-100 text-amber-700 border border-amber-200',
  low:    'bg-slate-100 text-slate-500 border border-slate-200',
}

const CHECKPOINT_LABEL = ['Start of call', '25% through', 'Halfway', '75% through', 'End of call']

function TrajectoryCard({ trajectory }: { trajectory: DemoTrajectoryPoint[] }) {
  return (
    <Section
      title="Demographic Confidence Trajectory"
      subtitle="What the system heard at each point in the call, and how confident it became about the borrower's profile"
    >
      <div className="flex flex-col gap-3">
        {trajectory.map((pt, i) => (
          <div key={i} className="border border-slate-100 rounded-xl overflow-hidden">
            {/* Checkpoint header */}
            <div className="flex items-center gap-3 px-4 py-2.5 bg-slate-50 border-b border-slate-100">
              <span className="text-xs font-semibold text-slate-700">
                {CHECKPOINT_LABEL[i] ?? `Turn ${pt.at_turn_index}`}
              </span>
              <span className="text-xs text-slate-400">Turn {pt.at_turn_index} · {pt.timestamp}</span>
            </div>

            <div className="px-4 py-3 flex flex-col gap-3">
              {/* What was heard */}
              <p className="text-sm text-slate-700 leading-relaxed">
                <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide mr-2">Heard</span>
                {pt.note}
              </p>

              {/* Confidence badges */}
              <div className="grid grid-cols-5 gap-2">
                {DIMS.map(dim => {
                  const conf = pt[dim] as 'low' | 'medium' | 'high'
                  return (
                    <div key={dim} className="flex flex-col gap-1">
                      <span className="text-xs text-slate-400">{DIM_LABELS[dim]}</span>
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium capitalize text-center ${CONF_PILL[conf]}`}>
                        {conf}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        ))}

        {/* Legend */}
        <div className="flex items-center gap-4 pt-1">
          {(['high', 'medium', 'low'] as const).map(c => (
            <div key={c} className="flex items-center gap-1.5">
              <span className={`text-xs px-2 py-0.5 rounded-full font-medium capitalize ${CONF_PILL[c]}`}>{c}</span>
              <span className="text-xs text-slate-400">
                {c === 'high' ? 'clear signal' : c === 'medium' ? 'some evidence' : 'little evidence'}
              </span>
            </div>
          ))}
        </div>
      </div>
    </Section>
  )
}

export function BonusTab({ data }: { data: FullResponse }) {
  const trajectory = data.analysis?.summary?.demographic_confidence_trajectory ?? []

  return (
    <div className="flex flex-col gap-5">
      <div className="bg-brand-50 border border-brand-100 rounded-xl px-5 py-4">
        <div className="flex items-center gap-3 mb-1">
          <span className="text-sm font-semibold text-brand-900">EchoIQ — Bonus Challenge</span>
          <span className="text-xs bg-brand-100 text-brand-700 px-2.5 py-0.5 rounded-full font-medium">Track 2 · Difficulty 4/4</span>
        </div>
        <p className="text-xs text-brand-800 leading-relaxed">
          Two additional capabilities beyond the core requirements: a real-time supervisor alert when distress intensity crosses 0.80 with Distress as the dominant emotion,
          and a turn-by-turn view of how demographic confidence builds as the conversation unfolds.
        </p>
      </div>

      <DistressEscalationCard data={data} />

      {trajectory.length > 0 && <TrajectoryCard trajectory={trajectory} />}
    </div>
  )
}
