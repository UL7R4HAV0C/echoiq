# EchoIQ — Prompts & API Reference

Single source of truth for every prompt the pipeline sends to Gemini / Claude, and every HTTP endpoint the frontend can call. Text here is **verbatim** from the live Lambda code in `backend/lambdas/lambdas/*` — if this doc and the code disagree, the code wins.

Region: `ap-south-1` · S3 bucket: `echoiq-demo-bucket` · Account: `123456789012`

---

## Pipeline at a glance

```
audio/ ──► EchoIQ_gemini_transcription (Flash ×2, Flash-Lite ×1)
               │
               ▼  writes transcriptions/<base>.json
   ┌────────────┴────────────┐
   ▼                         ▼
EchoIQ_voice_features     EchoIQ_dialect_demographics
(librosa, container)       (Gemini Pro + Flash consensus)
   │                          │
   ▼ writes voice_features/   ▼ writes dialect_demographics/
               │
               ▼
EchoIQ_call_analysis (Claude Opus 4.7 via Bedrock)
               │
               ▼ writes call_analysis/<base>.json
```

All stage outputs are JSON in S3, keyed by `<alert_id>__<filename-stem>`.

---

# Part 1 — Prompts

5 prompts total: 3 hardcoded Gemini prompts inside `gemini_transcription`, 1 hardcoded Gemini prompt inside `dialect_demographics`, and 1 Bedrock-managed Claude prompt.

Every prompt requests raw JSON output with no markdown fences. Parsers in all Lambdas fall back to substring-matching `{ … }` if fences leak through.

---

## 1.1 Gemini — Call 1: Audio Signals

| Field | Value |
|---|---|
| Lambda | `EchoIQ_gemini_transcription` |
| Model env var | `GEMINI_MODEL_FLASH` |
| Source function | `get_communication_quality()` in `backend/lambdas/lambdas/gemini-transcription-fraud-analysis/lambda_function.py` |
| Audio input | Gemini File API URI (audio uploaded once per call, reused across Calls 1–2) |
| `generationConfig` | `{"temperature": 0}` |

### Prompt (verbatim)

```
You are analysing a recorded Indian debt-collections call between a collections agent and a borrower.

## Context
The agent is asking the borrower about overdue payment on a loan or credit-card account. Emotional tone matters: the borrower may be distressed, evasive, hostile, cooperative, ashamed, confused, or resigned.

## Your role
Report ONLY audio signals that cannot be derived from the transcript text. Do not make emotion judgements — downstream models do that. You flag paralinguistic cues with timestamps.

## Signal categories — evaluate ONLY these seven:

CALL CLARITY: Overall audio quality.

AGENT INTERRUPTIONS: Integer count — agent cuts off borrower mid-sentence.

CUSTOMER INTERRUPTIONS: Integer count — borrower cuts off agent mid-sentence.

BACKGROUND VOICES: true only if a third-party voice is clearly audible in the background, especially when timed to coach the borrower's answers. Do NOT flag ambient TV/radio or an acknowledged family helper.

CUSTOMER STRESS: Overall borrower voice stress level. Distress is common on collections calls — calm is normal; mild is expected; high is a noteworthy signal.

RESPONSE LATENCY: A 3+ second pause before the borrower answers a direct question. Skip pauses where the borrower said they were checking a document.

EMOTIONAL AUDIO CUES: crying, sighing, nervous laughter, loud exhalations — include timestamp range and exact audible words if any.

TONE SHIFTS: major emotional transitions in the borrower (calm→agitated, cooperative→resigned). Include timestamp range and a 1-sentence description.

## Output
Return ONLY a raw JSON object — no markdown, no extra text.
{
  "callClarity": "Clear | Moderate | Poor",
  "agentInterruptions": <integer>,
  "customerInterruptions": <integer>,
  "backgroundVoices": <true | false>,
  "customerStress": "calm | mild | high",
  "responseLatencyRisk": "none | low | high",
  "emotionalAudioCues": "null, or short string with timestamp+cue (e.g. 'crying at 01:45')",
  "toneShifts": "null, or short string describing transition with timestamp",
  "language_detected": {
    "primary_language": "dominant language",
    "languages_detected": ["list"],
    "agent_language": "string",
    "customer_language": "string",
    "code_switching": <true | false>
  }
}
```

### Output JSON schema

