# EchoIQ — Customer Emotion & Dialect Intelligence

> **Collections AI Hackathon — Problem #6**
> Track 2: Communication & Outreach Intelligence · Difficulty ★★★★

A multimodal (audio + transcript) system that analyses collections calls turn-by-turn — tracking the emotional arc of the borrower, detecting regional dialect, inferring a demographic profile, delivering per-turn agent guidance, and raising real-time distress escalation flags for supervisors.

**Author:** Pranshu — backend, AWS deployment, ML and frontend

---

## What EchoIQ does

A collections agent uploads a recorded call (WAV/MP3). The pipeline runs fully async on AWS and within ~65–110 seconds produces:

- Full transcript with speaker diarisation (Agent / Borrower) and timestamps
- English translation for regional-language calls
- 6 acoustic features per borrower turn extracted by librosa (pitch variance, speech rate, pause frequency, voice tremor, volume shift, silence fraction)
- Communication quality signals (call clarity, interruption counts, background voices, customer stress, language detection, code-switching) from Gemini audio analysis
- Dialect classification — 9 Indian dialect groups, dual-model Gemini Flash + Pro consensus
- Demographic inference — 5 dimensions (age bracket, gender, education, urban/rural, region), each with a per-dimension confidence score and disclaimer
- Per-turn emotion probabilities across 10 emotions from Claude Opus 4.7, fused with librosa features
- Per-turn ≤20-word agent guidance
- Post-call narrative, coaching flags, and overall sentiment
- Distress escalation flag + supervisor alert when borrower distress intensity ≥ 0.80
- Fused emotion AUC vs text-only baseline (must-pass criterion: ≥ 0.05 lift)

---

## Repository layout

```
echoiq/
├── backend/
│   ├── lambdas/              # 9 Lambda source dirs (one per Lambda)
│   │   ├── receive-and-upload/
│   │   ├── generate-presigned-url/
│   │   ├── gemini-transcription/
│   │   ├── voice-features/
│   │   ├── dialect-demographics/
│   │   ├── call-analysis/
│   │   ├── get-results/
│   │   ├── get-full/
│   │   └── get-list/
│   ├── config/
│   │   ├── prompts/          # Bedrock prompt JSON (Claude emotion analysis)
│   │   ├── iam/              # Per-Lambda IAM policy JSONs
│   │   └── events/           # EventBridge rule/target/notification JSONs
│   ├── data/
│   │   ├── recordings/       # Sample audio files for batch upload
│   │   └── metadata/         # Alert metadata JSONs for batch upload
│   └── README.md             # Full Lambda + prompt + S3 + env var reference
├── frontend/
│   ├── src/                  # Vite + React + TypeScript source
│   ├── Dockerfile.dev        # node:20-alpine + pnpm 9
│   └── README.md             # Frontend detailed reference
├── scripts/                  # Deploy + ops scripts (run from PowerShell)
│   ├── deploy_all.py
│   ├── deploy_frontend.py
│   ├── deploy_prompts.py
│   ├── setup_ecr_and_iam.py
│   ├── setup_s3.py
│   ├── setup_api_gateways.py
│   ├── setup_triggers.py
│   ├── setup_bucket_public.py
│   ├── update_iam_policies.py
│   ├── batch_upload.py
│   ├── clear_logs.py
│   └── download_s3.py
├── docs/
│   ├── architecture.md       # Pipeline topology + S3 layout + LLM chain
│   ├── aws-deployment.md     # All deployed resources + deploy commands
│   ├── problem-statement.md  # Full hackathon PS + our scope decisions
│   └── model-testing.md      # Fused AUC experiment — data, model, deliverables
├── docker-compose.yml        # Frontend dev only (backend is Lambda)
└── CLAUDE.md                 # Claude Code project instructions
```

---

## Architecture

