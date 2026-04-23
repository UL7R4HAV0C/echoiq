# EchoIQ — Prompts & API Reference

Single source of truth for every prompt the pipeline sends to Gemini / Claude, and every HTTP endpoint the frontend can call. Kept in sync with the live Lambda code in `backend/lambdas/lambdas/*`.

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

All stage outputs are JSON on S3, keyed by `<alert_id>__<filename-stem>`.

---

# Part 1 — Prompts

There are **5 prompts** total: 3 hardcoded Gemini prompts inside `gemini_transcription`, 1 hardcoded Gemini prompt inside `dialect_demographics`, and 1 Bedrock-managed Claude prompt.

## 1.1 Gemini — Call 1: Audio Signals (collections framing)

**Lambda:** `EchoIQ_gemini_transcription`
**Model:** `GEMINI_MODEL_FLASH`
**File ref:** `backend/lambdas/lambdas/gemini-transcription-fraud-analysis/lambda_function.py` → `get_communication_quality()`
**Input:** raw audio (Gemini File API URI) + prompt text
**Purpose:** paralinguistic signals only — things the transcript cannot capture (interruptions, stress, background voices, emotional cues, tone shifts).

### Prompt body (abbreviated — full text in source)

> You are analysing a recorded Indian debt-collections call between a collections agent and a borrower.
>
> Report ONLY audio signals that cannot be derived from the transcript text. Do not make emotion judgements — downstream models do that.
>
> ## Signal categories — evaluate ONLY these seven:
> CALL CLARITY · AGENT INTERRUPTIONS · CUSTOMER INTERRUPTIONS · BACKGROUND VOICES · CUSTOMER STRESS · RESPONSE LATENCY · EMOTIONAL AUDIO CUES · TONE SHIFTS
>
> Return ONLY a raw JSON object — no markdown.

### Output schema

```json
{
  "callClarity": "Clear | Moderate | Poor",
  "agentInterruptions": 0,
  "customerInterruptions": 0,
  "backgroundVoices": false,
  "customerStress": "calm | mild | high",
  "responseLatencyRisk": "none | low | high",
  "emotionalAudioCues": "null, or short string e.g. 'crying at 01:45'",
  "toneShifts": "null, or short string describing transition with timestamp",
  "language_detected": {
    "primary_language": "Hindi",
    "languages_detected": ["Hindi", "English"],
    "agent_language": "Hindi",
    "customer_language": "Hindi",
    "code_switching": true
  }
}
```

---

## 1.2 Gemini — Call 2: Transcription + Diarization + PII masking

**Lambda:** `EchoIQ_gemini_transcription`
**Model:** `GEMINI_MODEL_FLASH`
**File ref:** same Lambda → `build_transcription_prompt()` / `get_transcription()`
**Input:** same audio file URI + the Call-1 `communication_quality` JSON
**Purpose:** speaker-labeled transcript with timestamps, optional `audio_flag` per segment, optional `language_code` when the Call-1 signal didn't resolve a language.

### Prompt highlights

- Preserve original script (Devanagari, Tamil, etc.) — no transliteration
- Speaker labels: `Agent`, `Borrower`, family roles (`son`, `daughter`, `wife`, `husband`, `father`, `mother`, `grandson`, `granddaughter`), `ivr`, `third_party`, `unknown`
- PII masking: account → `XXXX<last 4>`, mobile → `XXXXXX<last 4>`, CIF → `CIF****`
- **Do NOT mask:** amounts, dates, reference numbers, OTPs
- Ambiguous amounts (hajar vs lakh) → `[amount unclear]`
- Inaudible spans → `[inaudible]`
- When `communication_quality` is present, annotate relevant segments with a short `audio_flag` string

### Output schema

```json
{
  "language_code": "hi-IN",   // only present when Call-1 had no language_detected
  "transcription": {
    "segments": [
      {
        "speaker": "Agent",
        "text": "Sir, yeh overdue payment ke baare mein baat kar raha hoon.",
        "start_time": "00:00",
        "end_time": "00:05"
      },
      {
        "speaker": "Borrower",
        "text": "Haan ji, bataiye.",
        "start_time": "00:05",
        "end_time": "00:08",
        "audio_flag": "response latency before account number"  // optional
      }
    ]
  }
}
```