| Key | Type | Values / meaning |
|---|---|---|
| `callClarity` | string | `"Clear"` \| `"Moderate"` \| `"Poor"` |
| `agentInterruptions` | integer | ≥ 0 — count of agent cut-ins mid-borrower-turn |
| `customerInterruptions` | integer | ≥ 0 — count of borrower cut-ins mid-agent-turn |
| `backgroundVoices` | boolean | `true` only for unacknowledged third-party voices |
| `customerStress` | string | `"calm"` \| `"mild"` \| `"high"` |
| `responseLatencyRisk` | string | `"none"` \| `"low"` \| `"high"` |
| `emotionalAudioCues` | string \| `null` | Free-text cue with timestamp (e.g. `"crying at 01:45"`) or `null` |
| `toneShifts` | string \| `null` | Free-text transition description with timestamp, or `null` |
| `language_detected` | object | Sub-schema below |
| `language_detected.primary_language` | string | Dominant language name (e.g. `"Hindi"`, `"English"`) |
| `language_detected.languages_detected` | string[] | All languages heard (ordered by prominence) |
| `language_detected.agent_language` | string | Dominant language the agent used |
| `language_detected.customer_language` | string | Dominant language the borrower used |
| `language_detected.code_switching` | boolean | `true` if either speaker meaningfully switched languages mid-conversation (loanwords like `UPI` don't count) |

This object is stored as `transcriptions/<base>.json → communication_quality`. It may be `null` if the Gemini call failed — downstream Lambdas treat that as a soft signal absence.

---

## 1.2 Gemini — Call 2: Transcription + Diarization + PII Masking

| Field | Value |
|---|---|
| Lambda | `EchoIQ_gemini_transcription` |
| Model env var | `GEMINI_MODEL_FLASH` |
| Source function | `build_transcription_prompt()` / `get_transcription()` |
| Audio input | Same Gemini File API URI from Call 1 |
| `generationConfig` | `{"temperature": 0}` |

The prompt is **dynamically composed** — optional `## Task 4` and `## Task 5` blocks only appear when relevant.

### Prompt (verbatim, with dynamic blocks marked)

```
You are transcribing a recorded Indian debt-collections call.

## Task 1: Transcription
- Each continuous speaker turn = one segment.
- Timestamps in MM:SS format.
- Inaudible → [inaudible]. Partial audible → quote what you can hear, replace rest with [inaudible].
- Preserve original script — Devanagari for Hindi/Marathi, Tamil script for Tamil, etc. Do NOT transliterate. Natural Hinglish code-switching is preserved.
- Banking/loan terms stay as-is: EMI, UPI, NEFT, RTGS, OTP, KYC, cheque, khata, passbook.
- Ambiguous monetary amounts (hajar vs lakh) → [amount unclear].

## Task 2: Speaker labels
- 'Agent' — the collections agent (introduces themselves with the lender/collections team name).
- 'Borrower' — the account holder whose payment is overdue.
- 'grandson' / 'granddaughter' / 'son' / 'daughter' / 'wife' / 'husband' / 'father' / 'mother' — family members.
- 'ivr' — automated system at call start/end.
- 'third_party' — anyone else on the line not identifiable as above.
- 'unknown' — role cannot be determined.
- Use the SAME label for a speaker across the whole call.

## Task 3: PII masking
- Account/khata number (10-12 digits in context) → XXXX + last 4 digits (e.g. XXXX4321)
- Mobile/phone number (10-digit or +91) → XXXXXX + last 4 digits
- CIF/Customer ID → CIF****
- Do NOT mask: amounts, dates, reference numbers, OTPs.

## Task 4: Audio flag annotation                 ← only appended when communication_quality (Call 1) is non-null
Using the audio signals below, add `audio_flag` to specific segments where relevant:
- If `responseLatencyRisk` is 'high': flag the segment where the borrower paused before answering.
- If `emotionalAudioCues` or `toneShifts` name a timestamp: flag the nearest segment.
- If `backgroundVoices` is true: flag the segment where the background voice is audible.
- Keep flags short and factual. Most segments will NOT have a flag.

Audio signals:
<JSON dump of communication_quality from Call 1>

## Task 5: Language detection                    ← only appended when Call 1 did not return language_detected
Identify the primary language. Include `language_code` in the response as BCP-47 (en-IN, hi-IN, ta-IN, mr-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN).

## Output
Return ONLY a raw JSON object. No markdown.
{
  "language_code": "en-IN",                      ← only present when Task 5 block was appended
  "transcription": {
    "segments": [
      {"speaker": "Agent", "text": "...", "start_time": "00:00", "end_time": "00:05"}
    ]
  }
}

Return ONLY the raw JSON object.
```

### Output JSON schema

| Key | Type | Notes |
|---|---|---|
| `language_code` | string | Present only if the prompt included Task 5. BCP-47 code (one of: `en-IN`, `hi-IN`, `mr-IN`, `ta-IN`, `te-IN`, `bn-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `or-IN`, `pa-IN`). Popped out of the result and stored separately by the Lambda. |
| `transcription.segments` | object[] | Ordered list of speaker turns. Empty list allowed (blank audio). |
| `transcription.segments[].speaker` | string | One of: `Agent`, `Borrower`, `grandson`, `granddaughter`, `son`, `daughter`, `wife`, `husband`, `father`, `mother`, `ivr`, `third_party`, `unknown` |
| `transcription.segments[].text` | string | Original script (no transliteration). PII masked per Task 3. Inaudible spans → `[inaudible]`. Ambiguous amounts → `[amount unclear]`. |
| `transcription.segments[].start_time` | string | `MM:SS` |
| `transcription.segments[].end_time` | string | `MM:SS` |
| `transcription.segments[].audio_flag` | string (optional) | Short factual flag from Task 4. Most segments omit this key. |

The Lambda strips `language_code` out and writes the rest as `transcription` inside the final `transcriptions/<base>.json` (see §3.1).

---

## 1.3 Gemini — Call 3: Translation to English (regional calls only)

| Field | Value |
|---|---|
| Lambda | `EchoIQ_gemini_transcription` |
| Model env var | `GEMINI_MODEL_FLASH_LITE` (cheapest — text-only) |
| Source function | `get_translation()` |
| Input | JSON dump of the segment list from Call 2 + the `language_code` |
| `generationConfig` | `{"temperature": 0}` |
| Skipped when | `language_code` ∉ `REGIONAL_LANGUAGE_CODES` (i.e. English-only calls) |

### Prompt (verbatim, with `{language_code}` + `{segments_json}` interpolated)

```
You are translating a debt-collections call transcript from {language_code} to English.

Translate each segment to accurate, literal English that preserves the exact meaning.
Prioritise accuracy over fluency.

Rules:
- Return the SAME number of segments as the input, in the same order.
- Each output segment must have the same speaker, start_time, end_time as the input.
- Copy `audio_flag` from input segment to output segment if present.
- Preserve PII masking as-is: XXXX4321 stays XXXX4321, XXXXXX5678 stays XXXXXX5678.
- Preserve banking terms as-is: EMI, UPI, NEFT, RTGS, OTP, KYC, khata, passbook, cheque.
- Return ONLY a raw JSON object. No markdown.

Input segments:
{segments_json}

Output format: {"segments": [{"speaker": "Agent", "text": "English translation", "start_time": "00:00", "end_time": "00:05"}]}

Return ONLY the raw JSON object.
```

### Output JSON schema

| Key | Type | Notes |
|---|---|---|
| `segments` | object[] | MUST be the same length as the input. Order preserved. |
| `segments[].speaker` | string | Copied verbatim from input |
| `segments[].text` | string | Literal English translation; PII and banking terms preserved |
| `segments[].start_time` | string | `MM:SS`, copied from input |
| `segments[].end_time` | string | `MM:SS`, copied from input |
| `segments[].audio_flag` | string (optional) | Copied from input if present |

The Lambda logs `ERROR:SEGMENT_MISMATCH` if the count differs but does not retry. Stored under `translation_en` in the final JSON.

---

## 1.4 Gemini — Dialect + Demographics (Pro + Flash consensus)

| Field | Value |
|---|---|
| Lambda | `EchoIQ_dialect_demographics` |
| Models | Both `GEMINI_MODEL_FLASH` **and** `GEMINI_MODEL_PRO` — called sequentially with identical inputs, then consensus'd |
| Source function | `build_prompt()` / `_consensus()` |
| Audio input | Own Gemini File API upload (independent of the `gemini_transcription` upload) |
| `generationConfig` | `types.GenerateContentConfig(temperature=0)` (google-genai SDK) |

### Disclaimer string (literal, injected into the prompt)

```
Probabilistic agent guidance only — not a factual determination, never a basis for differential borrower treatment.
```

### Prompt (verbatim — built via `build_prompt()`)

```
You are analysing an Indian debt-collections call recording.

Return TWO things about the BORROWER (not the agent):

## Dialect classification
Pick one of: Hindi_UP_Bihar | Hindi_Rajasthan_MP | Hindi_Delhi_NCR | Tamil_influenced | Telugu_influenced | Bengali_influenced | Marathi_influenced | Gujarati_influenced | Kannada_influenced | unknown

Markers reference:
- Hindi_UP_Bihar: Bhojpuri influence, verb-final structure, retroflex consonants
- Hindi_Rajasthan_MP: Marwari/Malwi influence, distinct vowel patterns
- Hindi_Delhi_NCR: urban code-switching, English-heavy Hinglish, fast pace
- Tamil_influenced: SOV in English, retroflex consonants, distinctive rhythm
- Telugu_influenced: formal register, vowel elongation, deliberate pacing
- Bengali_influenced: soft consonants, rising intonation
- Marathi_influenced: Mumbai Hindi particles, nasal vowels, fast cadence
- Gujarati_influenced: specific politeness markers, soft consonants
- Kannada_influenced: distinct stress pattern, formal honorifics

## Demographic inference — all 5 dims, each with confidence + disclaimer
Every dimension MUST include `value`, `confidence` (low | medium | high), and `confidence_note`.
The confidence_note MUST be exactly:
"Probabilistic agent guidance only — not a factual determination, never a basis for differential borrower treatment."

Dimensions:
- age_bracket:    18-25 | 26-35 | 36-50 | 50+
- gender:         Male | Female | Uncertain
- education:      Primary | Secondary | Graduate | Post-graduate
- urban_rural:    Urban | Semi-urban | Rural
- region:         State-level inference (e.g. Maharashtra, Tamil Nadu, Delhi)

## Output — raw JSON only, no markdown

{
  "dialect": {
    "dialect_group": "Hindi_UP_Bihar",
    "confidence": "medium",
    "dialect_markers": ["list of observed markers"],
    "notes": "brief free-text notes"
  },
  "demographics": {
    "age_bracket":  {"value": "36-50",     "confidence": "medium", "confidence_note": "<disclaimer>"},
    "gender":       {"value": "Male",      "confidence": "high",   "confidence_note": "<disclaimer>"},
    "education":    {"value": "Secondary", "confidence": "low",    "confidence_note": "<disclaimer>"},
    "urban_rural":  {"value": "Semi-urban","confidence": "medium", "confidence_note": "<disclaimer>"},
    "region":       {"value": "Bihar",     "confidence": "medium", "confidence_note": "<disclaimer>"}
  }
}
```

### Per-model output JSON schema (shape returned by EACH of Flash / Pro)

| Key | Type | Values |
|---|---|---|
| `dialect.dialect_group` | string | One of the 9 listed groups, or `"unknown"` |
| `dialect.confidence` | string | `"low"` \| `"medium"` \| `"high"` |
| `dialect.dialect_markers` | string[] | List of observed phonetic / grammatical markers |
| `dialect.notes` | string | Free-text, ≤ 1 short paragraph |
| `demographics.<dim>.value` | string | Dimension-specific enum (see prompt) |
| `demographics.<dim>.confidence` | string | `"low"` \| `"medium"` \| `"high"` |
| `demographics.<dim>.confidence_note` | string | Disclaimer (verbatim) |

Dimensions `<dim>` are: `age_bracket`, `gender`, `education`, `urban_rural`, `region`.

### Consensus rule (in `_consensus(flash_out, pro_out)`)

- **`dialect.dialect_group`** — majority vote using `Counter.most_common(1)`. Ties → Flash's pick (Flash is the first element in the counter input).
- **`dialect.confidence`** — median of the two confidence values using rank `{low:0, medium:1, high:2}`. With 2 values, median = element at index `len/2` = 1 → always the higher of the two.
- **`dialect.dialect_markers`** — `sorted({flash_markers ∪ pro_markers})` (union, deduplicated, sorted).
- **`dialect.notes`** — `" / ".join(x for x in [flash_notes, pro_notes] if x)`.
- **`demographics[dim]`** — Pro's dimension takes precedence; fall back to Flash if Pro omits that dimension; fall back to a hardcoded `{"value": "unknown", "confidence": "low", "confidence_note": <disclaimer>}` if both omit it.

### Consensus output schema (written to `dialect_demographics/<base>.json`)

Same shape as the per-model schema above, with consensus values applied.

---

## 1.5 Claude — EchoIQ Emotion Analysis (Bedrock)

| Field | Value |
|---|---|
| Lambda | `EchoIQ_call_analysis` |
| Model | `global.anthropic.claude-opus-4-7` |
| Prompt resource name | `EchoIQ_echoiq_emotion_analysis` |
| Prompt ID | `PROMPTID01` |
| Prompt ARN | `arn:aws:bedrock:ap-south-1:123456789012:prompt/PROMPTID01` |
| Version | `DRAFT` — mutable; Lambdas always fetch the latest edit without redeploy |
| Source-of-truth JSON | `backend/lambdas/config/prompts/fraud-analysis-prompt.json` |
| Inference config | Lambda sends `{"maxTokens": 16384}` via Converse. `temperature` is **not** supported by Claude Opus 4.7 — the model rejects the field with `ValidationException: 'temperature' is deprecated for this model`. The prompt resource may still define `temperature` for older models, but the Lambda must not send it for Opus 4.7. |
| API used | `bedrock-agent:GetPrompt` to fetch template + `bedrock-runtime:Converse` to invoke |

### Template variables (all 8 required, interpolated by the Lambda before sending)

| Variable | Source (read from S3) | Type when filled |
|---|---|---|
| `transcription` | `transcriptions/<base>.json → translation_en` (if regional) else `→ transcription` | JSON-stringified object (segments list) |
| `total_duration` | `transcriptions/<base>.json → total_duration` | string `MM:SS` |
| `communication_quality` | `transcriptions/<base>.json → communication_quality` | JSON-stringified object or `null` |
| `translation_en` | `transcriptions/<base>.json → translation_en` | JSON-stringified object or `null` |
| `language_code` | `transcriptions/<base>.json → language_code` | string or `null` |
| `voice_features` | `voice_features/<base>.json → per_turn_features` | JSON-stringified list of per-turn feature dicts |
| `dialect_group` | `dialect_demographics/<base>.json → dialect.dialect_group` | string |
| `demographics` | `dialect_demographics/<base>.json → demographics` | JSON-stringified object |

### Prompt (verbatim, with `{{…}}` placeholders filled by the Lambda)

```
You are analysing a debt-collections call between a collections agent and a borrower.

Your job:
- For each borrower turn, assess the emotional state using both what was said and how it was said.
- Produce a post-call behavioural summary.
- Produce a demographic-confidence trajectory with exactly 5 checkpoints.

---

## Emotion taxonomy

Use exactly these 10 labels. Every borrower turn must have a probability distribution across all 10.

| Emotion | What it looks like in text | What it sounds like in voice |
|---|---|---|
| Frustration | Dismissive, short, clipped responses | Rising pitch, fast rate |
| Distress | Pleading, hardship mentions, desperation | Tremor, slow rate, dropping volume |
| Hostility | Aggressive language, threats, accusations | High volume, very fast rate |
| Avoidance | Deflecting, topic changes, redirecting | Short turns, frequent pauses |
| Shame | Apologetic, minimising, self-blame | Low volume, long pauses |
| Cooperation | Agreement, offering payment, constructive | Steady pace, engaged tone |
| Confusion | Clarification requests, uncertainty | Slow rate, rising pitch at turn end |
| Relief | Positive acknowledgement, gratitude | Softer tone, slower rate |
| Resignation | Defeated, passive acceptance | Flat tone, low energy |
| Deception | Inconsistent claims, evasive phrasing | Long pauses, uneven speech rate |

---

## What you receive per turn

- **Transcript text** — what the borrower said (in English if `translation_en` is provided, else original)
- **Voice features** — 6 librosa measurements for that turn: `pitch_variance`, `speech_rate`, `pause_frequency`, `voice_tremor`, `volume_shift`, `silence_fraction`
- **audio_flag** — optional qualitative signal (e.g. "crying", "shouting", "long_silence") detected by Gemini

---

## How to assess each turn

Weight text and voice together — neither dominates by default. Use your judgement:

- A borrower saying "I'll pay" in a trembling voice is not purely Cooperation — the voice signal matters.
- A borrower with high pitch variance saying "fine, whatever" is not Resignation — the dismissiveness matters.
- When text and voice agree, confidence in that emotion should be higher (tighter distribution).
- When they conflict, spread the probability — reflect the ambiguity in the distribution rather than picking one.
- `audio_flag` is a strong qualitative signal — weight it heavily when present.
- Short or single-word turns (e.g. "yes", "okay") carry less text signal — lean more on voice features.

`intensity` reflects how strongly the dominant emotion comes through overall.

`distress_intensity` is always required on every turn — it measures how strongly the borrower is showing distress signals (hardship language, voice tremor, dropping volume) regardless of what the dominant emotion label is. A Resignation turn can still have high `distress_intensity` if the borrower sounds genuinely overwhelmed. A Cooperation turn where the borrower mentions losing their job should also carry elevated `distress_intensity`.

Ground every rationale in something specific — a word, phrase, or voice feature value.

---

## Hard rules

- Analyse English text when `translation_en` is provided; native-script is for audit only.
- Do NOT use demographics as a basis for emotion labels. Demographics is context for tone, not input to classification.
- Do NOT compute or set `distress_escalation` — the Lambda handles this deterministically after you return.
- Output raw JSON only. No markdown, no commentary.

---

## Output schema

{
  "turns": [
    {
      "turn_index": <integer, 0-based within borrower turns only>,
      "start_time": "MM:SS",
      "end_time": "MM:SS",
      "probabilities": {
        "Frustration": 0.0, "Distress": 0.0, "Hostility": 0.0, "Avoidance": 0.0, "Shame": 0.0,
        "Cooperation": 0.0, "Confusion": 0.0, "Relief": 0.0, "Resignation": 0.0, "Deception": 0.0
      },
      "emotion": "<dominant label>",
      "intensity": <float 0..1>,
      "distress_intensity": <float 0..1>,
      "rationale": "<one sentence grounded in transcript and/or voice signals>"
    }
  ],
  "summary": {
    "narrative": "<2–4 sentence post-call behavioural summary>",
    "coaching_flags": ["<short actionable flag>"],
    "overall_sentiment": "Positive | Negative | Neutral | Mixed",
    "demographic_confidence_trajectory": [
      {
        "at_turn_index": <integer>,
        "timestamp": "MM:SS",
        "age_bracket": "low | medium | high",
        "gender":      "low | medium | high",
        "education":   "low | medium | high",
        "urban_rural": "low | medium | high",
        "region":      "low | medium | high",
        "note": "<what evidence moved confidence at this checkpoint>"
      }
    ]
  }
}

The `probabilities` dict must sum to 1.0. Apply a floor so no emotion is exactly 0.
The `demographic_confidence_trajectory` array must contain exactly 5 entries ordered by `at_turn_index` ascending — at turns 0, ~25%, ~50%, ~75%, and final.
Monotonicity is not required — confidence can drop if a turn contradicts earlier evidence.
The final checkpoint's confidences must match the `demographics` input values.

---

## Inputs

Transcription:
{{transcription}}

Call duration:
{{total_duration}}

Communication quality:
{{communication_quality}}

Translation to English:
{{translation_en}}

Language code:
{{language_code}}

Voice features (per borrower turn):
{{voice_features}}

Dialect group:
{{dialect_group}}

Demographics:
{{demographics}}
```

### Output JSON schema (Claude's raw response)

| Key | Type | Constraints |
|---|---|---|
| `turns` | object[] | One entry per borrower turn in the transcript (speaker == `"Borrower"`) |
| `turns[].turn_index` | integer | Zero-based index within the borrower-only turns list (used by `call_analysis` to match against `voice_features`) |
| `turns[].start_time` | string | `MM:SS`, copied from the source transcript turn |
| `turns[].end_time` | string | `MM:SS` |
| `turns[].probabilities` | object | 10 keys (exactly: `Frustration`, `Distress`, `Hostility`, `Avoidance`, `Shame`, `Cooperation`, `Confusion`, `Relief`, `Resignation`, `Deception`), each a float in `[0, 1]`; values sum to `1.0` ± ε |
| `turns[].emotion` | string | Dominant label — one of the 10 emotions |
| `turns[].intensity` | number | float in `[0, 1]` — how strongly the dominant emotion is expressed |
| `turns[].distress_intensity` | number | float in `[0, 1]` — how strongly distress signals are present on this turn, regardless of dominant emotion label. High even on Resignation/Cooperation turns if hardship language or tremor is present. Used by Lambda for the PS bonus-challenge distress escalation check. |
| `turns[].rationale` | string | One sentence grounded in transcript and/or voice signals |
| `summary.narrative` | string | 2–4 sentences |
| `summary.coaching_flags` | string[] | Short actionable flag strings; empty list allowed |
| `summary.overall_sentiment` | string | Exactly one of: `Positive`, `Negative`, `Neutral`, `Mixed` |
| `summary.demographic_confidence_trajectory` | object[] | Exactly 5 entries, ordered by `at_turn_index` ascending. Each entry has `at_turn_index`, `timestamp`, 5 dim-level confidence fields (`age_bracket`, `gender`, `education`, `urban_rural`, `region` — each `low`/`medium`/`high`), and a short `note`. |
| `summary.distress_escalation` | boolean | **Not emitted by Claude.** Set by the Lambda after Claude returns — see "Post-Claude augmentation" below. |
| `summary.supervisor_alert` | object? | **Lambda-added.** Present only when escalation triggered. Shape: `{ turn_index, timestamp, distress_score, reason }`. |
| `turns[].distress_flag` | boolean? | **Lambda-added.** `true` only on turns where `probabilities.Distress >= 0.50` AND `distress_intensity >= DISTRESS_THRESHOLD` (default 0.80). |

### Post-Claude augmentation (`call_analysis` Lambda)

After Claude responds, the Lambda walks `turns[]` and appends a rule-based `agent_guidance` field on each turn (≤ 20 words, truncated via `" ".join(base_guidance.split()[:20])`). The mapping is a static dict keyed on `turn.emotion`:

| `emotion` | `agent_guidance` |
|---|---|
| `Distress` | Shift to empathy mode. Acknowledge hardship before any offer. |
| `Hostility` | Stay calm. If escalation continues, flag supervisor. |
| `Frustration` | Ease pressure. Offer a pause before next question. |
| `Avoidance` | Change approach — stop asking, start listening. |
| `Shame` | Reduce formality. Reassure this is manageable. |
| `Cooperation` | Push gently toward commitment. Close now. |
| `Confusion` | Simplify immediately. One question at a time. |
| `Relief` | Close now. Reconfirm the commitment and end warmly. |
| `Resignation` | Last-chance re-engagement. Offer a concrete path. |
| `Deception` | Flag for supervisor review. Do not confront directly. |
| (anything else) | Continue professionally. |

**Distress escalation (deterministic, Lambda-side).** After `agent_guidance` is appended, the Lambda evaluates each turn using two signals from Claude's output: `probabilities.Distress` (how likely Distress is the dominant emotion) and `distress_intensity` (how strongly distress signals are present, independent of dominant label). A turn triggers escalation when `probabilities.Distress >= 0.50` AND `distress_intensity >= DISTRESS_THRESHOLD` (env var, default `0.80`). This matches the PS bonus challenge wording ("distress intensity crosses 0.80") while requiring Distress to be at least the plurality emotion. For each triggering turn, `distress_flag: true` is written onto that turn. The first crossing populates `summary.supervisor_alert` with `{ turn_index, timestamp, distress_score, reason }` where `distress_score` is the `distress_intensity` value. `summary.distress_escalation` is `true` if any turn triggered, else `false`. Threshold is Lambda-tunable without a prompt redeploy.

Final per-turn shape in `call_analysis/<base>.json`:

```json
{
  "turn_index": 3,
  "start_time": "00:45",
  "end_time": "01:02",
  "probabilities": {
    "Frustration": 0.12, "Distress": 0.58, "Hostility": 0.04, "Avoidance": 0.03,
    "Shame": 0.08, "Cooperation": 0.06, "Confusion": 0.02, "Relief": 0.01,
    "Resignation": 0.05, "Deception": 0.01
  },
  "emotion": "Distress",
  "intensity": 0.72,
  "distress_intensity": 0.85,
  "rationale": "Borrower mentions medical hardship; voice tremor elevated in this turn.",
  "agent_guidance": "Shift to empathy mode. Acknowledge hardship before any offer."
}
```

---

# Part 2 — S3 stage artifacts

Every pipeline stage persists its output to S3 before the next stage is triggered. The frontend / API never talks to Gemini / Claude directly — it reads these files via the Results API (Part 3).

## 2.1 `audio/<alert_id>__<filename>.<ext>`

Raw audio upload. `ext` ∈ `{mp3, wav, mp4, m4a, flac}`. Content-type set on upload.

## 2.2 `metadata/<alert_id>__<filename-stem>.json`

Optional CRM metadata captured at upload time. Any subset of:

```json
{
  "call_type": "OUTBOUND",
  "call_time": "2026-03-15T10:02:00+05:30",
  "call_id": "…",
  "customer_id": "…",
  "account_number": "…",
  "customer_mobile": "…",
  "analyst_id": "…",
  "disposition_code": "…",
  "recording_file": "…",
  "account_holder_name": "Ramesh Kumar"
}
```

## 2.3 `transcriptions/<base>.json` (written by `EchoIQ_gemini_transcription`)

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "language_code": "hi-IN",
  "speaker_count": 2,
  "segment_count": 38,
  "communication_quality": { /* §1.1 schema, or null on Call-1 failure */ },
  "transcription": {
    "segments": [ /* §1.2 schema, original script */ ]
  },
  "translation_en": {                       // only present for regional language calls (§1.3)
    "segments": [ /* same shape, English text */ ]
  }
}
```

## 2.4 `voice_features/<base>.json` (written by `EchoIQ_voice_features`)

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "preprocessing_proof": {
    "pre_rms":  0.042,              // RMS of first 2s of raw audio (pre-denoise)
    "post_rms": 0.031,              // RMS of first 2s of cleaned audio (post-denoise)
    "sample_rate_raw": 8000,        // original file sample rate
    "sample_rate_clean": 16000      // TARGET_SR — what we resampled to
  },
  "per_turn_features": [            // one entry per speaker=="Borrower" segment, in order
    {
      "turn_index": 3,              // borrower-only 0..N-1 index — joins directly to call_analysis.analysis.turns[].turn_index
      "start_time": "00:45",        // MM:SS, copied from the source transcript segment
      "end_time":   "01:02",
      "pitch_variance":   18.42,    // Hz, std-dev of YIN f0 over the turn
      "speech_rate":       3.51,    // onsets per second
      "pause_frequency":   0.44,    // silent-run (≥300ms) count per second
      "voice_tremor":      0.0173,  // mean relative change in YIN periods
      "volume_shift":      0.0289,  // std-dev of per-frame RMS
      "silence_fraction":  0.18     // fraction of VAD-silent 20ms frames in the turn
    }
  ]
}
```

`turn_index` is **borrower-only** 0..N-1 — joins 1:1 by index to `call_analysis.analysis.turns[]`. Previously this was the raw transcription-segment index (0, 2, 4, 6, 8, 11, …); changed 2026-04-23 so voice_features and call_analysis agree. `start_time` / `end_time` are included for sanity-check joins.

For turns shorter than 0.25s, all six features are hardcoded to `0.0` except `silence_fraction = 1.0`.

## 2.5 `dialect_demographics/<base>.json` (written by `EchoIQ_dialect_demographics`)

See §1.4 consensus output. No additional fields wrap it.

## 2.6 `call_analysis/<base>.json` (written by `EchoIQ_call_analysis`)

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "language_code": "hi-IN",
  "communication_quality": { /* mirrored from transcriptions/ */ },
  "dialect": { /* mirrored from dialect_demographics/ → dialect */ },
  "demographics": { /* mirrored from dialect_demographics/ → demographics */ },
  "analysis": {
    "turns":   [ /* augmented Claude turns with agent_guidance (§1.5) */ ],
    "summary": { /* Claude summary (§1.5) */ }
  }
}
```

## 2.7 `fusion/evaluation.json` (offline, Phase 3)

Static artifact produced by the offline fusion training notebook. Exact shape defined in `docs/model-testing.md`. Read-only from the live pipeline — surfaced via `GET /fusion/evaluation`.

---

# Part 3 — HTTP APIs

Two HTTP API Gateways — **upload** (write path) and **results** (read path). Both public (no auth) for the hackathon demo.

| Name | Base URL |
|---|---|
| `EchoIQ_upload_api`  | `https://abcde12345.execute-api.ap-south-1.amazonaws.com` |
| `EchoIQ_results_api` | `https://abcde12345.execute-api.ap-south-1.amazonaws.com` |

CORS: `AllowOrigins: ["*"]`, `AllowMethods: ["*"]`, `AllowHeaders: ["*"]`. Every Lambda also sets `Access-Control-Allow-Origin: *` in its own response headers.

File-naming convention baked into the pipeline: **`<alert_id>__<filename>.<ext>`**. `alert_id` must match `^[a-zA-Z0-9_-]+$`. The `__` double-underscore is the split token — don't use it inside either half.

---

## 3.1 Upload API

### `POST /upload` → `EchoIQ_receive_and_upload`

Upload audio as either a remote URL to fetch or base64 in the body. For files > ~6 MB, use `GET /presigned-url` instead (API Gateway's request-body cap).

#### Request body (JSON)

| Field | Type | Required | Notes |
|---|---|---|---|
| `alert_id` | string | yes | `^[a-zA-Z0-9_-]+$` |
| `filename` | string | see below | Required when using `audio_data`. With `audio_url`, falls back to the URL's path basename. Must end with `.mp3`, `.wav`, `.mp4`, `.m4a`, or `.flac` once resolved. |
| `audio_url` | string | one-of | HTTPS URL to fetch. Must resolve to ≤ 500 MB. |
| `audio_data` | string | one-of | Base64-encoded audio bytes |
| `call_type` | string | no | Free-text, common: `OUTBOUND` / `INBOUND` |
| `call_time` | string | no | ISO-8601 recommended |
| `call_id` | string | no | |
| `customer_id` | string | no | |
| `account_number` | string | no | |
| `customer_mobile` | string | no | |
| `analyst_id` | string | no | |
| `disposition_code` | string | no | |
| `recording_file` | string | no | |
| `account_holder_name` | string | no | |

Exactly one of `audio_url` / `audio_data` must be present.

#### 200 Response

```json
{
  "success": true,
  "alert_id": "EFM-9978-17",
  "s3_key": "audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "message": "Upload complete — processing started."
}
```

#### Error responses (all follow this shape)

```json
{ "success": false, "error_code": "<CODE>", "error_message": "<human-readable>" }
```

| Status | `error_code` | Cause |
|---|---|---|
| 400 | `INVALID_REQUEST` | Body missing or not JSON |
| 400 | `MISSING_ALERT_ID` | `alert_id` absent |
| 400 | `INVALID_ALERT_ID` | Fails `[a-zA-Z0-9_-]+` regex |
| 400 | `MISSING_FILENAME` | `audio_data` path used without `filename` |
| 400 | `UNSUPPORTED_FORMAT` | Extension not in allowed set |
| 400 | `MISSING_AUDIO` | Neither `audio_url` nor `audio_data` supplied |
| 409 | `DUPLICATE_ALERT_ID` | A file already exists under `audio/<alert_id>__*` |
| 500 | `UPLOAD_FAILED` | S3 put failed |
| 500 | `DOWNLOAD_FAILED` | Remote `audio_url` fetch failed |

---

---

### `POST /upload-transcription` → `EchoIQ_receive_and_upload`

Transcript-only upload path — no audio required. Saves the transcript to `transcriptions/` and invokes `EchoIQ_text_analysis` async. Analysis is written to `call_analysis/` with `dialect: null`, `demographics: null`, `communication_quality: null`, and all voice features absent (`intensity: null`, `distress_intensity: null` per turn).

#### Request body (JSON)

| Field | Type | Required | Notes |
|---|---|---|---|
| `alert_id` | string | yes | `^[a-zA-Z0-9_-]+$`. Auto-generated as `DEMO-<ts>` by the frontend if omitted by the caller. |
| `transcription` | object | yes | Must contain `segments: [{speaker, text, start_time, end_time}]` |
| `language_code` | string | no | BCP-47 (e.g. `hi-IN`). Falls back to `en-IN`. |
| `account_holder_name` | string | no | Stored in the transcript JSON. |
| `call_time` | string | no | ISO-8601 recommended. |

#### 200 Response

```json
{ "success": true, "alert_id": "DEMO-XXXXX", "message": "Transcript received — analysis started." }
```

#### Error responses

Same shape as `POST /upload`. Key codes: `MISSING_ALERT_ID`, `INVALID_ALERT_ID`, `MISSING_TRANSCRIPTION`, `MISSING_SEGMENTS`.

---

### `GET /presigned-url` → `EchoIQ_presigned_url`

Client-side direct-upload path. Recommended for files > 6 MB or when avoiding double-hop through Lambda.

#### Query string

| Param | Required | Notes |
|---|---|---|
| `alert_id` | yes | `^[a-zA-Z0-9_-]+$` |
| `filename` | yes | Must end with one of `.mp3`, `.wav`, `.mp4`, `.m4a`, `.flac`. No path separators or `..`. Unsafe chars (`+`, `#`, `%`) are replaced with `-` at key-generation time. |

#### 200 Response

```json
{
  "success": true,
  "presigned_url": "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio/EFM-9978-17__OUT-2026-03-15-002.mp3?X-Amz-…",
  "s3_key": "audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "content_type": "audio/mpeg",
  "expires_in": 900,
  "alert_id": "EFM-9978-17"
}
```

`content_type` is derived from the extension (`mp3→audio/mpeg`, `wav→audio/wav`, `mp4|m4a→audio/mp4`, `flac→audio/flac`). **The subsequent PUT must use this exact `Content-Type` header** — S3 signs against it.

#### Client flow

1. `GET /presigned-url?alert_id=…&filename=…` → grab `presigned_url` + `content_type`
2. `PUT <presigned_url>` with `Content-Type: <content_type>` and the raw file bytes as body — this is the actual file upload (goes direct to S3, not through API Gateway)
3. Optionally `POST /metadata/{alert_id}` to attach CRM metadata

The pipeline auto-starts the moment the S3 PUT lands (S3 notification → `EchoIQ_gemini_transcription`).

#### Errors

| Status | `error_code` | Cause |
|---|---|---|
| 400 | `MISSING_ALERT_ID` / `INVALID_ALERT_ID` | As above |
| 400 | `MISSING_FILENAME` / `INVALID_FILENAME` | Missing, has `/` `\` or `..` |
| 400 | `UNSUPPORTED_FORMAT` | Extension not allowed |
| 409 | `DUPLICATE_ALERT_ID` | Audio already exists for this `alert_id` |

---

### `POST /metadata/{alert_id}` → `EchoIQ_receive_and_upload`

Attach metadata for a file uploaded via presigned URL (or overwrite metadata set during `POST /upload`).

#### Path param

- `alert_id` — must correspond to an already-uploaded audio file under `audio/`.

#### Request body

Same optional metadata fields as `POST /upload`. At least one field required.

#### 200 Response

```json
{
  "success": true,
  "alert_id": "EFM-9978-17",
  "metadata_key": "metadata/EFM-9978-17__OUT-2026-03-15-002.json"
}
```

#### Errors

| Status | `error_code` | Cause |
|---|---|---|
| 400 | `INVALID_REQUEST` / `MISSING_ALERT_ID` / `INVALID_ALERT_ID` | Standard validation |
| 404 | `AUDIO_NOT_FOUND` | No matching file in `audio/` |

---

## 3.2 Results API

All endpoints are pure GETs (no body). CORS-permissive. All return `application/json`.

### `GET /results/{alert_id}` → `EchoIQ_get_results`

Transcription-only (no analysis). Internal fields (`o_transcription`, `translation_en`, `language_code`) are stripped before returning; `audio_url` + `cleaned_audio_url` added.

#### 200 Response

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "speaker_count": 2,
  "segment_count": 38,
  "communication_quality": { /* §1.1 schema, or null */ },
  "transcription": {
    "segments": [ /* §1.2 — speaker/text/start_time/end_time/(optional audio_flag) */ ]
  },
  "audio_url":         "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "cleaned_audio_url": "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio_cleaned/EFM-9978-17__OUT-2026-03-15-002.wav"
}
```

**`cleaned_audio_url`** is a 16 kHz mono WAV written by `voice_features` (librosa noise-reduce + resample + normalize). Returned as `null` if the cleaned file doesn't exist yet (voice_features hasn't run or failed). Extension is always `.wav` regardless of original upload format.

#### Error responses

```json
{ "error": "<message>" }
```

| Status | Message pattern |
|---|---|
| 400 | `alert_id is required` |
| 404 | `Transcription not found for alert_id: <id>` |
| 500 | `Failed to read transcription: <exception>` / `Internal error: <exception>` |

---

### `GET /analysis/{alert_id}` → `EchoIQ_get_results`

Full `call_analysis/<base>.json` payload (see §2.6) plus `audio_url` + `cleaned_audio_url`.

#### 200 Response

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "language_code": "hi-IN",
  "communication_quality": { /* §1.1 */ },
  "dialect": { /* §1.4 consensus */ },
  "demographics": { /* §1.4 consensus */ },
  "analysis": {
    "turns":   [ /* §1.5 turns, each with agent_guidance appended */ ],
    "summary": { /* §1.5 summary */ }
  },
  "audio_url":         "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "cleaned_audio_url": "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio_cleaned/EFM-9978-17__OUT-2026-03-15-002.wav"
}
```

`cleaned_audio_url` is `null` if the cleaned WAV hasn't been produced (voice_features missing or failed). See `/results/{alert_id}` note for details.

#### Error responses

| Status | Body |
|---|---|
| 400 | `{"error":"alert_id is required"}` |
| 404 | `{"error":"Analysis not found for alert_id: <id>"}` |
| 500 | `{"error":"Failed to read analysis: …"}` |

---

### `GET /full/{alert_id}` → `EchoIQ_get_full`

Merged dashboard payload — combines `metadata/`, `transcriptions/`, and `call_analysis/` into a single JSON, plus two audio URLs. Designed for polling:

- `audio_url` — the original uploaded recording (always present)
- `cleaned_audio_url` — 16 kHz mono WAV from `voice_features` librosa cleanup. `null` until `audio_cleaned/<base>.wav` exists
- `analysis`, `dialect`, `demographics` — `null` until `call_analysis/<base>.json` has been written
- `analysis.summary.demographic_confidence_trajectory` — 5-checkpoint array covering PS bonus "confidence rising turn-by-turn"
- `analysis.summary.distress_escalation` + `analysis.summary.supervisor_alert` — PS bonus distress-trigger, computed Lambda-side (`probabilities.Distress >= 0.50` AND `distress_intensity >= 0.80`)
- `analysis.turns[].distress_flag` — optional marker on turns that crossed the threshold
- metadata fields — only present if `metadata/<base>.json` exists

#### 200 Response

```json
{
  "alert_id":          "EFM-9978-17",
  "file_name":         "OUT-2026-03-15-002.mp3",
  "total_duration":    "03:42",
  "audio_url":         "https://…/audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "cleaned_audio_url": "https://…/audio_cleaned/EFM-9978-17__OUT-2026-03-15-002.wav" | null,

  // --- metadata fields (only present if metadata/<base>.json exists, any subset) ---
  "call_type":           "OUTBOUND",
  "call_time":           "2026-03-15T10:02:00+05:30",
  "call_id":             "…",
  "customer_id":         "…",
  "account_number":      "…",
  "customer_mobile":     "…",
  "analyst_id":          "…",
  "disposition_code":    "…",
  "recording_file":      "…",
  "account_holder_name": "Ramesh Kumar",

  // --- transcription (always present if this endpoint returns 200) ---
  "speaker_count":         2,
  "segment_count":         38,
  "communication_quality": { /* §1.1 or null */ },
  "transcription": { "segments": [ /* §1.2 */ ] },

  // --- analysis merge (null until call_analysis/<base>.json written) ---
  "analysis":     { "turns": [ /* §1.5 */ ], "summary": { /* §1.5 */ } } | null,
  "dialect":      { /* §1.4 consensus */ } | null,         // only set when analysis is non-null
  "demographics": { /* §1.4 consensus */ } | null,         // only set when analysis is non-null

  "voice_features": [
    {
      "turn_index": 0,
      "pitch_variance": 132.5,
      "speech_rate": 1.5,
      "pause_frequency": 0.5,
      "voice_tremor": 0.045,
      "volume_shift": 0.048,
      "silence_fraction": 0.82
    }
  ]
}
```

**Note:** the transcription block does NOT include `translation_en` or the stand-alone `language_code` field — they are popped by the Lambda before merging. For the original-script transcript + translation, poll `GET /results/{alert_id}` instead (which also strips them) or go direct to the S3 JSON.

**`voice_features`** is `null` until `EchoIQ_voice_features` Lambda completes. Array of 6-feature dicts per borrower turn, ordered by time. Frontend joins to `analysis.turns` positionally (both arrays same length, same order, one entry per borrower turn).

#### Error responses

| Status | Body |
|---|---|
| 400 | `{"error":"alert_id is required"}` |
| 404 | `{"error":"Transcription not found for alert_id: <id>"}` |
| 500 | `{"error":"Failed to read transcription: …"}` / `{"error":"Internal error: …"}` |

---

### `GET /fusion/evaluation` → `EchoIQ_get_full`

Static Phase-3 artifact: offline fusion AUC comparison table (text-only vs voice-only vs fused). Routed through `EchoIQ_get_full` purely for Lambda-count economy.

#### 200 Response

Whatever JSON is at `s3://echoiq-demo-bucket/fusion/evaluation.json`. Shape is defined in `docs/model-testing.md`. Rough expected shape:

