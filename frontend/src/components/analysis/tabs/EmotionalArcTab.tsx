import { useMemo, useState, useRef } from 'react'
import { ResponsiveLine } from '@nivo/line'
import { AlertTriangle, CheckCircle, ChevronDown, ChevronUp } from 'lucide-react'
import type { FullResponse, AnalysisTurn, DemoTrajectoryPoint } from '@/lib/types'
import { EMOTION_HEX, getEmotionStyle } from '@/lib/utils'

function StatPill({ label, value, dot }: { label: string; value: string; dot?: string }) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl px-5 py-4 flex items-center gap-3">
      {dot && <span className="w-3 h-3 rounded-full shrink-0" style={{ background: dot }} />}
      <div>
        <div className="text-xs text-slate-400 font-medium uppercase tracking-wide mb-0.5">{label}</div>
        <div className="text-lg font-semibold text-slate-900">{value}</div>
      </div>
    </div>
  )
}

function TurnRow({ turn, index }: { turn: AnalysisTurn; index: number }) {
  const [open, setOpen] = useState(false)
  const style = getEmotionStyle(turn.emotion)
  const intPct = turn.intensity != null ? Math.round(turn.intensity * 100) : null

  return (
    <div className={[
      'border rounded-xl border-l-4 bg-white',
      style.leftBorder, style.border,
      turn.distress_flag ? 'ring-1 ring-red-200' : '',
    ].join(' ')}>
      <button
        className="w-full flex items-center gap-3 px-4 py-3 text-left"
        onClick={() => setOpen(o => !o)}
      >
        <span className="text-xs font-mono text-slate-400 shrink-0 w-6">T{index + 1}</span>
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium shrink-0 ${style.bg} ${style.text}`}>
          {turn.emotion}
        </span>
        <div className="flex-1 flex items-center gap-2 min-w-0">
          {intPct != null ? (
            <>
              <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full"
                  style={{ width: `${intPct}%`, background: EMOTION_HEX[turn.emotion] ?? '#93C5FD' }}
                />
              </div>
              <span className="text-xs text-slate-400 shrink-0 w-8 text-right">{intPct}%</span>
            </>
          ) : (
            <span className="text-xs text-slate-300 shrink-0">N/A</span>
          )}
        </div>
        {turn.distress_flag && <AlertTriangle className="w-3.5 h-3.5 text-red-500 shrink-0" />}
        <span className="text-xs text-slate-300 shrink-0 hidden sm:block">{turn.start_time}</span>
        {open
          ? <ChevronUp className="w-4 h-4 text-slate-300 shrink-0" />
          : <ChevronDown className="w-4 h-4 text-slate-300 shrink-0" />
        }
      </button>

      {open && (
        <div className="px-4 pb-4 pt-2 border-t border-slate-100 flex flex-col gap-3">
          <p className="text-xs text-slate-500 italic leading-relaxed">{turn.rationale}</p>

          <div className="grid grid-cols-3 gap-2">
            {Object.entries(turn.probabilities)
              .sort((a, b) => b[1] - a[1])
              .slice(0, 6)
              .map(([emo, prob]) => (
                <div key={emo} className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: EMOTION_HEX[emo] ?? '#94a3b8' }} />
                  <span className="text-xs text-slate-500 truncate">{emo}</span>
                  <span className="text-xs text-slate-400 ml-auto">{Math.round(prob * 100)}%</span>
                </div>
              ))
            }
          </div>

          <div className={`text-xs px-3 py-2.5 rounded-lg border ${style.bg} ${style.text} ${style.border}`}>
            💬 {turn.agent_guidance}
          </div>
        </div>
      )}
    </div>
  )
}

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
        <div className="flex flex-col justify-between text-right shrink-0 w-7" style={{ height: 140 }}>
          {['100%', '80%', '60%', '40%', '20%', '0%'].map(l => (
            <span key={l} className={`text-xs leading-none ${l === '80%' ? 'text-red-500 font-medium' : 'text-slate-300'}`}>{l}</span>
          ))}
        </div>
        <div className="flex-1 flex flex-col gap-1.5">
          <div className="relative flex items-end gap-1" style={{ height: 140 }}>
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
          <div className="flex gap-1">
            {turns.map((turn, i) => (
              <div
                key={i}
                className="flex-1 flex flex-col items-center gap-0.5 cursor-pointer"
                onMouseEnter={() => setHovered(i)}
                onMouseLeave={() => setHovered(null)}
                onClick={() => handleClick(i)}
              >
                <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: EMOTION_HEX[turn.emotion] ?? '#94a3b8' }} />
                <span className={`text-xs leading-none ${activeIdx === i ? 'text-slate-700 font-semibold' : 'text-slate-400'}`}>
                  T{turn.turn_index + 1}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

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
  const [howOpen, setHowOpen] = useState(false)

  const hasDistressIntensity = turns.some(t => t.distress_intensity != null)
  const distressScores = turns.map(t => t.distress_intensity ?? 0)
  const maxDistress = Math.max(...distressScores, 0)

  return (
    <Section
      title="Distress Escalation Alert"
      subtitle="Supervisor is notified when distress intensity crosses 0.80 and Distress is the dominant emotion mid-call"
    >
      <div className="flex flex-col gap-6">
        <button
          type="button"
          onClick={() => setHowOpen(o => !o)}
          className="self-start flex items-center gap-1.5 text-xs text-slate-400 hover:text-brand-600 transition-colors"
        >
          {howOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          How does this work?
        </button>

        {howOpen && (
          <div className="grid grid-cols-3 gap-3">
            {[
              { step: '1', heading: 'Tracked every turn', body: 'The system scores borrower distress on every turn of the call, in real time.' },
              { step: '2', heading: 'Threshold at 80%', body: 'When distress intensity crosses 80% and Distress is the dominant emotion, the turn is flagged and a supervisor alert is raised.' },
              { step: '3', heading: 'Alert raised', body: 'The supervisor receives the turn number, timestamp, distress intensity, and the reason.' },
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
        )}

        {turns.length > 0 && (
          hasDistressIntensity ? (
            <DistressBarChart turns={turns} distressScores={distressScores} distressFlags={distressFlags} />
          ) : (
            <div className="flex flex-col items-center justify-center py-8 gap-1.5 bg-slate-50 border border-slate-100 rounded-xl">
              <span className="text-sm text-slate-400 font-medium">Not available</span>
              <span className="text-xs text-slate-300">Distress intensity requires audio — transcript-only analysis</span>
            </div>
          )
        )}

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
            <div className="flex items-center gap-3 px-4 py-2.5 bg-slate-50 border-b border-slate-100">
              <span className="text-xs font-semibold text-slate-700">
                {CHECKPOINT_LABEL[i] ?? `Turn ${pt.at_turn_index}`}
              </span>
              <span className="text-xs text-slate-400">Turn {pt.at_turn_index} · {pt.timestamp}</span>
            </div>
            <div className="px-4 py-3 flex flex-col gap-3">
              <p className="text-sm text-slate-700 leading-relaxed">
                <span className="text-xs font-semibold text-slate-400 uppercase tracking-wide mr-2">Heard</span>
                {pt.note}
              </p>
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

const CONF_STYLES = {
  high:   { bg: 'bg-green-100',  ring: 'ring-green-400',  dot: 'bg-green-500',  label: 'text-green-700' },
  medium: { bg: 'bg-amber-100',  ring: 'ring-amber-400',  dot: 'bg-amber-500',  label: 'text-amber-700' },
  low:    { bg: 'bg-slate-100',  ring: 'ring-slate-300',  dot: 'bg-slate-400',  label: 'text-slate-500' },
} as const

const DEMO_DIMS: { key: keyof Omit<DemoTrajectoryPoint, 'at_turn_index' | 'timestamp' | 'note'>; label: string }[] = [
  { key: 'age_bracket', label: 'Age Bracket' },
  { key: 'gender',      label: 'Gender' },
  { key: 'education',   label: 'Education' },
  { key: 'urban_rural', label: 'Urban / Rural' },
  { key: 'region',      label: 'Region' },
]

function ConfidenceGrid({ trajectory }: { trajectory: DemoTrajectoryPoint[] }) {
  const [activeCell, setActiveCell] = useState<{ row: number; col: number } | null>(null)
  const tooltipRef = useRef<HTMLDivElement>(null)

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs border-separate border-spacing-1">
        <thead>
          <tr>
            <th className="text-left text-slate-400 font-medium pb-2 pr-3 min-w-[100px]">Dimension</th>
            {trajectory.map((pt, i) => (
              <th key={i} className="text-center text-slate-400 font-medium pb-2 min-w-[72px]">
                <div>T{pt.at_turn_index}</div>
                <div className="text-slate-300 font-normal">{pt.timestamp}</div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {DEMO_DIMS.map((dim, rowIdx) => (
            <tr key={dim.key}>
              <td className="text-slate-600 font-medium py-1 pr-3">{dim.label}</td>
              {trajectory.map((pt, colIdx) => {
                const conf = pt[dim.key] as 'low' | 'medium' | 'high'
                const style = CONF_STYLES[conf]
                const isActive = activeCell?.row === rowIdx && activeCell?.col === colIdx
                return (
                  <td key={colIdx} className="text-center py-1">
                    <div className="relative inline-block">
                      <button
                        className={[
                          'w-8 h-8 rounded-lg flex items-center justify-center mx-auto transition-all',
                          style.bg,
                          isActive ? `ring-2 ${style.ring}` : '',
                        ].join(' ')}
                        onClick={() => setActiveCell(isActive ? null : { row: rowIdx, col: colIdx })}
                        title={`${dim.label} at T${pt.at_turn_index}: ${conf} — ${pt.note}`}
                      >
                        <span className={`w-2.5 h-2.5 rounded-full ${style.dot}`} />
                      </button>
                    </div>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>

      {/* Legend */}
      <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100">
        {Object.entries(CONF_STYLES).map(([level, s]) => (
          <div key={level} className="flex items-center gap-1.5">
            <span className={`w-2.5 h-2.5 rounded-full ${s.dot}`} />
            <span className="text-xs text-slate-500 capitalize">{level}</span>
          </div>
        ))}
        <span className="text-xs text-slate-400 ml-auto">Click a cell for evidence note</span>
      </div>

      {/* Evidence note panel */}
      {activeCell !== null && trajectory[activeCell.col] && (
        <div ref={tooltipRef} className="mt-3 bg-slate-50 border border-slate-100 rounded-xl px-4 py-3">
          <div className="flex items-center gap-2 mb-1.5">
            <span className="text-xs font-semibold text-slate-600">
              {DEMO_DIMS[activeCell.row].label} — T{trajectory[activeCell.col].at_turn_index}
            </span>
            <span className={[
              'text-xs px-2 py-0.5 rounded-full font-medium capitalize',
              CONF_STYLES[trajectory[activeCell.col][DEMO_DIMS[activeCell.row].key] as 'low'|'medium'|'high'].bg,
              CONF_STYLES[trajectory[activeCell.col][DEMO_DIMS[activeCell.row].key] as 'low'|'medium'|'high'].label,
            ].join(' ')}>
              {trajectory[activeCell.col][DEMO_DIMS[activeCell.row].key]}
            </span>
          </div>
          <p className="text-xs text-slate-500 italic leading-relaxed">{trajectory[activeCell.col].note}</p>
        </div>
      )}
    </div>
  )
}

export function EmotionalArcTab({ data }: { data: FullResponse }) {
  const turns = data.analysis!.turns
  const trajectory = data.analysis!.summary.demographic_confidence_trajectory
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null)

  const xLabels = useMemo(
    () => turns.map((t, i) => t.start_time || `T${i + 1}`),
    [turns]
  )

  // Map for O(1) tooltip lookup — Nivo doesn't reliably pass extra data through points
  const turnByX = useMemo(
    () => new Map(xLabels.map((x, i) => [x, turns[i]])),
    [xLabels, turns]
  )

  const nivoData = useMemo(() => [{
    id: 'Intensity',
    data: xLabels
      .map((x, i) => ({ x, y: turns[i].intensity ?? null, emotion: turns[i].emotion }))
      .filter(pt => pt.y != null),
  }], [xLabels, turns])

  const hasIntensity = turns.some(t => t.intensity != null)
  const intensityTurns = turns.filter(t => t.intensity != null)
  const avgIntensity = intensityTurns.length > 0
    ? intensityTurns.reduce((s, t) => s + (t.intensity as number), 0) / intensityTurns.length
    : null
  const distressCount = turns.filter(t => t.distress_flag).length
  const topEmotion = Object.entries(
    turns.reduce((acc, t) => ({ ...acc, [t.emotion]: (acc[t.emotion] || 0) + 1 }), {} as Record<string, number>)
  ).sort((a, b) => b[1] - a[1])[0]?.[0] ?? '—'

  const selectedTurn = selectedIdx !== null ? turns[selectedIdx] : null

  return (
    <div className="flex flex-col gap-5">

      {/* Stats strip */}
      <div className="grid grid-cols-3 gap-4">
        <StatPill label="Avg Intensity" value={avgIntensity != null ? `${Math.round(avgIntensity * 100)}%` : 'N/A'} />
        <StatPill label="Dominant Emotion" value={topEmotion} dot={EMOTION_HEX[topEmotion]} />
        <StatPill
          label="Distress Flags"
          value={distressCount === 0 ? 'None' : `${distressCount} turn${distressCount > 1 ? 's' : ''}`}
        />
      </div>

      {/* Chart + emotion strip */}
      <div className="bg-white border border-slate-200 rounded-xl p-6">
        <div className="mb-5">
          <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide">
            Emotion Arc — Turn by Turn
          </h3>
          <p className="text-xs text-slate-400 mt-0.5">
            How strongly each emotion is expressed across the call
          </p>
        </div>

        {hasIntensity ? (
          <div style={{ height: 300 }}>
            <ResponsiveLine
              data={nivoData}
              margin={{ top: 10, right: 24, bottom: 44, left: 52 }}
              xScale={{ type: 'point' }}
              yScale={{ type: 'linear', min: 0, max: 1 }}
              curve="monotoneX"
              colors={['#2563EB']}
              lineWidth={2.5}
              enableArea
              areaOpacity={0.07}
              enablePoints
              pointSize={12}
              pointColor={({ data }: { data: { emotion?: string } }) => EMOTION_HEX[data.emotion ?? ''] ?? '#2563EB'}
              pointBorderWidth={2.5}
              pointBorderColor="#ffffff"
              useMesh
              crosshairType="x"
              layers={['grid', 'axes', 'areas', 'crosshair', 'lines', 'points', 'slices', 'mesh', 'legends']}
              axisLeft={{
                tickSize: 0,
                tickPadding: 10,
                tickValues: [0, 0.25, 0.5, 0.75, 1],
                format: (v: number) => `${Math.round(v * 100)}%`,
              }}
              axisBottom={{
                tickSize: 0,
                tickPadding: 8,
                tickRotation: turns.length > 8 ? -30 : 0,
              }}
              gridYValues={[0.25, 0.5, 0.75, 1]}
              theme={{
                background: '#fff',
                text: { fill: '#94A3B8', fontSize: 11, fontFamily: 'Space Grotesk, sans-serif' },
                grid: { line: { stroke: '#F1F5F9', strokeWidth: 1 } },
                crosshair: { line: { stroke: '#2563EB', strokeWidth: 1, strokeOpacity: 0.25 } },
              }}
              tooltip={({ point }) => {
                const turn = turnByX.get(String(point.data.x))
                if (!turn) return null
                const colour = EMOTION_HEX[turn.emotion] ?? '#94a3b8'
                const intPct = turn.intensity != null ? Math.round(turn.intensity * 100) : null
                return (
                  <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-lg text-xs max-w-[220px] pointer-events-none">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: colour }} />
                      <span className="font-semibold text-slate-800">{turn.emotion}</span>
                      <span className="text-slate-400 ml-auto">{String(point.data.x)}</span>
                    </div>
                    {intPct != null && (
                      <div className="flex items-center gap-2 mb-2.5">
                        <span className="text-slate-400">Strength</span>
                        <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div className="h-full rounded-full" style={{ width: `${intPct}%`, background: colour }} />
                        </div>
                        <span className="text-slate-600 font-medium shrink-0">{intPct}%</span>
                      </div>
                    )}
                    <p className="text-slate-400 leading-relaxed border-t border-slate-100 pt-2">{turn.rationale}</p>
                    {turn.distress_flag && (
                      <div className="mt-2 flex items-center gap-1 text-red-600 font-medium">
                        <AlertTriangle className="w-3 h-3" /> Distress escalation
                      </div>
                    )}
                  </div>
                )
              }}
            />
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center h-48 gap-2">
            <span className="text-sm text-slate-400 font-medium">Not available</span>
            <span className="text-xs text-slate-300">Intensity arc requires audio — transcript-only analysis</span>
          </div>
        )}

        {/* Emotion strip */}
        <div className="mt-5 pt-4 border-t border-slate-100">
          <div className="text-xs font-medium text-slate-400 uppercase tracking-wide mb-3">
            Emotion at each turn — click to inspect
          </div>
          <div className="flex gap-2 flex-wrap">
            {turns.map((turn, i) => (
              <button
                key={i}
                onClick={() => setSelectedIdx(selectedIdx === i ? null : i)}
                className="flex flex-col items-center gap-1 group"
                title={`T${i + 1}: ${turn.emotion}${turn.intensity != null ? ` (${Math.round(turn.intensity * 100)}%)` : ''}`}
              >
                <div
                  className={[
                    'w-7 h-7 rounded-lg border-2 transition-all duration-150 group-hover:scale-110',
                    selectedIdx === i ? 'border-slate-800 scale-110 shadow-sm' : 'border-transparent',
                  ].join(' ')}
                  style={{ background: EMOTION_HEX[turn.emotion] ?? '#93C5FD' }}
                />
                {turn.distress_flag && (
                  <div className="w-1.5 h-1.5 rounded-full bg-red-500" />
                )}
              </button>
            ))}
          </div>

          {selectedTurn && (
            <div className="mt-3 bg-slate-50 border border-slate-100 rounded-xl px-4 py-3">
              <div className="flex items-center gap-2 mb-1.5">
                <span
                  className="text-xs px-2 py-0.5 rounded-full font-medium text-white"
                  style={{ background: EMOTION_HEX[selectedTurn.emotion] ?? '#94a3b8' }}
                >
                  {selectedTurn.emotion}
                </span>
                <span className="text-xs text-slate-400">{selectedTurn.start_time}</span>
                {selectedTurn.intensity != null && (
                  <span className="text-xs font-medium text-slate-600 ml-auto">
                    {Math.round(selectedTurn.intensity * 100)}% intensity
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 italic leading-relaxed">{selectedTurn.rationale}</p>
              {selectedTurn.distress_flag && (
                <div className="mt-1.5 flex items-center gap-1 text-xs text-red-600 font-medium">
                  <AlertTriangle className="w-3 h-3" /> Distress escalation detected
                </div>
              )}
            </div>
          )}
        </div>

        {/* Emotion legend */}
        <div className="flex flex-wrap gap-3 mt-4 pt-4 border-t border-slate-100">
          {Object.entries(EMOTION_HEX).map(([emotion, colour]) => (
            <div key={emotion} className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="w-2 h-2 rounded-full shrink-0" style={{ background: colour }} />
              {emotion}
            </div>
          ))}
        </div>
      </div>

      <DistressEscalationCard data={data} />

      {trajectory.length > 0 && <TrajectoryCard trajectory={trajectory} />}

    </div>
  )
}
