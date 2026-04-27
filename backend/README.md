# EchoIQ — Backend

**9 AWS Lambda functions** behind **2 API Gateways** (upload + results). No local server — all processing runs on AWS. Audio is processed through an async S3-event-driven pipeline and results are fetched by the frontend via REST.

---

## Folder Structure

```
backend/
├── .env                  # secrets + config (git-ignored)
├── .env.example          # template — copy and fill in
├── lambdas/              # one directory per Lambda function
│   ├── call-analysis/
│   ├── dialect-demographics/
│   ├── gemini-transcription/
│   ├── generate-presigned-url/
│   ├── get-full/
│   ├── get-list/
│   ├── get-results/
│   ├── receive-and-upload/
│   └── voice-features/
└── config/
    ├── events/           # S3 notification + EventBridge rule JSONs
    ├── iam/              # per-Lambda IAM permission JSONs
    └── prompts/          # Bedrock Prompt Management JSON
```

---

## Pipeline Overview

```
User uploads audio (POST /upload  or  presigned S3 PUT)
        │
        ▼
  S3: audio/
        │  S3 trigger
        ▼
  EchoIQ_gemini_transcription       ← Gemini Flash (audio)
  · communication quality signals
  · speaker-labeled transcript
  · translation to English
        │
        ▼
  S3: transcriptions/
        │
        ├─── S3 trigger ──────────────────────────────────────────────────┐
        ▼                                                                  ▼
  EchoIQ_voice_features             ← librosa / noisereduce / webrtcvad
  · 6 acoustic features per turn     EchoIQ_dialect_demographics       ← Gemini Pro + Flash (audio)
  · cleaned audio WAV                · dialect group (10 groups)
        │                            · 5 demographic dimensions
        ▼                                                ▼
  S3: voice_features/            S3: dialect_demographics/
        │                                                │
        └──────────────── fan-in (either trigger) ───────┘
                                     │
                                     ▼
                         EchoIQ_call_analysis    ← Claude Opus 4.7 (Bedrock)
                         · 10-emotion per-turn classification
                         · agent guidance (≤20 words/turn)
                         · post-call narrative + coaching flags
                         · distress escalation detection
                                     │
                                     ▼
                             S3: call_analysis/

Frontend polls  GET /full/{alert_id}  → merged result
```

---

## Lambda Reference

### EchoIQ_gemini_transcription

| | |
|---|---|
| **Dir** | `lambdas/gemini-transcription/` |
| **Runtime** | ZIP — Python 3.11 + `google-genai`, `openai` |
| **Trigger** | S3 ObjectCreated — `audio/` prefix (`.mp3 .wav .m4a .mp4 .flac`) |
| **Reads** | `audio/{base}` |
| **Writes** | `transcriptions/{base}.json` |

**What it does — 3 sequential LLM calls:**

1. **Communication quality** — Gemini Flash reads the raw audio and returns:
   - `callClarity` (0–1), `agentInterruptions` (count), `customerStress` (0–1)
   - `backgroundVoices` (bool), `emotionalAudioCues` (list), `toneShifts` (list)
   - `languageDetected`, `languageCode`

2. **Transcription + diarization** — Gemini Flash returns speaker-labeled segments:
   - `speaker`: Agent / Borrower / family member by relation / ivr / third_party / unknown
   - `start_time` / `end_time` timestamps
   - `audio_flag` annotations where comm-quality signals match a segment
   - PII masked: account numbers, phone numbers, CIF IDs

3. **Translation** — Gemini Flash-Lite translates to English when `language_code` is a regional Indian language (mr-IN, ta-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN). Skipped for hi-IN and en-IN.

**Fallback chain (audio calls):**

| Attempt | Model |
|---|---|
| 1–2 | OpenAI `gpt-4o-audio-preview` |
| 3–4 | Gemini Flash |
| 5 | OpenAI audio (stable) |
| 6 | Gemini Flash (stable) |