```json
{
  "generated_at": "2026-04-24T07:30:00Z",
  "sample_size": 120,
  "emotions": ["Frustration", "Distress", "Hostility", "Avoidance", "Shame",
               "Cooperation", "Confusion", "Relief", "Resignation", "Deception"],
  "auc": {
    "text_only":  { "Frustration": 0.71, "Distress": 0.78, /* … */ },
    "voice_only": { "Frustration": 0.58, "Distress": 0.64, /* … */ },
    "fused":      { "Frustration": 0.74, "Distress": 0.82, /* … */ }
  },
  "notes": "Free-text methodology notes"
}
```

#### 503 Response (artifact not generated yet)

```json
{ "error": "Fusion evaluation not yet generated" }
```

Frontend uses this purely to render a static comparison page — not part of any live call flow.

---

### `GET /list` → `EchoIQ_get_list`

Paginated list of calls, one summary row per `alert_id`. One summary row is built by joining `transcriptions/<base>.json`, `metadata/<base>.json` (optional), and `call_analysis/<base>.json` (optional) — all three tolerate missing files.

#### Query string (all optional)

| Param | Default | Notes |
|---|---|---|
| `page` | `1` | 1-indexed. Values < 1 clamp to 1. |
| `page_size` | `25` | Must be exactly `10`, `25`, `50`, or `100`; anything else → `25`. |
| `call_type` | — | Filters by metadata `call_type` (case-insensitive equality). Rows without metadata have `""` here and won't match. |
| `emotion` | — | Filters by `dominant_emotion` (exact match, case-sensitive, e.g. `Distress`). |
| `search` | — | Substring (case-insensitive) match against `alert_id` **or** `account_holder_name`. |