```
  Browser (Vite SPA on CloudFront)
           │
  ┌────────┴──────────┐
  │                   │
  ▼                   ▼
Upload API GW      Results API GW
  │                   │
  ▼                   ▼
receive-and-upload   get-full / get-list / get-results
generate-presigned-url
  │
  │ (audio PUT via presigned URL)
  ▼
S3: echoiq-demo-bucket / audio/
  │
  │ S3 ObjectCreated
  ▼
gemini-transcription ──────────────► transcriptions/<base>.json
                                              │
                         ┌────────────────────┼──────────────────────┐
                         │ S3 ObjectCreated   │ EventBridge rule      │
                         ▼                    ▼                       │
                  voice-features      dialect-demographics            │
               (container, librosa)   (Gemini Pro+Flash)             │
                         │                    │                       │
                         │ voice_features/    │ dialect_demographics/ │
                         │ audio_cleaned/     │                       │
                         │                   │                        │
                         └────────┬──────────┘                       │
                                  │ (either write triggers)           │
                                  ▼                                   │
                           call-analysis ◄────────────────────────────┘
                         (Claude Opus 4.7)
                                  │
                                  ▼
                         call_analysis/<base>.json
```

**Fan-in logic:** `voice-features` and `dialect-demographics` run in parallel. `call-analysis` is triggered by writes to _either_ prefix. The first trigger exits with `WAIT:MISSING` if the other result isn't ready yet. Whichever fires second has both inputs available and runs the full Claude analysis.

---

## Pipeline — step by step

| Step | Lambda | What happens |
|---|---|---|
| 1 | `generate-presigned-url` | Browser gets a presigned S3 PUT URL for `audio/<alert_id>__<filename>` |
| 2 | _(S3 direct)_ | Browser PUTs audio directly to S3; triggers pipeline |
| 3 | `gemini-transcription` | **Call 1:** Gemini extracts communication quality signals from audio. **Call 2:** Gemini transcribes + diarises + places `audio_flag` annotations. **Call 3:** Gemini translates (regional languages only, text-only call). Writes `transcriptions/`. |
| 4 | `voice-features` | Container Lambda. noisereduce spectral gating + librosa 16 kHz resample. Extracts 6 acoustic features per borrower turn (pitch variance, speech rate, pause frequency, voice tremor, volume shift, silence fraction). Writes `voice_features/` + cleaned WAV to `audio_cleaned/`. |
| 5 | `dialect-demographics` | Dual-model Gemini consensus: Flash classifies dialect, Pro cross-checks. 5 demographic dimensions inferred from audio phonetics only. Per-dimension confidence score + disclaimer on every output. Writes `dialect_demographics/`. |
| 6 | `call-analysis` | Reads transcription + voice features + dialect/demographics. Claude Opus 4.7 via Bedrock Prompt Management produces: 10-emotion probabilities per borrower turn, intensity, rationale, agent guidance, post-call narrative, coaching flags, overall sentiment, demographic confidence trajectory (5 checkpoints). Lambda-side distress escalation: if `distress_intensity ≥ DISTRESS_THRESHOLD (0.80)`, sets `distress_flag: true` and populates `supervisor_alert`. Writes `call_analysis/`. |
| 7 | `get-full` | Merges all pipeline outputs. Generates presigned GET URLs for original + cleaned audio. Returns `FullResponse` to the frontend. |

---

## LLM Stack

| Provider | Model env var | Used for |
|---|---|---|
| **Gemini** (primary) | `GEMINI_MODEL_FLASH` | Communication quality, transcription, translation, dialect Flash pass |
| **Gemini** (primary) | `GEMINI_MODEL_PRO` | Dialect Pro cross-check, demographics |
| **Gemini** (stable fallback) | `GEMINI_MODEL_FLASH_STABLE` | Flash fallback on 503s |
| **Gemini** (stable fallback) | `GEMINI_MODEL_PRO_STABLE` | Pro fallback |
| **OpenAI** (audio fallback) | `OPENAI_MODEL_AUDIO` | Audio fallback for all Gemini audio calls |
| **Claude Opus 4.7** | `BEDROCK_MODEL_ID` | Per-turn emotion analysis, narrative, coaching flags |

### 4-tier fallback chain (all audio LLM calls)

Gemini preview models throw 503s under load. Both `gemini-transcription` and `dialect-demographics` implement the same chain via `_call_llm(tiers, ...)`:

```
1. Gemini preview     — 2 attempts, 20s / 40s backoff
2. OpenAI audio       — 2 attempts, 10s / 20s backoff
3. Gemini 2.5 stable  — 1 attempt
4. OpenAI stable      — 1 attempt
```

Log markers: `LLM_ERROR`, `LLM_TIER_EXHAUSTED`, `LLM_FALLBACK from=X to=Y`, `LLM_SUCCESS`.

### Claude rules

