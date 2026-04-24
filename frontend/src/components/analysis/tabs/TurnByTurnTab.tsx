import type { FullResponse } from '@/lib/types'
import { AgentTurnRow } from '../turn/AgentTurnRow'
import { BorrowerTurnCard } from '../turn/BorrowerTurnCard'

export function TurnByTurnTab({ data }: { data: FullResponse }) {
  const segments = data.transcription?.segments ?? []
  const turns = data.analysis!.turns
  const voiceFeatures = data.voice_features ?? []

  const borrowerTurnMap = new Map(
    turns.map((turn, i) => [turn.start_time, {
      turn,
      voiceFeature: voiceFeatures[i] ?? null,
    }])
  )

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3 px-1 pb-1 text-xs text-slate-400">
        {data.speaker_count != null && (
          <span className="bg-slate-100 text-slate-500 px-2 py-0.5 rounded font-medium">
            {data.speaker_count} speaker{data.speaker_count !== 1 ? 's' : ''}
          </span>
        )}
        <span>{segments.length} segments</span>
        <span>·</span>
        <span>{turns.length} borrower turns analysed</span>
      </div>
      {segments.map((segment, idx) => {
        if (segment.speaker !== 'Borrower') {
          return <AgentTurnRow key={idx} segment={segment} />
        }
        const match = borrowerTurnMap.get(segment.start_time)
        if (!match) return <AgentTurnRow key={idx} segment={segment} />
        return (
          <BorrowerTurnCard
            key={idx}
            turn={match.turn}
            segment={segment}
            voiceFeature={match.voiceFeature}
            normalisedFeature={null}
          />
        )
      })}
    </div>
  )
}
