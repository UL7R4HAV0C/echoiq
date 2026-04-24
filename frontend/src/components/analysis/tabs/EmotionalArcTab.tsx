import { useMemo, useState, useRef } from 'react'
import { ResponsiveLine } from '@nivo/line'
import { AlertTriangle, ChevronDown, ChevronUp } from 'lucide-react'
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

    </div>
  )
}
