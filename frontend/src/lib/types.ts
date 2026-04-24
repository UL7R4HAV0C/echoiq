export interface LanguageDetected {
  primary_language: string
  languages_detected: string[]
  agent_language: string
  customer_language: string
  code_switching: boolean
}

export interface CommunicationQuality {
  callClarity: 'Clear' | 'Moderate' | 'Poor'
  agentInterruptions: number
  customerInterruptions: number
  backgroundVoices: boolean
  customerStress: 'calm' | 'mild' | 'high'
  responseLatencyRisk: 'none' | 'low' | 'high'
  emotionalAudioCues: string | null
  toneShifts: string | null
  language_detected: LanguageDetected
}

export interface Segment {
  speaker: string
  text: string
  start_time: string
  end_time: string
  audio_flag?: string
}

export interface VoiceFeature {
  turn_index: number
  pitch_variance: number
  speech_rate: number
  pause_frequency: number
  voice_tremor: number
  volume_shift: number
  silence_fraction: number
}

export interface DemoDimension {
  value: string
  confidence: 'low' | 'medium' | 'high'
  confidence_note: string
}

export interface Demographics {
  age_bracket: DemoDimension
  gender: DemoDimension
  education: DemoDimension
  urban_rural: DemoDimension
  region: DemoDimension
}

export interface Dialect {
  dialect_group: string
  confidence: 'low' | 'medium' | 'high'
  dialect_markers: string[]
  notes: string
}

export interface EmotionProbabilities {
  Frustration: number
  Distress: number
  Hostility: number
  Avoidance: number
  Shame: number
  Cooperation: number
  Confusion: number
  Relief: number
  Resignation: number
  Deception: number
}

export interface AnalysisTurn {
  turn_index: number
  start_time: string
  end_time: string
  probabilities: EmotionProbabilities
  emotion: string
  intensity: number
  distress_intensity?: number
  rationale: string
  agent_guidance: string
  distress_flag?: boolean
}

export interface DemoTrajectoryPoint {
  at_turn_index: number
  timestamp: string
  age_bracket: 'low' | 'medium' | 'high'
  gender: 'low' | 'medium' | 'high'
  education: 'low' | 'medium' | 'high'
  urban_rural: 'low' | 'medium' | 'high'
  region: 'low' | 'medium' | 'high'
  note: string
}

export interface SupervisorAlert {
  turn_index: number
  timestamp: string
  distress_score: number
  reason: string
}

export interface CallSummary {
  narrative: string
  coaching_flags: string[]
  overall_sentiment: 'Positive' | 'Negative' | 'Neutral' | 'Mixed'
  demographic_confidence_trajectory: DemoTrajectoryPoint[]
  distress_escalation: boolean
  supervisor_alert?: SupervisorAlert
}

export interface AnalysisOutput {
  turns: AnalysisTurn[]
  summary: CallSummary
}

export interface FullResponse {
  alert_id: string
  file_name: string
  total_duration: string
  audio_url?: string
  cleaned_audio_url?: string | null
  call_type?: string
  call_time?: string
  call_id?: string
  customer_id?: string
  account_number?: string
  account_holder_name?: string
  speaker_count?: number
  segment_count?: number
  communication_quality?: CommunicationQuality | null
  transcription?: { segments: Segment[] }
  analysis?: AnalysisOutput | null
  dialect?: Dialect | null
  demographics?: Demographics | null
  voice_features?: VoiceFeature[] | null
}

export interface CallListItem {
  alert_id: string
  call_type: string
  call_time: string
  account_holder_name: string
  total_duration: string
  language_code: string
  dominant_emotion: string
  overall_sentiment: string
  distress_escalation: boolean
  coaching_flags_count: number
  dialect_group: string
  customer_stress: string
  background_voices: boolean
}

export interface ListResponse {
  total: number
  page: number
  page_size: number
  items: CallListItem[]
}

export interface SummaryResponse {
  total_cases: number
  by_emotion: Record<string, number>
  by_sentiment: Record<string, number>
  by_call_type: Record<string, number>
  distress_escalation_count: number
}

export interface UploadResponse {
  success: boolean
  alert_id: string
  s3_key: string
  message: string
  error_code?: string
  error_message?: string
}

export interface PresignedUrlResponse {
  success: boolean
  presigned_url: string
  s3_key: string
  content_type: string
  expires_in: number
  alert_id: string
}