- Uses Bedrock Converse API (not direct HTTP)
- Prompt managed via Bedrock Prompt Management: `EchoIQ_echoiq_emotion_analysis` (ID `PROMPTID01`), `DRAFT` version pulled at runtime — no Lambda redeploy needed after prompt edits
- **Never send `temperature`** to Claude Opus 4.7 — it rejects the parameter. Sampling is model-internal
- Prompt inputs: `transcription`, `translation_en`, `total_duration`, `language_code`, `communication_quality`, `voice_features`, `dialect_group`, `demographics`

---

## Lambdas — reference

| Lambda dir | AWS name | Trigger | Type | Purpose |
|---|---|---|---|---|
| `receive-and-upload` | `EchoIQ_receive_and_upload` | API GW | zip | POST /upload + POST /metadata/{alert_id} |
| `generate-presigned-url` | `EchoIQ_presigned_url` | API GW | zip | GET /presigned-url — primary audio upload path |
| `gemini-transcription` | `EchoIQ_gemini_transcription` | S3 `audio/` | zip | 3 LLM calls: communication quality → transcription → translation |
| `voice-features` | `EchoIQ_voice_features` | S3 `transcriptions/` | **container** | librosa 6-feature extraction + noisereduce preprocessing |
| `dialect-demographics` | `EchoIQ_dialect_demographics` | EventBridge `transcriptions/` | zip | Gemini Pro + Flash dual-model dialect + demographics |
| `call-analysis` | `EchoIQ_call_analysis` | S3 `voice_features/` + EventBridge `dialect_demographics/` | zip | Claude Opus 4.7 emotion analysis + Lambda-side distress escalation |
| `get-results` | `EchoIQ_get_results` | API GW | zip | GET /results/{alert_id}, GET /analysis/{alert_id} |
| `get-full` | `EchoIQ_get_full` | API GW | zip | GET /full/{alert_id} — primary frontend endpoint |
| `get-list` | `EchoIQ_get_list` | API GW | zip | GET /list, GET /summary |

Container Lambdas (`voice-features`) use ECR repo `echoiq-voice-features` with `librosa`, `noisereduce`, `webrtcvad`, `soundfile`, `scikit-learn`, `joblib`, `numpy`, `scipy` pre-installed.

---

## S3 layout — `echoiq-demo-bucket`

| Prefix | Written by | Read by |
|---|---|---|
| `audio/` | presigned-url upload (browser) | gemini-transcription |
| `audio_cleaned/` | voice-features | get-full, get-results |
| `transcriptions/` | gemini-transcription | voice-features, dialect-demographics, call-analysis, get-* |
| `voice_features/` | voice-features | call-analysis |
| `dialect_demographics/` | dialect-demographics | call-analysis |
| `call_analysis/` | call-analysis | get-full, get-results, get-list |
| `metadata/` | receive-and-upload | get-full, get-list |
| `fusion/` | offline ML notebook | get-full (`/fusion/evaluation`) |

---

## AWS Resources

- **Region:** `ap-south-1` (Mumbai) · **Account:** `123456789012`
- **Lambdas (9):** `EchoIQ_*` prefix · IAM role: `EchoIQ_echoiq_lambda_role`
- **API Gateways (2):** `EchoIQ_upload_api` (upload + presigned URL) · `EchoIQ_results_api` (GET endpoints)
- **S3 (data):** `echoiq-demo-bucket` with EventBridge notifications
- **S3 (frontend):** `echoiq-demo-bucket-frontend` + CloudFront distribution `EDISTID12345XX`
- **Frontend URL:** `https://d1234567890abc.cloudfront.net`
- **EventBridge rules:** `EchoIQ_trigger_dialect_demographics` · `EchoIQ_trigger_call_analysis_on_dialect`
- **Bedrock prompt:** `EchoIQ_echoiq_emotion_analysis` (ID `PROMPTID01`)
- **ECR:** `echoiq-voice-features`

---

## Frontend

React 18 SPA — Vite 6, TypeScript (strict), Tailwind CSS v3, Nivo charts, React Router v6, axios.

**Three pages:**

| Route | Page | What it shows |
|---|---|---|
| `/` | Home | 4-stat strip (total calls, distress escalations, negative sentiment, top emotion) + paginated call card list |
| `/upload` | Upload | Alert ID input, drag-drop audio zone, optional metadata key–value accordion, processing spinner with polling |
| `/calls/:alert_id` | Analysis | 4-tab dashboard: Overview · Preprocessing · Turn-by-Turn · Emotional Arc |