---

## 1.3 Gemini — Call 3: Translation to English (regional-language calls only)

**Lambda:** `EchoIQ_gemini_transcription`
**Model:** `GEMINI_MODEL_FLASH_LITE` (cheapest — text-only call)
**File ref:** `get_translation()`
**Input:** transcription segments list + `language_code`
**Purpose:** per-segment English translation for downstream Claude analysis; original-script transcript preserved for audit.

### Prompt highlights

- Return SAME number of segments in SAME order
- Each output segment keeps the original `speaker`, `start_time`, `end_time`, and `audio_flag` (if present)
- Preserve PII masking literally: `XXXX4321` stays `XXXX4321`
- Preserve banking terms literally: `EMI`, `UPI`, `NEFT`, `RTGS`, `OTP`, `KYC`, `khata`, `passbook`, `cheque`
- Prioritise accuracy over fluency

### Output schema

```json
{
  "segments": [
    {
      "speaker": "Agent",
      "text": "Sir, I am calling about the overdue payment.",
      "start_time": "00:00",
      "end_time": "00:05"
    }
  ]
}
```

---

## 1.4 Gemini — Dialect + Demographics (dual-model consensus)

**Lambda:** `EchoIQ_dialect_demographics`
**Models:** runs **both** `GEMINI_MODEL_FLASH` and `GEMINI_MODEL_PRO` on the same audio + prompt, then consensuses
**File ref:** `backend/lambdas/lambdas/dialect-demographics/lambda_function.py` → `build_prompt()`
**Input:** raw audio file URI
**Purpose:** classify borrower dialect into 1 of 9 Indian regional groups and infer 5 demographic dimensions with confidence + disclaimer.

### Prompt highlights

- Analyse the **borrower** only (not the agent)
- Pick dialect from: `Hindi_UP_Bihar`, `Hindi_Rajasthan_MP`, `Hindi_Delhi_NCR`, `Tamil_influenced`, `Telugu_influenced`, `Bengali_influenced`, `Marathi_influenced`, `Gujarati_influenced`, `Kannada_influenced`, or `unknown`
- Every demographic dimension MUST include `value`, `confidence` (`low | medium | high`), and a verbatim `confidence_note` disclaimer
- Disclaimer text (literal): _"Probabilistic agent guidance only — not a factual determination, never a basis for differential borrower treatment."_

### Output schema (single model response)

```json
{
  "dialect": {
    "dialect_group": "Hindi_UP_Bihar",
    "confidence": "medium",
    "dialect_markers": ["Bhojpuri vowel shift", "retroflex consonants"],
    "notes": "brief free-text"
  },
  "demographics": {
    "age_bracket":  {"value": "36-50",      "confidence": "medium", "confidence_note": "<disclaimer>"},
    "gender":       {"value": "Male",       "confidence": "high",   "confidence_note": "<disclaimer>"},
    "education":    {"value": "Secondary",  "confidence": "low",    "confidence_note": "<disclaimer>"},
    "urban_rural":  {"value": "Semi-urban", "confidence": "medium", "confidence_note": "<disclaimer>"},
    "region":       {"value": "Bihar",      "confidence": "medium", "confidence_note": "<disclaimer>"}
  }
}
```

### Consensus rule (after both models respond)

- **`dialect_group`** — majority vote (`Counter.most_common(1)`); ties → Flash's pick
- **`dialect_markers`** — union of both lists, sorted
- **`confidence`** — median of the two
- **`demographics[dim]`** — prefer Pro output per dimension; fall back to Flash if Pro missing

Consensus output is what gets written to `dialect_demographics/<base>.json`.

---

## 1.5 Claude — EchoIQ Emotion Analysis (Bedrock Prompt Management)