**Env vars:** `GEMINI_API_KEY`, `GEMINI_MODEL_FLASH`, `GEMINI_MODEL_FLASH_LITE`, `GEMINI_MODEL_FLASH_STABLE`, `OPENAI_API_KEY`, `OPENAI_MODEL_AUDIO`, `OPENAI_MODEL_AUDIO_STABLE`, `REGIONAL_LANGUAGE_CODES`, `S3_INPUT_PREFIX`, `OUTPUT_PREFIX`

---

### EchoIQ_voice_features

| | |
|---|---|
| **Dir** | `lambdas/voice-features/` |
| **Runtime** | **Container** — Python 3.11 image with librosa, noisereduce, webrtcvad, soundfile, scipy |
| **Trigger** | S3 ObjectCreated — `transcriptions/` prefix |
| **Reads** | `transcriptions/{base}.json` + `audio/{base}` |
| **Writes** | `voice_features/{base}.json` + `audio_cleaned/{base}.wav` |

**Processing steps:**

1. Download audio from S3
2. Resample to 16 kHz (from 8 kHz)
3. Normalize amplitude
4. Denoise — `noisereduce` (prop_decrease=0.75, noise profile from first 0.5s)
5. Save cleaned WAV to `audio_cleaned/` — used by frontend audio player
6. Run WebRTC VAD per 30ms frame to detect speech vs. silence

**6 acoustic features extracted per borrower turn:**

| Feature | Method | High value means |
|---|---|---|
| `pitch_variance` | `librosa.yin()` std dev of F0 (50–500 Hz) | unstable / emotional pitch |
| `speech_rate` | onset events per second | fast / pressured speech |
| `pause_frequency` | silent runs ≥ 300ms per second | frequent hesitation |
| `voice_tremor` | jitter across F0 period variations | vocal instability |
| `volume_shift` | RMS energy std dev | erratic loudness |
| `silence_fraction` | fraction of VAD=false frames | low verbal output |

Agent turns are skipped — features extracted for Borrower turns only.

**Env vars:** `AUDIO_PREFIX`, `TRX_PREFIX`, `OUTPUT_PREFIX`, `CLEANED_AUDIO_PREFIX`, `TARGET_SR`

---

### EchoIQ_dialect_demographics

| | |
|---|---|
| **Dir** | `lambdas/dialect-demographics/` |
| **Runtime** | ZIP — Python 3.11 + `google-genai`, `openai` |
| **Trigger** | S3 ObjectCreated — `transcriptions/` prefix (via EventBridge rule, parallel to voice-features) |
| **Reads** | `transcriptions/{base}.json` + `audio/{base}` |
| **Writes** | `dialect_demographics/{base}.json` |

**What it does — dual-model consensus:**

Calls **Gemini Pro** and **Gemini Flash** independently on the audio. Outputs are merged:
- `dialect_group`: majority vote (most_common across both)
- `demographics`: dimension-by-dimension majority vote
- Confidence level set to the agreement level across models

**Dialect groups (10):**

```
Hindi_UP_Bihar       Hindi_Rajasthan_MP    Hindi_Delhi_NCR
Tamil_influenced     Telugu_influenced     Bengali_influenced
Marathi_influenced   Gujarati_influenced   Kannada_influenced
unknown
```

Classification is **phonetics only** — location mentions ("I live in Mumbai") are explicitly ignored per prompt instruction.

**5 demographic dimensions** (each with value + confidence + note):

| Dimension | Values |
|---|---|
| `age_bracket` | 18–25, 26–35, 36–50, 50+ |
| `gender` | Male, Female, Uncertain |
| `education` | Primary, Secondary, Graduate, Post-graduate |
| `urban_rural` | Urban, Semi-urban, Rural |
| `region` | State-level inference from dialect phonetics |

All outputs carry the disclaimer: *"Probabilistic agent guidance only — never a factual determination, never a basis for differential borrower treatment."*

**Fallback chain (same as gemini-transcription):** OpenAI audio × 2 → Gemini Flash × 2 → OpenAI stable → Gemini stable