**Analysis tabs:**

| Tab | Content |
|---|---|
| Overview | Post-call summary + coaching flags · Voice feature averages (librosa) · Dialect card (group + markers + evidence) · Demographics table (5 dims + confidence) · Emotion Snapshot (Nivo grouped bar, first half vs second half) · Communication quality |
| Preprocessing | Noise reduction method + sample rate info · Side-by-side `<audio>` controls for original and cleaned WAV |
| Turn-by-Turn | One card per conversation segment — agent turns compact (`bg-slate-50`), borrower turns expand/collapse with emotion-coloured `border-l-4`, agent guidance always visible, librosa feature grid in expanded state |
| Emotional Arc | Nivo `ResponsiveLine` — borrower intensity over turns, emotion-coloured points, custom tooltip with rationale · Distress Escalation Alert (interactive bar chart per turn + supervisor alert result; "How does this work?" collapsible) · Demographic Confidence Trajectory (checkpoint cards with "Heard" note + 5-dim confidence badges) |

**Local dev:**

```bash
# Git Bash — from repo root
docker compose up frontend
# Opens at http://localhost:5173

# After code changes:
docker compose restart frontend
```

**Deploy to production:**

```powershell
# PowerShell — from repo root
python scripts/deploy_frontend.py
```

Builds `dist/`, syncs to S3, invalidates CloudFront.

---

## Deploy Scripts

All scripts run from **PowerShell** at repo root. Never use the AWS CLI directly from WSL.

### One-time setup (first deploy)

```powershell
python scripts/setup_ecr_and_iam.py     # ECR repo + IAM role
python scripts/setup_s3.py              # S3 bucket + EventBridge notifications
python scripts/deploy_prompts.py        # Bedrock prompt (Claude emotion analysis)
python scripts/deploy_all.py            # All 9 Lambdas + both API Gateways
python scripts/setup_triggers.py        # EventBridge rules + targets
python scripts/setup_api_gateways.py    # API Gateway routes (if not done by deploy_all)
```

### Daily iterative deploy

```powershell
# All 9 Lambdas
python scripts/deploy_all.py

# Subset — substring match on Lambda dir name
python scripts/deploy_all.py transcription dialect
python scripts/deploy_all.py call-analysis

# Bedrock prompt only (after editing backend/config/prompts/fraud-analysis-prompt.json)
python scripts/deploy_prompts.py

# Frontend
python scripts/deploy_frontend.py
```

### Utility scripts

| Script | Purpose |
|---|---|
| `batch_upload.py` | Bulk seed audio files from `backend/data/recordings/` into S3 for testing |
| `download_s3.py` | Interactive S3 browser — download by prefix, alert_id, or filename |
| `clear_logs.py` | Wipe CloudWatch log groups for all Lambdas |
| `update_iam_policies.py` | Re-apply IAM policies from `backend/config/iam/` to live Lambda roles |
| `setup_bucket_public.py` | Make S3 bucket objects publicly readable (run once for audio URL access) |

---

## Env vars (`backend/.env` — git-ignored)

Copy from `.env.example` and fill in. Never commit this file.

```bash
# AWS
REGION=ap-south-1
AWS_ACCOUNT_ID=123456789012
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
LAMBDA_ROLE_ARN=arn:aws:iam::123456789012:role/EchoIQ_echoiq_lambda_role
S3_BUCKET=echoiq-demo-bucket

# Gemini (primary models)
GEMINI_API_KEY=...
GEMINI_MODEL_PRO=gemini-2.0-pro-exp-02-05
GEMINI_MODEL_FLASH=gemini-2.0-flash-exp
GEMINI_MODEL_FLASH_LITE=gemini-2.0-flash-lite

# Gemini (stable fallbacks)
GEMINI_MODEL_PRO_STABLE=gemini-2.5-pro
GEMINI_MODEL_FLASH_STABLE=gemini-2.5-flash

# OpenAI (audio + text fallbacks)
OPENAI_API_KEY=...
OPENAI_MODEL_AUDIO=gpt-4o-audio-preview
OPENAI_MODEL_TEXT=gpt-4o
OPENAI_MODEL_AUDIO_STABLE=gpt-4o-audio-preview-2024-12-17
OPENAI_MODEL_TEXT_STABLE=gpt-4o-2024-11-20

# Bedrock (Claude Opus 4.7)
BEDROCK_MODEL_ID=us.anthropic.claude-opus-4-7-20251001-v1:0
BEDROCK_EMOTION_PROMPT_ARN=arn:aws:bedrock:ap-south-1:123456789012:prompt/PROMPTID01
BEDROCK_EMOTION_PROMPT_VERSION=DRAFT
```