**Lambda:** `EchoIQ_call_analysis`
**Model:** `global.anthropic.claude-opus-4-7`
**Prompt resource:** Bedrock Prompt `EchoIQ_echoiq_emotion_analysis`
**Prompt ID:** `PROMPTID01`
**Prompt ARN:** `arn:aws:bedrock:ap-south-1:123456789012:prompt/PROMPTID01`
**Version:** `DRAFT` — edit the prompt in the Bedrock console or by re-running `deploy_prompts.py`; Lambdas pick up changes on next invocation, no redeploy needed
**Source of truth:** `backend/lambdas/config/prompts/fraud-analysis-prompt.json`

### Template variables (all 8 required)

| Variable | Source |
|---|---|
| `transcription` | `transcriptions/<base>.json` → `translation_en` (if regional) or `transcription` (else) |
| `total_duration` | `transcriptions/<base>.json` → `total_duration` |
| `communication_quality` | `transcriptions/<base>.json` → `communication_quality` (Gemini Call-1 output) |
| `translation_en` | `transcriptions/<base>.json` → `translation_en` or `null` |
| `language_code` | `transcriptions/<base>.json` → `language_code` |
| `voice_features` | `voice_features/<base>.json` → `per_turn_features` |
| `dialect_group` | `dialect_demographics/<base>.json` → `dialect.dialect_group` |
| `demographics` | `dialect_demographics/<base>.json` → `demographics` |

### Prompt highlights

- For **each** borrower turn, return a 10-dim probability distribution summing to 1.0 over: **Frustration, Distress, Hostility, Avoidance, Shame, Cooperation, Confusion, Relief, Resignation, Deception**
- Use BOTH transcript text AND the per-turn voice features + audio flags to decide
- `distress_escalation = true` iff any borrower turn has `P(Distress) + P(Hostility) > 0.80`
- Never use demographics to label emotion (bias-guard)
- If `translation_en` is present, analyse that; native transcript is audit-only
- Output raw JSON only

### Output schema

```json
{
  "turns": [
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
      "rationale": "Borrower mentions medical hardship; voice tremor elevated."
    }
  ],
  "summary": {
    "narrative": "2–4 sentence post-call narrative.",
    "coaching_flags": ["Acknowledge hardship before pushing for a date"],
    "overall_sentiment": "Negative",
    "distress_escalation": true
  }
}
```

After Claude responds, `call_analysis` appends a rule-based `agent_guidance` string (≤20 words) to each turn based on the dominant emotion — no model call, pure lookup table:

| Emotion | Guidance |
|---|---|
| Distress | Shift to empathy mode. Acknowledge hardship before any offer. |
| Hostility | Stay calm. If escalation continues, flag supervisor. |
| Frustration | Ease pressure. Offer a pause before next question. |
| Avoidance | Change approach — stop asking, start listening. |
| Shame | Reduce formality. Reassure this is manageable. |
| Cooperation | Push gently toward commitment. Close now. |
| Confusion | Simplify immediately. One question at a time. |
| Relief | Close now. Reconfirm the commitment and end warmly. |
| Resignation | Last-chance re-engagement. Offer a concrete path. |
| Deception | Flag for supervisor review. Do not confront directly. |

---

# Part 2 — HTTP APIs

Two HTTP API Gateways — **upload** (write path) and **results** (read path). Both are public (no auth) for the hackathon demo.

| Name | Base URL |
|---|---|
| `EchoIQ_upload_api`  | `https://abcde12345.execute-api.ap-south-1.amazonaws.com` |
| `EchoIQ_results_api` | `https://abcde12345.execute-api.ap-south-1.amazonaws.com` |

CORS: `*` origins / `*` methods / `*` headers. Every Lambda returns `Access-Control-Allow-Origin: *` in its own headers too.

File naming convention for the pipeline: **`<alert_id>__<filename>.<ext>`**. `alert_id` must match `^[a-zA-Z0-9_-]+$`. The Lambdas split on `__` to extract it.

---

## 2.1 Upload API

### `POST /upload`

Upload audio as either a remote URL to fetch or base64 in the body. For files > ~6 MB, use `GET /presigned-url` instead.

**Request body (JSON):**