**Env vars:** `GEMINI_API_KEY`, `GEMINI_MODEL_PRO`, `GEMINI_MODEL_FLASH`, `GEMINI_MODEL_PRO_STABLE`, `GEMINI_MODEL_FLASH_STABLE`, `OPENAI_API_KEY`, `OPENAI_MODEL_AUDIO`, `OPENAI_MODEL_AUDIO_STABLE`, `AUDIO_PREFIX`, `TRX_PREFIX`, `OUTPUT_PREFIX`

---

### EchoIQ_call_analysis

| | |
|---|---|
| **Dir** | `lambdas/call-analysis/` |
| **Runtime** | ZIP — Python 3.11 + `boto3` (Bedrock) |
| **Trigger** | S3 ObjectCreated — `voice_features/` prefix (fan-in: also fires from `dialect_demographics/`) |
| **Reads** | `transcriptions/{base}.json` + `voice_features/{base}.json` + `dialect_demographics/{base}.json` |
| **Writes** | `call_analysis/{base}.json` |

**Fan-in logic:** The Lambda is triggered by either voice_features or dialect_demographics writes. On first fire, if the other input is not yet in S3 it exits cleanly. When both are ready, the second trigger completes the analysis.

**What it does:**

Calls **Claude Opus 4.7** via Bedrock Prompt Management (`PROMPT_ARN` + `PROMPT_VERSION`). Inputs passed to Claude:
- English transcript (or `translation_en`)
- `total_duration`, `language_code`
- `communication_quality` signals
- `voice_features` per borrower turn
- `dialect_group`, `demographics`

**Claude returns:**

**Per turn:**
- `probabilities` — all 10 emotions scored 0–1, summing to 1.0
- `emotion` — dominant label
- `intensity` — 0–1
- `distress_intensity` — 0–1
- `rationale` — 1–2 sentence reasoning

**Summary:**
- `narrative` — post-call behavioral summary
- `coaching_flags` — list of agent coaching suggestions
- `overall_sentiment` — Positive / Neutral / Negative
- `demographic_confidence_trajectory` — 5 checkpoints (turn 0, ~25%, ~50%, ~75%, final) showing confidence per dimension building over the call

**Lambda-side (not Claude) — distress escalation:**

```python
if distress_intensity >= DISTRESS_THRESHOLD (default 0.80):
    turn.distress_flag = True
    summary.distress_escalation = True
    summary.supervisor_alert = {
        turn_index, timestamp, distress_score
    }
```

**Lambda-side — agent guidance mapping (≤20 words per turn):**

| Emotion | Guidance |
|---|---|
| Distress | "Shift to empathy mode. Acknowledge hardship before any offer." |
| Hostility | "Stay calm. If escalation continues, flag supervisor." |
| Frustration | "Validate the concern briefly, then redirect to resolution steps." |
| Avoidance | "Ask one direct question. Pause and wait for response." |
| Deception | "Note inconsistency. Continue factually; do not confront." |
| Shame | "Normalise the situation. Avoid blame language." |
| Confusion | "Slow down. Confirm understanding after each point." |
| Relief | "Reinforce. Confirm agreement and next steps clearly." |
| Cooperation | "Build momentum. Move to commitment and next steps." |
| Resignation | "Offer structured choice. Avoid open-ended questions." |

**Env vars:** `PROMPT_ARN`, `PROMPT_VERSION`, `BEDROCK_MODEL_ID`, `TRX_PREFIX`, `INPUT_PREFIX`, `DIALECT_PREFIX`, `OUTPUT_PREFIX`, `MAX_RETRIES`, `DISTRESS_THRESHOLD`

---

### EchoIQ_receive_and_upload

| | |
|---|---|
| **Dir** | `lambdas/receive-and-upload/` |
| **Runtime** | ZIP — Python 3.11 |
| **Trigger** | API Gateway POST |

**Routes:**

| Route | What it does |
|---|---|
| `POST /upload` | Accept audio (URL download or base64) + optional metadata. Saves to `audio/` and `metadata/`. Starts pipeline. |
| `POST /metadata/{alert_id}` | Save call metadata for an already-uploaded (presigned) file. |