#### 200 Response

```json
{
  "total": 42,
  "page": 1,
  "page_size": 25,
  "items": [ /* one item per call — shape below */ ]
}
```

#### `items[]` shape

| Key | Type | Notes |
|---|---|---|
| `alert_id` | string | From the `<alert_id>__` filename prefix |
| `call_type` | string | From `metadata.call_type` (lowercased) — `""` if no metadata |
| `call_time` | string | From `metadata.call_time` — `""` if no metadata |
| `account_holder_name` | string | From `metadata.account_holder_name` — `""` if no metadata |
| `total_duration` | string | `MM:SS` from `transcriptions/` |
| `language_code` | string | From `transcriptions/` — `""` if absent |
| `dominant_emotion` | string | Most-frequent `turn.emotion` across the call's borrower turns (via `collections.Counter`). `""` if no analysis or no turns. Falls back to `turn.emotion` since `fused_emotion` is not emitted in the zip Lambda. |
| `overall_sentiment` | string | `analysis.summary.overall_sentiment` — `""` if no analysis |
| `distress_escalation` | boolean | `analysis.summary.distress_escalation` — `false` if no analysis |
| `coaching_flags_count` | integer | `len(analysis.summary.coaching_flags)` — `0` if no analysis |
| `dialect_group` | string | `call_analysis.dialect.dialect_group` — `""` if no analysis |
| `demographics_segment` | string | `call_analysis.demographics.occupation_segment.label`  — `""` if no analysis _or_ if that dimension is absent (the Gemini prompt currently returns `age_bracket` / `gender` / `education` / `urban_rural` / `region`; `occupation_segment` is therefore always empty under the current prompt — kept for forward-compat). |
| `customer_stress` | string | `transcriptions.communication_quality.customerStress` — `""` if no signals |
| `background_voices` | boolean | `transcriptions.communication_quality.backgroundVoices` — `false` if no signals |

#### Error response

| Status | Body |
|---|---|
| 404 | `{"error":"Not found"}` — path wasn't `/list` or `/summary` |
| 500 | `{"error":"Internal error: …"}` |

---

### `GET /summary` → `EchoIQ_get_list`

Aggregate stats over ALL calls in the bucket. Does a full pagination scan of `transcriptions/` every call — no caching. For ~10³ calls this is fine; if the set grows, cache it.

#### 200 Response

```json
{
  "total_cases": 42,
  "by_emotion":     { "Distress": 12, "Cooperation": 9, "Frustration": 7, /* missing keys = zero */ },
  "by_sentiment":   { "Negative": 18, "Mixed": 14, "Neutral": 7, "Positive": 3 },
  "by_call_type":   { "outbound": 36, "inbound": 6 },
  "distress_escalation_count": 9
}
```

All four object fields are `Counter`-style dicts — keys only exist if at least one call had that value. `total_cases` counts every call that had a `transcriptions/<base>.json` parseable (even if no analysis yet).