```json
{
  "alert_id": "EFM-9978-17",             // required, [a-zA-Z0-9_-]+
  "filename": "OUT-2026-03-15-002.mp3",  // required if audio_data; optional with audio_url
  "audio_url":  "https://example.com/recording.mp3",  // one of audio_url or audio_data
  "audio_data": "<base64-encoded bytes>",             // one of audio_url or audio_data

  // optional metadata (any subset):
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

**200 Response:**

```json
{
  "success": true,
  "alert_id": "EFM-9978-17",
  "s3_key": "audio/EFM-9978-17__OUT-2026-03-15-002.mp3",
  "message": "Upload complete — processing started."
}
```

**Errors:** `400 MISSING_ALERT_ID` · `400 INVALID_ALERT_ID` · `400 INVALID_REQUEST` · `400 UNSUPPORTED_FORMAT` · `409 DUPLICATE_ALERT_ID`.

---

### `GET /presigned-url`

For client-side direct uploads to S3 (recommended for large files).

**Query string:**
- `alert_id` (required) — `[a-zA-Z0-9_-]+`
- `filename` (required) — must end with `.mp3`, `.wav`, `.mp4`, `.m4a`, or `.flac`

**200 Response:**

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

**Client flow:**
1. `GET /presigned-url?alert_id=…&filename=…` → grab `presigned_url` + `content_type`
2. `PUT <presigned_url>` with header `Content-Type: <content_type>` and binary body — this is the actual file upload
3. Optionally `POST /metadata/{alert_id}` to attach metadata

Once the S3 PUT lands, the pipeline kicks off automatically (S3 event → transcription Lambda).

**Errors:** `400 MISSING_ALERT_ID` · `400 INVALID_ALERT_ID` · `400 MISSING_FILENAME` · `400 INVALID_FILENAME` · `400 UNSUPPORTED_FORMAT` · `409 DUPLICATE_ALERT_ID`.

---

### `POST /metadata/{alert_id}`

Attach metadata for a file uploaded via presigned URL (or overwrite the metadata set during `POST /upload`).

**Path param:** `alert_id` — must match an already-uploaded audio file.

**Request body (JSON):** same optional metadata fields as `POST /upload`.

**200 Response:**

```json
{
  "success": true,
  "alert_id": "EFM-9978-17",
  "metadata_key": "metadata/EFM-9978-17__OUT-2026-03-15-002.json"
}
```

**Errors:** `400 MISSING_ALERT_ID` · `400 INVALID_ALERT_ID` · `400 INVALID_REQUEST` · `404 AUDIO_NOT_FOUND`.

---

## 2.2 Results API

All read endpoints take no body; they're pure GETs. `alert_id` must match an existing pipeline output.

### `GET /results/{alert_id}`

Transcription only (lighter payload — no analysis). Strips internal fields (`o_transcription`, `translation_en`, `language_code`) before returning.

**200 Response:**

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "speaker_count": 2,
  "segment_count": 38,
  "communication_quality": { /* Gemini Call-1 output, see §1.1 */ },
  "transcription": {
    "segments": [ /* see §1.2 */ ]
  },
  "audio_url": "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio/EFM-9978-17__OUT-2026-03-15-002.mp3"
}
```

**404** if transcription not yet written.

---

### `GET /analysis/{alert_id}`

Full `call_analysis/<base>.json` output — the Claude emotion analysis + agent guidance + dialect + demographics.