**Validation:**
- `alert_id`: alphanumeric + hyphens + underscores only
- 409 if alert_id already exists in S3
- Max file size: 500 MB
- Supported formats: `.mp3 .wav .mp4 .m4a .flac`
- Unsafe S3 characters (`+`, `#`, `%`) replaced in filename

**Env vars:** `AWS_REGION`, `S3_BUCKET`, `S3_INPUT_PREFIX`, `METADATA_PREFIX`

---

### EchoIQ_generate_presigned_url

| | |
|---|---|
| **Dir** | `lambdas/generate-presigned-url/` |
| **Runtime** | ZIP — Python 3.11 |
| **Trigger** | API Gateway `GET /presigned-url?alert_id=X&filename=Y` |

Returns a presigned S3 PUT URL for direct browser → S3 upload. The pipeline starts automatically when the file lands in `audio/`.

**Response (200):**
```json
{
  "success": true,
  "presigned_url": "https://s3.amazonaws.com/...",
  "s3_key": "audio/ALERT_ID__filename.mp3",
  "content_type": "audio/mpeg",
  "expires_in": 900,
  "alert_id": "ALERT_ID"
}
```

**Env vars:** `AWS_REGION`, `S3_BUCKET`, `S3_INPUT_PREFIX`, `URL_EXPIRY` (default 900s, max 3600s)

---

### EchoIQ_get_full

| | |
|---|---|
| **Dir** | `lambdas/get-full/` |
| **Runtime** | ZIP — Python 3.11 |
| **Trigger** | API Gateway `GET /full/{alert_id}` |

Primary endpoint for the frontend. Merges all pipeline outputs into one response:

```
transcriptions/ + metadata/ + call_analysis/ + voice_features/  →  single JSON
```

Also serves `GET /fusion/evaluation` → returns `fusion/evaluation.json` (offline AUC metrics).

Generates pre-signed GET URLs for:
- `audio_url` — original upload (`audio/` prefix)
- `cleaned_audio_url` — noise-reduced WAV (`audio_cleaned/` prefix, if available)

**Env vars:** `REGION`, `S3_BUCKET`, `METADATA_PREFIX`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`, `AUDIO_PREFIX`, `CLEANED_AUDIO_PREFIX`

---

### EchoIQ_get_list

| | |
|---|---|
| **Dir** | `lambdas/get-list/` |
| **Runtime** | ZIP — Python 3.11 |
| **Trigger** | API Gateway `GET /list` and `GET /summary` |

**`GET /list`** — paginated call list for the home page.

Query params: `page`, `page_size` (10/25/50/100), `call_type`, `emotion`, `search`

Response item shape:
```json
{
  "alert_id", "call_type", "call_time", "account_holder_name",
  "total_duration", "language_code", "dominant_emotion",
  "overall_sentiment", "distress_escalation", "coaching_flags_count",
  "dialect_group", "customer_stress", "background_voices",
  "metadata"   // full raw metadata object — all key-value pairs sent at upload
}
```

**`GET /summary`** — aggregate stats for the home page stat strip:
```json
{
  "total_cases", "by_emotion", "by_sentiment",
  "by_call_type", "distress_escalation_count"
}
```

**Env vars:** `REGION`, `S3_BUCKET`, `METADATA_PREFIX`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`

---

### EchoIQ_get_results

| | |
|---|---|
| **Dir** | `lambdas/get-results/` |
| **Runtime** | ZIP — Python 3.11 |
| **Trigger** | API Gateway `GET /results/{alert_id}` and `GET /analysis/{alert_id}` |

Lighter alternative to `get-full` — returns individual pipeline outputs:

- `/results/{alert_id}` — transcription + communication_quality + audio URLs
- `/analysis/{alert_id}` — call_analysis + emotion turns + supervisor_alert + audio URLs