`AWS_REGION` is a reserved Lambda env key — always use `REGION` instead. Using `AWS_REGION` throws `InvalidParameterValueException`.

---

## Output schema (key fields)

`GET /full/{alert_id}` returns `FullResponse`:

```jsonc
{
  "alert_id": "EFM-9981-607",
  "file_name": "...",
  "total_duration": "2:37",
  "audio_url": "https://...",          // presigned GET URL
  "cleaned_audio_url": "https://...",  // presigned GET URL (16 kHz WAV)
  "call_type": "collections",
  "call_time": "2026-04-23 14:32",
  "account_holder_name": "...",
  "communication_quality": {
    "callClarity": "Clear",
    "agentInterruptions": 2,
    "customerInterruptions": 1,
    "backgroundVoices": false,
    "customerStress": "high",          // calm | mild | high
    "responseLatencyRisk": "low",
    "emotionalAudioCues": "crying at 01:45",
    "toneShifts": "...",
    "language_detected": {
      "primary_language": "Marathi",
      "languages_detected": ["Marathi", "Hindi"],
      "code_switching": true,
      "agent_language": "Marathi",
      "customer_language": "Marathi"
    }
  },
  "transcription": {
    "segments": [
      { "speaker": "Agent", "text": "...", "start_time": "00:00", "end_time": "00:08" },
      { "speaker": "Borrower", "text": "...", "start_time": "00:08", "end_time": "00:22",
        "audio_flag": "voice tremor at 00:14" }
    ]
  },
  "voice_features": [
    {
      "turn_index": 0,
      "pitch_variance": 48.3,       // Hz
      "speech_rate": 2.1,           // words/sec
      "pause_frequency": 0.14,      // pauses/sec
      "voice_tremor": 0.031,
      "volume_shift": 0.008,
      "silence_fraction": 0.09
    }
  ],
  "dialect": {
    "dialect_group": "Marathi_influenced",
    "confidence": "high",
    "dialect_markers": ["nasal vowels", "Mumbai Hindi particles"],
    "notes": "..."
  },
  "demographics": {
    "age_bracket":  { "value": "36-50",      "confidence": "medium", "confidence_note": "Probabilistic..." },
    "gender":       { "value": "Male",        "confidence": "high",   "confidence_note": "..." },
    "education":    { "value": "Secondary",   "confidence": "low",    "confidence_note": "..." },
    "urban_rural":  { "value": "Urban",       "confidence": "medium", "confidence_note": "..." },
    "region":       { "value": "Maharashtra", "confidence": "high",   "confidence_note": "..." }
  },
  "analysis": {
    "turns": [
      {
        "turn_index": 0,
        "start_time": "00:08",
        "end_time": "00:22",
        "probabilities": {
          "Frustration": 0.12, "Distress": 0.71, "Hostility": 0.03,
          "Avoidance": 0.04, "Shame": 0.05, "Cooperation": 0.01,
          "Confusion": 0.02, "Relief": 0.01, "Resignation": 0.01, "Deception": 0.00
        },
        "emotion": "Distress",
        "intensity": 0.71,
        "distress_flag": false,
        "rationale": "...",
        "agent_guidance": "Acknowledge hardship, offer EMI deferral option"
      }
    ],
    "summary": {
      "narrative": "...",
      "coaching_flags": ["Agent interrupted borrower at turn 3"],
      "overall_sentiment": "Negative",
      "distress_escalation": true,
      "supervisor_alert": {
        "turn_index": 4,
        "timestamp": "01:45",
        "distress_score": 0.83,
        "reason": "Distress intensity crossed 0.80 threshold"
      },
      "demographic_confidence_trajectory": [
        {
          "at_turn_index": 0, "timestamp": "00:08",
          "age_bracket": "low", "gender": "medium", "education": "low",
          "urban_rural": "low", "region": "medium", "note": "..."
        }
        // 4 more checkpoints at 25%, 50%, 75%, final turn
      ]
    }
  }
}
```

