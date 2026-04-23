'use client'
import type { FullResponse } from '@/lib/types'
import { normaliseFeatures } from '@/lib/utils'
import { AgentTurnRow } from '../turn/AgentTurnRow'
import { BorrowerTurnCard } from '../turn/BorrowerTurnCard'

export function TurnByTurnTab({ data }: { data: FullResponse }) {
  const segments = data.transcription?.segments ?? []
  const turns = data.analysis!.turns
  const voiceFeatures = data.voice_features ?? []

  const normalisedAll = voiceFeatures.length > 0 ? normaliseFeatures(voiceFeatures) : []

  // Both turns[] and voiceFeatures[] are positionally aligned — one entry per borrower turn in time order.
  // Map start_time → { turn, voiceFeature, normalised } for O(1) segment lookup.
  const borrowerTurnMap = new Map(
    turns.map((turn, i) => [turn.start_time, {
      turn,
      voiceFeature: voiceFeatures[i] ?? null,
      normalised: normalisedAll[i] ?? null,
    }])
  )

  return (
    <div className="flex flex-col gap-2">
      {segments.map((segment, idx) => {
        if (segment.speaker !== 'Borrower') {
          return <AgentTurnRow key={idx} segment={segment} />
        }
        const match = borrowerTurnMap.get(segment.start_time)
        if (!match) {
          return <AgentTurnRow key={idx} segment={segment} />
        }
        return (
          <BorrowerTurnCard
            key={idx}
            turn={match.turn}
            segment={segment}
            voiceFeature={match.voiceFeature}
            normalisedFeature={match.normalised}
          />
        )
      })}
    </div>
  )
}