**Env vars:** `REGION`, `S3_BUCKET`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`, `AUDIO_PREFIX`, `CLEANED_AUDIO_PREFIX`

---

## Bedrock Prompt

**File:** `config/prompts/fraud-analysis-prompt.json`
**Managed via:** AWS Bedrock Prompt Management (`EchoIQ_echoiq_emotion_analysis`)
**Model:** `anthropic.claude-opus-4-7` (global)
**Deploy with:** `python scripts/deploy_prompts.py`

### Template Variables

| Variable | Source |
|---|---|
| `transcription` | Segment array from `transcriptions/` |
| `translation_en` | English translation (if regional language) |
| `total_duration` | From transcription metadata |
| `language_code` | Detected language |
| `communication_quality` | Comm quality signals from Gemini |
| `voice_features` | Per-turn acoustic features from librosa |
| `dialect_group` | From `dialect_demographics/` |
| `demographics` | 5 demographic dimensions |

### Output Schema

**Per turn:**
```json
{
  "turn_index": 0,
  "start_time": "00:00",
  "end_time": "00:12",
  "probabilities": {
    "Frustration": 0.45, "Distress": 0.20, "Hostility": 0.08,
    "Avoidance": 0.05, "Shame": 0.03, "Cooperation": 0.07,
    "Confusion": 0.05, "Relief": 0.03, "Resignation": 0.02, "Deception": 0.02
  },
  "emotion": "Frustration",
  "intensity": 0.72,
  "distress_intensity": 0.41,
  "rationale": "..."
}
```

**Summary:**
```json
{
  "narrative": "...",
  "coaching_flags": ["...", "..."],
  "overall_sentiment": "Negative",
  "demographic_confidence_trajectory": [
    { "checkpoint": "turn_0",   "age": "low",  "gender": "medium", "education": "low", "urban_rural": "medium", "region": "high" },
    { "checkpoint": "25pct",    ... },
    { "checkpoint": "50pct",    ... },
    { "checkpoint": "75pct",    ... },
    { "checkpoint": "final",    ... }
  ]
}
```

### Key Prompt Rules
- Weight text signal and voice signal equally — neither dominates by default
- Probability distributions must sum exactly to 1.0
- `demographic_confidence_trajectory` must have exactly 5 entries
- Do **not** use demographics as a basis for emotion labels
- Do **not** compute or mention distress escalation (Lambda handles this deterministically)

---

## S3 Bucket Layout

**Bucket:** `echoiq-demo-bucket`

```
audio/                  ← raw uploads (triggers gemini-transcription)
audio_cleaned/          ← noise-reduced 16 kHz WAVs (from voice-features)
transcriptions/         ← Gemini output: transcript + comm quality (triggers voice-features + dialect-demographics)
voice_features/         ← librosa output: 6 features per borrower turn (triggers call-analysis)
dialect_demographics/   ← Gemini dual-model output (triggers call-analysis)
call_analysis/          ← Claude output: emotion turns + summary
metadata/               ← optional call metadata (call_type, account_holder_name, etc.)
fusion/                 ← offline evaluation.json (AUC metrics)
```

---

## Environment Variables

**Full reference** (`backend/.env`):

```bash
# ── AWS ─────────────────────────────────────────────
REGION=ap-south-1            # use REGION, not AWS_REGION (reserved by Lambda runtime)
LAMBDA_ROLE_ARN=             # shared IAM execution role for all Lambdas
AWS_ACCOUNT_ID=123456789012

# ── S3 ──────────────────────────────────────────────
S3_BUCKET=echoiq-demo-bucket
S3_INPUT_PREFIX=audio/
TRANSCRIPTIONS_PREFIX=transcriptions/
OUTPUT_PREFIX=voice_features/
DIALECT_PREFIX=dialect_demographics/
ANALYSIS_PREFIX=call_analysis/
METADATA_PREFIX=metadata/
CLEANED_AUDIO_PREFIX=audio_cleaned/
TARGET_SR=16000

