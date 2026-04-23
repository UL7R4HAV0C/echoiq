'use client'
import {
  LineChart, Line, XAxis, YAxis, Tooltip,
  ResponsiveContainer, ReferenceLine,
} from 'recharts'
import type { FullResponse } from '@/lib/types'
import { EMOTION_HEX } from '@/lib/utils'

interface ChartPoint {
  index: number
  start_time: string
  intensity: number
  emotion: string
  distress_flag: boolean
  rationale: string
}

function CustomDot(props: { cx?: number; cy?: number; payload?: ChartPoint }) {
  const { cx = 0, cy = 0, payload } = props
  if (!payload) return null
  const colour = EMOTION_HEX[payload.emotion] ?? '#94a3b8'
  const r = payload.distress_flag ? 9 : 5
  return (
    <circle
      cx={cx} cy={cy} r={r}
      fill={colour}
      stroke={payload.distress_flag ? '#dc2626' : colour}
      strokeWidth={payload.distress_flag ? 2.5 : 0}
    />
  )
}

function CustomTooltip({ active, payload }: { active?: boolean; payload?: Array<{ payload: ChartPoint }> }) {
  if (!active || !payload?.[0]) return null
  const p = payload[0].payload
  const colour = EMOTION_HEX[p.emotion] ?? '#94a3b8'
  return (
    <div className="bg-white border border-slate-200 rounded-lg p-3 shadow-lg text-xs max-w-xs">
      <div className="flex items-center gap-2 mb-1">
        <span className="w-2 h-2 rounded-full inline-block shrink-0" style={{ background: colour }} />
        <span className="font-semibold text-slate-800">{p.emotion}</span>
        <span className="text-slate-400">{p.start_time}</span>
      </div>
      <div className="text-slate-600 mb-1">Intensity: {(p.intensity * 100).toFixed(0)}%</div>
      <div className="text-slate-500 leading-relaxed">{p.rationale}</div>
      {p.distress_flag && <div className="mt-1 text-red-600 font-medium">🚨 Distress escalation triggered</div>}
    </div>
  )
}

export function EmotionalArcTab({ data }: { data: FullResponse }) {
  const turns = data.analysis!.turns

  const chartData: ChartPoint[] = turns.map((t, i) => ({
    index: i,
    start_time: t.start_time,
    intensity: t.intensity,
    emotion: t.emotion,
    distress_flag: t.distress_flag ?? false,
    rationale: t.rationale,
  }))

  const trajectory = data.analysis!.summary.demographic_confidence_trajectory

  return (
    <div className="flex flex-col gap-8">
      <div className="bg-white border border-slate-200 rounded-xl p-5">
        <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">
          Borrower Emotion Intensity — Turn by Turn
        </h3>
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={chartData} margin={{ top: 10, right: 10, bottom: 10, left: 0 }}>
            <XAxis
              dataKey="start_time"
              tick={{ fontSize: 11, fill: '#94a3b8' }}
              tickLine={false}
              axisLine={{ stroke: '#e2e8f0' }}
            />
            <YAxis
              domain={[0, 1]}
              tick={{ fontSize: 11, fill: '#94a3b8' }}
              tickLine={false}
              axisLine={false}
              tickFormatter={v => `${(v * 100).toFixed(0)}%`}
            />
            <Tooltip content={<CustomTooltip />} />
            <ReferenceLine
              y={0.8}
              stroke="#dc2626"
              strokeDasharray="4 2"
              label={{ value: 'Distress threshold', position: 'insideTopRight', fontSize: 10, fill: '#dc2626' }}
            />
            <Line
              type="monotone"
              dataKey="intensity"
              stroke="#94a3b8"
              strokeWidth={1.5}
              dot={<CustomDot />}
              activeDot={false}
            />
          </LineChart>
        </ResponsiveContainer>

        <div className="flex flex-wrap gap-3 mt-3 pt-3 border-t border-slate-100">
          {Object.entries(EMOTION_HEX).map(([emotion, colour]) => (
            <div key={emotion} className="flex items-center gap-1.5 text-xs text-slate-500">
              <span className="w-2 h-2 rounded-full inline-block" style={{ background: colour }} />
              {emotion}
            </div>
          ))}
        </div>
      </div>

      {trajectory.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-4">
            Demographic Confidence Trajectory
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-slate-400 border-b border-slate-100">
                  <th className="text-left pb-2 pr-4 font-medium">Turn</th>
                  <th className="text-left pb-2 pr-3 font-medium">Age</th>
                  <th className="text-left pb-2 pr-3 font-medium">Gender</th>
                  <th className="text-left pb-2 pr-3 font-medium">Education</th>
                  <th className="text-left pb-2 pr-3 font-medium">Urban/Rural</th>
                  <th className="text-left pb-2 pr-3 font-medium">Region</th>
                  <th className="text-left pb-2 font-medium">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {trajectory.map(point => {
                  const dims = ['age_bracket', 'gender', 'education', 'urban_rural', 'region'] as const
                  return (
                    <tr key={point.at_turn_index} className="border-b border-slate-50">
                      <td className="py-2 pr-4 font-mono text-slate-500">{point.timestamp}</td>
                      {dims.map(dim => {
                        const conf = point[dim]
                        const colour = conf === 'high'
                          ? 'text-green-600 bg-green-50'
                          : conf === 'medium'
                            ? 'text-amber-600 bg-amber-50'
                            : 'text-gray-500 bg-gray-50'
                        return (
                          <td key={dim} className="py-2 pr-3">
                            <span className={`px-1.5 py-0.5 rounded font-medium ${colour}`}>{conf}</span>
                          </td>
                        )
                      })}
                      <td className="py-2 text-slate-400 max-w-xs">{point.note}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