---

## Emotion taxonomy (10 emotions)

| Emotion | Voice signal | Collections meaning |
|---|---|---|
| Frustration | Rising pitch, fast rate | Ease pressure immediately |
| Distress | Tremor, slow rate, dropping volume | Shift to empathy mode |
| Hostility | High volume, very fast rate | Supervisor flag |
| Avoidance | Short turns, frequent pauses | Change approach entirely |
| Shame | Low volume, long pauses | Reduce formality |
| Cooperation | Steady pace, engaged tone | Push toward commitment |
| Confusion | Slow rate, rising pitch at turn end | Simplify immediately |
| Relief | Softer tone, slower rate | Close now |
| Resignation | Flat tone, low energy | Last-chance re-engagement |
| Deception | Long pause, uneven speech rate | Flag for review |

---

## Dialect groups (9)

Hindi — UP/Bihar belt · Hindi — Rajasthan/MP · Hindi — Delhi/NCR · Tamil-influenced · Telugu-influenced · Bengali-influenced · Marathi-influenced · Gujarati-influenced · Kannada-influenced

---

## Fused emotion AUC — must-pass criterion

The hackathon requires: **fused AUC ≥ text-only AUC + 0.05**.

Model: per-emotion binary logistic regression (one-vs-all, `class_weight='balanced'`).
- **Text-only features:** 10-dim Claude emotion probability vector per turn
- **Voice features:** 6-dim librosa vector per turn
- **Fused:** 16-dim concatenation, both standardised via `StandardScaler`

Deliverables saved to `s3://echoiq-demo-bucket/fusion/`:
- `model_fused.joblib` — 10 binary LR classifiers
- `model_text_only.joblib` — text-only baseline
- `scaler.joblib` — fitted StandardScaler
- `evaluation.json` — macro AUC numbers, per-emotion breakdown, pass/fail flag

See `docs/model-testing.md` for full training code, fallback plan (MFCCs, Random Forest, per-speaker normalisation), and dataset details.

---

## Hard rules

- **Never run `aws` CLI from WSL** — not installed there. Use CMD one-liners or boto3 scripts from PowerShell.
- **Never commit `backend/.env`** — contains API keys and AWS credentials.
- **Never use `AWS_REGION` as a Lambda env var** — reserved, throws `InvalidParameterValueException`. Use `REGION`.
- **Never send `temperature` to Claude Opus 4.7** — rejected. Model samples internally.
- **Never use `'use client'`, `next/*` imports, or `process.env.*` in the frontend** — it's Vite, not Next.js.
- **Frontend env vars must be `VITE_*`** and accessed via `import.meta.env.*`.
- **Frontend charts: Nivo only** — no Recharts.
- **Lambda env vars: fail loudly** — `os.environ["KEY"]`, no `.get()` with silent defaults.
- Each Lambda is self-contained — no shared app layer.

---

## Coding standards

- Lambda source: `backend/lambdas/<name>/lambda_function.py`
- Lambda naming: `EchoIQ_<name>` (Lambdas) · `echoiq-<name>` (S3 — no uppercase/underscores)
- LLM calls: boto3 Bedrock Converse API for Claude · `google-genai` for Gemini · no wrapper module
- Frontend: TypeScript strict · Space Grotesk font · `brand.*` Tailwind tokens for blue accents · `rounded-xl` cards · `shadow-sm` hover only
- API shape changes: update `docs/architecture.md` in the same commit

---

## Docs

| File | What's in it |
|---|---|
| `docs/architecture.md` | Full pipeline topology, Lambda table, LLM chain, S3 layout, fan-in logic, distress escalation, EventBridge wiring |
| `docs/aws-deployment.md` | All deployed AWS resources, every deploy command, env var groups, deployment patterns to avoid |
| `docs/problem-statement.md` | Full verbatim hackathon PS (input spec, emotion/dialect/demographic tables, acceptance criteria) + our scope decisions |
| `docs/model-testing.md` | Fused AUC experiment: features, model code, metrics, deliverables, fallback plan, dataset sources |
| `backend/README.md` | Per-Lambda detail, Bedrock prompt schema, S3 layout, full env var reference, deploy script table |
| `frontend/README.md` | Full frontend reference: Docker setup, design system, every page and tab, API layer, TypeScript types |