# ── Gemini ──────────────────────────────────────────
GEMINI_API_KEY=
GEMINI_MODEL_PRO=gemini-2.0-pro-preview
GEMINI_MODEL_FLASH=gemini-2.0-flash
GEMINI_MODEL_FLASH_LITE=gemini-2.0-flash-lite
GEMINI_MODEL_PRO_STABLE=gemini-2.0-pro
GEMINI_MODEL_FLASH_STABLE=gemini-2.0-flash

# ── OpenAI (fallback) ────────────────────────────────
OPENAI_API_KEY=
OPENAI_MODEL_AUDIO=gpt-4o-audio-preview
OPENAI_MODEL_TEXT=gpt-4o-mini
OPENAI_MODEL_AUDIO_STABLE=gpt-4o-audio-preview
OPENAI_MODEL_TEXT_STABLE=gpt-4o-mini

# ── Bedrock / Claude ─────────────────────────────────
BEDROCK_MODEL_ID=anthropic.claude-opus-4-7
PROMPT_ARN=arn:aws:bedrock:ap-south-1:123456789012:prompt/<id>
PROMPT_VERSION=<version>

# ── Pipeline tuning ──────────────────────────────────
DISTRESS_THRESHOLD=0.80
URL_EXPIRY=900
MAX_RETRIES=3
REGIONAL_LANGUAGE_CODES=mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN

```

---

## Deploy & Ops Scripts

All scripts live in `scripts/` (repo root) and run from PowerShell at the repo root.

| Script | Command | Purpose |
|---|---|---|
| `deploy_all.py` | `python scripts/deploy_all.py` | Create or update all zip Lambdas with latest code + env vars |
| `deploy_prompts.py` | `python scripts/deploy_prompts.py` | Push `config/prompts/fraud-analysis-prompt.json` to Bedrock Prompt Management |
| `setup_ecr_and_iam.py` | `python scripts/setup_ecr_and_iam.py` | Create ECR repo + shared IAM execution role (first-time only) |
| `setup_s3.py` | `python scripts/setup_s3.py` | Create `echoiq-demo-bucket` bucket with folder structure |
| `setup_api_gateways.py` | `python scripts/setup_api_gateways.py` | Create 2 HTTP API Gateways (upload + results) and wire to Lambdas |
| `setup_triggers.py` | `python scripts/setup_triggers.py` | Wire S3 notifications + EventBridge rule for pipeline triggers |
| `setup_bucket_public.py` | `python scripts/setup_bucket_public.py` | Make `audio/` and `audio_cleaned/` publicly readable (for frontend audio player) |
| `update_iam_policies.py` | `python scripts/update_iam_policies.py` | Apply per-Lambda IAM permission JSONs from `config/iam/` |
| `clear_logs.py` | `python scripts/clear_logs.py` | Delete CloudWatch log groups (Lambda recreates fresh on next run) |
| `batch_upload.py` | `python scripts/batch_upload.py` | Bulk-upload audio files from `backend/data/recordings/` via presigned URLs |

**Container Lambdas** (`voice-features`, `call-analysis`) are deployed via Docker — see `lambdas/voice-features/Dockerfile`. Build and push in Git Bash:

```bash
# Build
docker build -t echoiq-voice-features backend/lambdas/voice-features/

# Tag and push to ECR
docker tag echoiq-voice-features:latest \
  123456789012.dkr.ecr.ap-south-1.amazonaws.com/echoiq-voice-features:latest
docker push \
  123456789012.dkr.ecr.ap-south-1.amazonaws.com/echoiq-voice-features:latest
```

---

## Rules

- Each Lambda reads env vars via `os.environ["KEY"]` — no `.get()` defaults, fail loudly on missing config.
- Use `REGION`, never `AWS_REGION` — `AWS_REGION` is reserved by the Lambda runtime.
- Lambda IAM permissions are per-function JSON files in `config/iam/`. Edit there, apply with `update_iam_policies.py`.
- Any change to an API request or response shape → update `docs/api-contract.md` in the same commit.
- Resource naming: Lambdas = `EchoIQ_<name>` · S3 bucket = `echoiq-demo-bucket`.