**200 Response:**

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "language_code": "hi-IN",
  "communication_quality": { /* see §1.1 */ },
  "dialect": { /* consensus, see §1.4 */ },
  "demographics": { /* consensus, see §1.4 */ },
  "analysis": {
    "turns": [
      {
        "turn_index": 3,
        "start_time": "00:45",
        "end_time": "01:02",
        "probabilities": { /* 10 emotions */ },
        "emotion": "Distress",
        "intensity": 0.72,
        "rationale": "…",
        "agent_guidance": "Shift to empathy mode. Acknowledge hardship before any offer."
      }
    ],
    "summary": { /* see §1.5 */ }
  },
  "audio_url": "https://echoiq-demo-bucket.s3.ap-south-1.amazonaws.com/audio/EFM-9978-17__OUT-2026-03-15-002.mp3"
}
```

**404** if analysis not yet written.

---

### `GET /full/{alert_id}`

Everything merged into one payload for the dashboard: metadata + transcription + analysis (if ready) + dialect + demographics + audio URL. Analysis / dialect / demographics are `null` if the stage hasn't completed yet — client can poll this endpoint.

**200 Response:**

```json
{
  "alert_id": "EFM-9978-17",
  "file_name": "OUT-2026-03-15-002.mp3",
  "total_duration": "03:42",
  "audio_url": "https://…",

  // optional metadata fields (only present if metadata/ JSON exists)
  "call_type": "OUTBOUND",
  "call_time": "2026-03-15T10:02:00+05:30",
  "account_holder_name": "Ramesh Kumar",
  /* … */

  "speaker_count": 2,
  "segment_count": 38,
  "communication_quality": { /* §1.1 */ },
  "transcription": { "segments": [ /* §1.2 */ ] },

  "analysis": { "turns": [ /* … */ ], "summary": { /* … */ } },
  "dialect": { /* §1.4 */ },
  "demographics": { /* §1.4 */ }
}
```

`404` if transcription missing (transcription is the required base).

---

### `GET /fusion/evaluation`

Static Phase-3 artifact: offline fusion AUC table (text-only vs voice-only vs fused).

**200 Response:** whatever JSON is at `s3://echoiq-demo-bucket/fusion/evaluation.json` (shape defined in `docs/model-testing.md`).
**503 `{"error": "Fusion evaluation not yet generated"}`** if the file hasn't been uploaded yet.

Frontend uses this purely to render a static comparison page — it's not part of any live call flow.

---

### `GET /list`

Paginated call list, one summary row per alert_id.

**Query string (all optional):**
- `page` (default `1`, ≥ 1)
- `page_size` (default `25`, must be one of `10`, `25`, `50`, `100`)
- `call_type` — filter by metadata `call_type` (case-insensitive)
- `emotion` — filter by `dominant_emotion` (exact match, e.g. `Distress`)
- `search` — substring match against `alert_id` or `account_holder_name` (case-insensitive)

**200 Response:**

```json
{
  "total": 42,
  "page": 1,
  "page_size": 25,
  "items": [
    {
      "alert_id": "EFM-9978-17",
      "call_type": "outbound",
      "call_time": "2026-03-15T10:02:00+05:30",
      "account_holder_name": "Ramesh Kumar",
      "total_duration": "03:42",
      "language_code": "hi-IN",
      "dominant_emotion": "Distress",
      "overall_sentiment": "Negative",
      "distress_escalation": true,
      "coaching_flags_count": 2,
      "dialect_group": "Hindi_UP_Bihar",
      "demographics_segment": "Self-employed",
      "customer_stress": "high",
      "background_voices": false
    }
  ]
}
```

`dominant_emotion` = most-frequent `emotion` across the call's borrower turns.

---

### `GET /summary`

Aggregate stats across every call in the bucket (unfiltered, uncached).

**200 Response:**

```json
{
  "total_cases": 42,
  "by_emotion":  { "Distress": 12, "Cooperation": 9, "Frustration": 7, /* … */ },
  "by_sentiment": { "Negative": 18, "Mixed": 14, "Neutral": 7, "Positive": 3 },
  "by_call_type": { "outbound": 36, "inbound": 6 },
  "distress_escalation_count": 9
}
```

---

## 2.3 Smoke test (end-to-end)

**Git Bash:**

```
aws s3 cp docs/recordings/EFM-9978-17__OUT-2026-03-15-002.mp3 s3://echoiq-demo-bucket/audio/
# wait ~2 min
curl -s https://abcde12345.execute-api.ap-south-1.amazonaws.com/full/EFM-9978-17 | jq
```

Watch pipeline progress:

```
aws s3 ls s3://echoiq-demo-bucket/transcriptions/
aws s3 ls s3://echoiq-demo-bucket/voice_features/
aws s3 ls s3://echoiq-demo-bucket/dialect_demographics/
aws s3 ls s3://echoiq-demo-bucket/call_analysis/
```

Tail any Lambda:

```
aws logs tail /aws/lambda/EchoIQ_gemini_transcription --since 10m --region ap-south-1
```
