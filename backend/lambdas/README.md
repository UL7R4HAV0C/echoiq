# Fraud Analytics Voice Pipeline

A production serverless pipeline on AWS that receives Indian bank fraud investigation call recordings, transcribes them using Gemini or Sarvam AI, enhances the transcripts, runs AI-powered fraud analysis and compliance auditing via Claude, and serves structured results through a REST API.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Pipeline Flow (Detailed)](#pipeline-flow-detailed)
3. [Lambda Functions (All 11)](#lambda-functions)
4. [API Reference](#api-reference)
5. [Language Support & Routing](#language-support--routing)
6. [Prompts & AI Models](#prompts--ai-models)
7. [Scripts Reference](#scripts-reference)
8. [Evals & LLM Judge](#evals--llm-judge)
9. [MLflow Prompt Registry](#mlflow-prompt-registry)
10. [Configuration & IAM](#configuration--iam)
11. [AWS Infrastructure](#aws-infrastructure)
12. [Deployment Guide](#deployment-guide)
13. [Data Directory](#data-directory)
14. [Key Design Decisions](#key-design-decisions)
15. [Environment Variables Reference](#environment-variables-reference)
16. [Output Schemas](#output-schemas)
17. [Tests](#tests)
18. [Documentation Reference](#documentation-reference)

---

## Architecture Overview

```
                        ┌────────────────────────────────────────────────┐
                        │               CLIENT APPLICATION               │
                        └──────────┬─────────────────────┬──────────────┘
                                   │                     │
                    POST /upload   │          GET /presigned-url
                    POST /metadata │                     │
                                   ▼                     ▼
                        ┌──────────────────┐   ┌──────────────────┐
                        │  L3 receive-and  │   │  L8 presigned-   │
                        │  upload (API GW) │   │  url  (API GW)   │
                        └────────┬─────────┘   └────────┬─────────┘
                                 │                      │ presigned PUT URL
                                 ▼                      ▼
                        ┌────────────────────────────────────┐
                        │         S3  audio/                 │
                        └────────────┬───────────────────────┘
                                     │ S3 ObjectCreated
                          ┌──────────▼──────────────┐
                          │  L2b gemini-transcription│  ◄── PRIMARY PATH
                          │  Call 1: audio signals   │
                          │  Call 2: transcription   │
                          │  Call 3: translation     │
                          │  (regional only)         │
                          └────┬─────────────────────┘
                        success│           │ failure
                               │           ▼
                               │  ┌────────────────────┐
                               │  │ L1 start-          │
                               │  │ transcription      │  ◄── FALLBACK PATH
                               │  │ (AWS Transcribe)   │
                               │  └────────┬───────────┘
                               │           │ EventBridge
                               │           ▼
                               │  ┌────────────────────┐
                               │  │ L2 enhance-and-    │
                               │  │ save               │
                               │  │  en-IN/hi-IN:      │
                               │  │  Claude enhances   │──────────────────┐
                               │  │  regional:         │                  │
                               │  │  → regional/       │──► L7            │
                               │  └────────────────────┘   regional-      │
                               │                           analysis        │
                               │                           (Gemini)        │
                               ▼                               │           │
                        ┌────────────────────────────────────◄┘           │
                        │          S3  transcriptions/        ◄────────────┘
                        └────┬─────────────────────────┬─────┘
                   S3 notif. │                         │ EventBridge
                             ▼                         ▼
                  ┌──────────────────┐     ┌──────────────────┐
                  │ L5 call-analysis │     │ L6 compliance-   │
                  │ (Claude Bedrock) │     │ check (Claude)   │
                  └────────┬─────────┘     └────────┬─────────┘
                           ▼                        ▼
                  S3 call_analysis/        S3 compliance/
                           │                        │
                           └──────────┬─────────────┘
                                      ▼
                        ┌─────────────────────────────┐
                        │   Results API (API Gateway)  │
                        │  L4  /results /analysis      │
                        │  L9  /full/{alert_id}        │
                        │  L10 /list  /summary         │
                        └─────────────────────────────┘
```

---

## Pipeline Flow (Detailed)

### Step 1 — Audio Upload

Two upload methods:

**Direct upload (L3):** Client POSTs audio as base64 or URL to `/upload`. Lambda 3 downloads/decodes the audio and saves to `S3 audio/`. Optional metadata (call_type, customer_id, account_number, etc.) can be included or sent separately via `/metadata/{alert_id}`.

**Presigned URL upload (L8):** For files >4.5 MB. Client GETs a presigned URL from `/presigned-url`, then PUTs audio bytes directly to S3 (bypasses Lambda payload limit). Supports files up to 5 GB. After upload, client POSTs metadata via `/metadata/{alert_id}` (L3).

S3 key format: `audio/{alert_id}__{filename}.ext`

### Step 2 — Transcription (Primary: L2b)

Lambda 2b is triggered by S3 ObjectCreated on `audio/`. It makes up to 3 Gemini/Sarvam API calls:

- **Call 1 — Audio signals (always Gemini):** Analyzes raw audio for communication quality metrics: call clarity, interruption counts, background voices, response latency, suspicious audio risk, customer stress level, primary language detection. Uses `GEMINI_SIGNALS_MODEL`. Non-fatal — if this call fails, Call 2 still runs.

- **Call 2 — Transcription:** Transcribes the audio with speaker labels, PII masking (account numbers → XXXX+last4, mobile → XXXXXX+last4, CIF IDs), and audio flag annotations. When `TRANSCRIPTION_MODEL=sarvam` (current production): uses Sarvam `saaras:v3` model (handles code-mixed Hinglish). When `TRANSCRIPTION_MODEL=gemini`: uses `GEMINI_MODEL`. Fatal — failure triggers L1 fallback.

- **Call 3 — Translation (regional languages only):** Text-only call that translates transcript segments to English, segment-by-segment, preserving segment count and timestamps. Kept separate from Call 2 to avoid MAX_TOKENS errors on long regional transcripts. Non-fatal — failure logs warning, output saved without `translation_en`.

Output saved to `transcriptions/{alert_id}__{filename}.json`. This triggers L5 (S3 notification) and L6 (EventBridge) in parallel.

### Step 3 — Transcription (Fallback: L1 → L2 → L7)

Activated only when L2b fails. L2b directly invokes L1 as a Lambda-to-Lambda call.

**L1** starts an AWS Transcribe job with `IdentifyLanguage` scoped to 11 Indian language codes. Transcribe runs asynchronously and fires an EventBridge event on completion.

**L2** receives the EventBridge event. Downloads the Transcribe output, calls Gemini File API for audio signals, then:
- **en-IN / hi-IN:** Sends raw transcript + audio signals to Claude (Bedrock) for enhancement — fixes transcription errors, refines speaker labels, masks PII, annotates audio flags. Output → `transcriptions/`.
- **Regional languages (mr-IN, ta-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN):** Skips Claude, saves raw data to `transcriptions_regional/` and triggers L7.

**L7** receives the `transcriptions_regional/` event. Calls Gemini text API (no audio, text-only) to enhance the native-script transcript AND produce an English translation. Merges both into the data and saves to `transcriptions/`, which triggers L5 and L6.

### Step 4 — Fraud Analysis (L5) + Compliance Check (L6)

Both run in parallel when `transcriptions/` receives a new file.

**L5** fetches the fraud-analysis prompt from Bedrock Prompt Management, renders it with the transcript and audio signals, and calls Claude. Output: structured JSON with voice analytics (talk time, sentiment timeline, behavioral analysis), red flags, customer/transaction details, risk score (0–100), and resolution details. Saved to `call_analysis/`.

**L6** fetches the compliance prompt from Bedrock, renders it, calls Claude for a 10-finding compliance audit, then **overwrites Claude's `overall_score`** with an exact weighted formula computed in code (Opening 15%, Verification 25%, Compliance 35%, Professionalism 15%, Closing 10%). Saved to `compliance/`.

### Step 5 — Results

**L4** handles per-resource GET endpoints (`/results`, `/analysis`, `/compliance`). Strips internal fields (`o_transcription`, `translation_en`, `language_code`) before returning.

**L9** merges all 4 sources (metadata + transcription + analysis + compliance) into a single unified JSON response.

**L10** provides a paginated, filterable case list (`/list`) and aggregate statistics (`/summary`).

---

## Lambda Functions

### L1 — start-transcription-fraud-analysis
**File:** `lambdas/start-transcription-fraud-analysis/lambda_function.py`

**Trigger:** Invoked directly by L2b (Lambda-to-Lambda) when Gemini/Sarvam transcription fails.

**Purpose:** Starts an AWS Transcribe job with automatic language detection. This is the fallback path entry point.

**Key functions:**
- `lambda_handler()` — Processes the invocation event, extracts S3 audio key
- `start_transcription_job()` — Calls `transcribe.start_transcription_job()` with language identification scoped to 11 Indian languages

**AWS Transcribe parameters:**
- `IdentifyLanguage: True`
- `LanguageOptions`: en-IN, hi-IN, mr-IN, ta-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN
- `ShowSpeakerLabels: True`, `MaxSpeakerLabels: {MAX_SPEAKER_LABELS}`
- Job name: UUID-based with "fraud-analysis-" prefix

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `INPUT_PREFIX`, `MAX_SPEAKER_LABELS`

**IAM required:** `transcribe:StartTranscriptionJob`, `s3:GetObject` on `audio/*`

---

### L2 — enhance-and-save-fraud-analysis
**File:** `lambdas/enhance-and-save-fraud-analysis/lambda_function.py`

**Trigger:** EventBridge rule matching Transcribe job state `COMPLETED` or `FAILED` with job name prefix `fraud-analysis-`.

**Purpose:** Fallback path post-processing. Downloads Transcribe output, gets Gemini audio signals, enhances with Claude (English/Hindi) or routes to L7 (regional).

**Key functions:**
- `lambda_handler()` — Entry point; routes to `process_transcription_job()`
- `is_already_processed()` — Checks S3 object tag `transcribed=true` on source audio (idempotency)
- `fetch_transcript()` — Downloads raw Transcribe JSON from output URL
- `is_blank_audio()` — Detects silent/blank recordings
- `build_ordered_speaker_lines()` — Converts Transcribe item-level output into ordered speaker segments with timestamps
- `get_communication_quality_from_gemini()` — Uploads audio to Gemini File API and analyzes for quality signals
- `enhance_with_claude()` — Fetches enhance-transcript prompt from Bedrock, renders with `o_transcription` and `communication_quality`, calls Claude
- `save_result_to_s3()` — Writes to `transcriptions/`
- `save_regional_to_s3()` — Writes to `transcriptions_regional/` (regional languages only)
- `tag_audio_as_processed()` — Puts `transcribed=true` tag on source audio

**Language routing:**
- en-IN, hi-IN → Claude enhancement → `transcriptions/`
- mr-IN, ta-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN → Skip Claude → `transcriptions_regional/`

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `OUTPUT_PREFIX`, `ENHANCE_PROMPT_ARN`, `ENHANCE_PROMPT_VERSION`, `MAX_RETRIES`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `REGIONAL_LANGUAGE_CODES`, `REGIONAL_OUTPUT_PREFIX`

**IAM required:** `s3:GetObject/PutObjectTagging` on `audio/*`, `s3:PutObject` on `transcriptions/*` and `transcriptions_regional/*`, `transcribe:GetTranscriptionJob`, `bedrock:Converse`, `bedrock:GetPrompt`

---

### L2b — gemini-transcription-fraud-analysis
**File:** `lambdas/gemini-transcription-fraud-analysis/lambda_function.py`

**Trigger:** S3 ObjectCreated on `audio/` prefix (primary path — runs before L1).

**Purpose:** Primary transcription path. Three Gemini/Sarvam API calls per audio file. Falls back to L1 on failure. Writes directly to `transcriptions/`, bypassing L2 and L7 entirely on success.

**Key functions:**
- `lambda_handler()` — S3 event handler; calls `process_file()` per record
- `is_already_processed()` — Checks S3 tag `gemini_transcribed=true`
- `output_already_exists()` — Secondary check: S3 `head_object` on output key
- `gemini_upload_file()` — Uploads audio to Gemini File API (multipart), polls until `ACTIVE` state
- `get_communication_quality()` — Call 1: audio signals + language detection (always Gemini, `GEMINI_SIGNALS_MODEL`)
- `get_transcription()` — Call 2: full transcript with speaker labels, PII masking, audio flags. Routes to `sarvam_transcribe()` if `TRANSCRIPTION_MODEL=sarvam`
- `sarvam_transcribe()` — Calls Sarvam STT API with `SARVAM_STT_MODEL` (saaras:v3 or saarika:v2.5)
- `get_translation()` — Call 3 (regional only): segment-by-segment English translation. Routes to `sarvam_translate_segments()` if `TRANSCRIPTION_MODEL=sarvam`
- `invoke_l1_fallback()` — Lambda:Invoke call to L1 with original S3 event
- `parse_audio_key()` — Extracts `alert_id` and `filename` from S3 key (splits on `__`)

**Transcription model switching:**
- `TRANSCRIPTION_MODEL=sarvam` (production): Calls 2 & 3 use Sarvam API. Call 1 always uses Gemini.
- `TRANSCRIPTION_MODEL=gemini`: All 3 calls use Gemini.
- Switch via `scripts/update_l2_config.py`.

**Retry logic:**
- Gemini API: 3 retries, `20s × attempt` backoff on HTTP 429/503
- Gemini final retry uses `GEMINI_FALLBACK_MODEL` (gemini-2.5-pro) if env var set
- Sarvam API: 3 retries, `20s × attempt` backoff

**Fallback trigger conditions:**
- Gemini file upload failure (Gemini mode only — in Sarvam mode, upload failure is non-fatal)
- Gemini transcription failure (Call 2)

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `S3_INPUT_PREFIX`, `OUTPUT_PREFIX`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_SIGNALS_MODEL`, `GEMINI_FALLBACK_MODEL`, `L1_FUNCTION_NAME`, `REGIONAL_LANGUAGE_CODES`, `MAX_RETRIES`, `TRANSCRIPTION_MODEL`, `SARVAM_API_KEY`, `SARVAM_STT_MODEL`

**IAM required:** `s3:GetObject/PutObjectTagging` on `audio/*`, `s3:PutObject/GetObject` on `transcriptions/*`, `lambda:InvokeFunction` on L1

---

### L3 — receive-and-upload-fraud-analysis
**File:** `lambdas/receive-and-upload-fraud-analysis/lambda_function.py`

**Trigger:** API Gateway POST `/upload` and POST `/metadata/{alert_id}`

**Purpose:** API entry point for audio ingestion. Accepts audio via URL download or base64 encoding. Also handles metadata-only submissions for presigned URL uploads.

**Key functions:**
- `lambda_handler()` — Routes to `handle_upload()` or `handle_metadata()` based on path
- `handle_upload()` — Validates alert_id, checks duplicates, routes to `handle_audio_url()` or `handle_audio_data()`
- `handle_audio_url()` — Downloads audio from external URL (max 500 MB), uploads to S3
- `handle_audio_data()` — Decodes base64 audio, uploads to S3
- `handle_metadata()` — Verifies audio file exists for alert_id (must be uploaded first), saves metadata JSON
- `is_duplicate()` — S3 `list_objects_v2` with alert_id prefix (MaxKeys=1)
- `save_metadata()` — Saves CRM metadata fields to `metadata/` prefix

**Validation rules:**
- `alert_id`: regex `^[a-zA-Z0-9_-]+$`
- Filename: no path traversal (`..`, `/`, `\`)
- Extensions: `.mp3`, `.wav`, `.mp4`, `.m4a`, `.flac`
- File size: 500 MB max

**Metadata fields accepted:** `call_type`, `call_time`, `call_id`, `customer_id`, `account_number`, `customer_mobile`, `analyst_id`, `disposition_code`, `recording_file`, `account_holder_name`

**Error codes:** `MISSING_ALERT_ID` (400), `INVALID_ALERT_ID` (400), `DUPLICATE_ALERT_ID` (409), `INVALID_FILENAME` (400), `UNSUPPORTED_FORMAT` (400), `FILE_TOO_LARGE` (413), `DOWNLOAD_FAILED` (400), `INVALID_AUDIO_DATA` (400)

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `S3_INPUT_PREFIX`, `METADATA_PREFIX`

**IAM required:** `s3:PutObject` on `audio/*` and `metadata/*`, `s3:ListBucket`

---

### L4 — get-results-fraud-analysis
**File:** `lambdas/get-results-fraud-analysis/lambda_function.py`

**Trigger:** API Gateway GET `/results/{alert_id}`, `/analysis/{alert_id}`, `/compliance/{alert_id}`

**Purpose:** Returns individual result types for a given alert_id. Strips internal fields before returning.

**Key functions:**
- `lambda_handler()` — Routes to `get_transcription()`, `get_analysis()`, or `get_compliance()` based on path
- `find_file_by_alert_id()` — S3 `list_objects_v2` with prefix `{prefix}{alert_id}__`, MaxKeys=1
- `get_audio_url()` — Constructs `https://{bucket}.s3.{region}.amazonaws.com/{audio_prefix}{key}`

**Stripped fields:** `o_transcription`, `translation_en`, `language_code` (internal; not for API consumers)

**Environment variables:** `REGION`, `S3_BUCKET`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`, `COMPLIANCE_PREFIX`, `AUDIO_PREFIX`

**IAM required:** `s3:GetObject`, `s3:ListBucket` on `transcriptions/*`, `call_analysis/*`

---

### L5 — call-analysis-fraud-analysis
**File:** `lambdas/call-analysis-fraud-analysis/lambda_function.py`

**Trigger:** S3 ObjectCreated on `transcriptions/` prefix with `.json` suffix (S3 notification).

**Purpose:** Fraud analysis. Reads the enhanced transcript, calls Claude via Bedrock with the fraud-analysis prompt, saves the structured analysis JSON.

**Key functions:**
- `lambda_handler()` — S3 event handler; calls `process_file()` per record
- `process_file()` — Reads transcription JSON, calls `analyze_call()`, saves output
- `analyze_call()` — Fetches fraud-analysis prompt from Bedrock (`get_prompt()`), renders `{{variables}}`, calls `bedrock.converse()`
- `get_prompt_template()` — `bedrock_agent.get_prompt(promptIdentifier, promptVersion)` returns template text
- `render_template()` — String replacement of `{{variable}}` placeholders
- `save_analysis()` — Writes to `call_analysis/{alert_id}__{filename}.json`

**Idempotency:** `head_object` on output key — skips if already exists.

**Prompt variables injected:** `transcription` (JSON string), `total_duration` (MM:SS), `communication_quality` (JSON or null), `translation_en` (English segments for regional calls, or null), `language_code` (or null)

**Bedrock config:** `temperature=0`, `maxTokens=16384`, `read_timeout=90s`

**Error handling:** JSON parse failure stores `raw_response` + `parse_error: true` flag in output (does not crash).

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `INPUT_PREFIX`, `OUTPUT_PREFIX`, `PROMPT_ARN`, `PROMPT_VERSION`, `MAX_RETRIES`

**IAM required:** `s3:GetObject` on `transcriptions/*`, `s3:GetObject/PutObject` on `call_analysis/*`, `bedrock:Converse`, `bedrock:GetPrompt`

---

### L6 — compliance-check-fraud-analysis
**File:** `lambdas/compliance-check-fraud-analysis/lambda_function.py`

**Trigger:** EventBridge rule on S3 Object Created in `transcriptions/` prefix (runs in parallel with L5).

**Purpose:** Compliance audit. Calls Claude with compliance prompt, then **overwrites Claude's score** with an exact weighted formula computed in Python.

**Key functions:**
- `lambda_handler()` — Handles both S3 event format and EventBridge event format
- `process_file()` — Reads transcription, calls `audit_call()`, computes score, saves
- `audit_call()` — Fetches compliance prompt, renders variables, calls `bedrock.converse()`
- `count_speakers()` — Counts unique `speaker` values across all transcript segments
- `compute_compliance_score()` — Weighted formula: `sum((category.score / category.total) × weight)` across 5 categories
- `compute_rating()` — Maps score to: Excellent (≥80), Good (51–79), Needs Improvement (≤50)
- `save_compliance()` — Writes to `compliance/{alert_id}__{filename}.json`

**Weighted scoring formula:**
```
overall_score = (
    (Opening.score / Opening.total)       × 0.15 +
    (Verification.score / Verification.total) × 0.25 +
    (Compliance.score / Compliance.total)  × 0.35 +
    (Professionalism.score / Professionalism.total) × 0.15 +
    (Closing.score / Closing.total)        × 0.10
) × 100, rounded to integer
```

Claude's `overall_score` field in the response is always overwritten by this exact computation.

**Prompt variables injected:** `transcription`, `total_duration`, `speaker_count`, `communication_quality`, `translation_en`, `language_code`

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `INPUT_PREFIX`, `OUTPUT_PREFIX`, `PROMPT_ARN`, `PROMPT_VERSION`, `MAX_RETRIES`

**IAM required:** `s3:GetObject` on `transcriptions/*`, `s3:GetObject/PutObject` on `compliance/*`, `bedrock:Converse`, `bedrock:GetPrompt`

---

### L7 — regional-analysis-fraud-analysis
**File:** `lambdas/regional-analysis-fraud-analysis/lambda_function.py`

**Trigger:** S3 ObjectCreated on `transcriptions_regional/` prefix with `.json` suffix.

**Purpose:** Fallback path only. Enhances native-script transcripts from L2 and produces English translation via Gemini text API (no audio upload needed).

**Key functions:**
- `lambda_handler()` — S3 event handler; skips non-regional language codes
- `process_file()` — Reads intermediate regional JSON, calls `enhance_and_translate()`
- `build_prompt()` — Constructs Gemini prompt with: language name/script, o_transcription segments, instructions for enhancement and translation
- `call_gemini()` — POST to `generateContent` text endpoint, 3 retries with 20s backoff
- `enhance_and_translate()` — Validates output segment count, merges enhanced transcript + translation into original data

**Skips:**
- Non-regional languages: logs `SKIP:NOT_REGIONAL`
- Missing `o_transcription` field: logs `SKIP:NO_O_TRANSCRIPTION`

**Language name mapping:** `mr-IN→Marathi (Devanagari)`, `ta-IN→Tamil (Tamil script)`, `te-IN→Telugu (Telugu script)`, `bn-IN→Bengali (Bengali script)`, `gu-IN→Gujarati (Gujarati script)`, `kn-IN→Kannada (Kannada script)`, `ml-IN→Malayalam (Malayalam script)`, `or-IN→Odia (Odia script)`, `pa-IN→Punjabi (Gurmukhi script)`

**Output:** Writes to `transcriptions/` (same file structure as L2b output), triggering L5 and L6.

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `INPUT_PREFIX`, `OUTPUT_PREFIX`, `GEMINI_API_KEY`, `GEMINI_REGIONAL_MODEL`

**IAM required:** `s3:GetObject` on `transcriptions_regional/*`, `s3:GetObject/PutObject` on `transcriptions/*`

---

### L8 — generate-presigned-url-fraud-analysis
**File:** `lambdas/generate-presigned-url-fraud-analysis/lambda_function.py`

**Trigger:** API Gateway GET `/presigned-url?alert_id=X&filename=Y`

**Purpose:** Generates a time-limited presigned S3 PUT URL for direct client uploads, bypassing API Gateway's 6 MB payload limit. Supports files up to 5 GB.

**Key functions:**
- `lambda_handler()` — Validates params, checks duplicate, generates URL
- `is_duplicate()` — Prefix search on `audio/{alert_id}__`
- `generate_presigned_url()` — `s3.generate_presigned_url("put_object", ...)` with ContentType + ExpiresIn

**Validation:**
- `alert_id`: regex `^[a-zA-Z0-9_-]+$`
- `filename`: no path traversal, supported extension
- Filename sanitization: `+`, `#`, `%` replaced with `-` (prevents S3 event encoding issues)

**URL expiry:** Defaults to 900s (15 min), capped at 3600s (1 hr), from `URL_EXPIRY` env var.

**Content type mapping:** `.mp3→audio/mpeg`, `.wav→audio/wav`, `.mp4/.m4a→audio/mp4`, `.flac→audio/flac`

**Environment variables:** `AWS_REGION`, `S3_BUCKET`, `S3_INPUT_PREFIX`, `URL_EXPIRY`

**IAM required:** `s3:PutObject` on `audio/*`, `s3:ListBucket`

---

### L9 — get-full-fraud-analysis
**File:** `lambdas/get-full-fraud-analysis/lambda_function.py`

**Trigger:** API Gateway GET `/full/{alert_id}`

**Purpose:** Unified result endpoint. Reads from all 4 S3 sources and merges into one response. Metadata, analysis, and compliance are optional — returns `null` if not yet available.

**Key functions:**
- `lambda_handler()` — Validates alert_id, calls `get_full()`
- `get_full()` — Reads transcription (required), metadata, analysis, compliance; merges
- `find_file_by_alert_id()` — Prefix search helper
- `read_s3_json()` — Fetches and parses S3 JSON object

**Merged response fields:**
- From transcription: `alert_id`, `file_name`, `total_duration`, `speaker_count`, `segment_count`, `communication_quality`, `transcription` (strips `o_transcription`, `translation_en`, `language_code`)
- From metadata: `call_type`, `call_time`, `call_id`, `customer_id`, `account_number`, `customer_mobile`, `analyst_id`, `disposition_code`, `recording_file`, `account_holder_name`
- From analysis: `analysis` (nested object or null)
- From compliance: `compliance` (nested object or null)
- Computed: `audio_url` (constructed S3 URL)

**Environment variables:** `REGION`, `S3_BUCKET`, `METADATA_PREFIX`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`, `COMPLIANCE_PREFIX`, `AUDIO_PREFIX`

---

### L10 — get-list-fraud-analysis
**File:** `lambdas/get-list-fraud-analysis/lambda_function.py`

**Trigger:** API Gateway GET `/list` and GET `/summary`

**Purpose:** Paginated case list with filtering and search; aggregate summary statistics.

**Key functions:**
- `lambda_handler()` — Routes to `handle_list()` or `handle_summary()`
- `load_all_cases()` — Scans `transcriptions/` prefix (paginated S3 list), builds case objects for each alert_id
- `build_case()` — For each alert_id: reads transcription + analysis + compliance + metadata, extracts summary fields
- `handle_list()` — Applies filters (call_direction, risk_level, search), paginates by page/page_size
- `handle_summary()` — Aggregates counts by risk_level and call_direction, computes avg scores

**GET /list query parameters:**
- `page` (default: 1)
- `page_size` (10, 25, 50, 100 — default: 25)
- `call_direction` (inbound / outbound)
- `risk_level` (LOW / MEDIUM / HIGH / CRITICAL)
- `search` (text search across alert_id, customer name, analyst name)

**GET /summary response:** `total_cases`, `by_risk_level`, `by_call_direction`, `avg_risk_score`, `avg_compliance_score`

**Case summary fields returned in /list:** `alert_id`, `call_direction`, `call_time`, `account_holder_name`, `total_duration`, `risk_score`, `risk_level`, `customer_name`, `transaction_amount`, `transaction_channel`, `analyst_name`, `sentiment_classification`, `languages_detected`, `red_flags_count`, `compliance_score`, `customer_stress`, `background_voices`, `suspicious_audio_risk`

**Environment variables:** `REGION`, `S3_BUCKET`, `METADATA_PREFIX`, `TRANSCRIPTIONS_PREFIX`, `ANALYSIS_PREFIX`, `COMPLIANCE_PREFIX`

---

## API Reference

### Upload API
Base URL: `https://abcde12345.execute-api.ap-south-1.amazonaws.com/prod`
Auth: `x-api-key: <UPLOAD_API_KEY>`

#### POST /upload — Direct audio upload
```json
{
  "alert_id": "ALERT-001",
  "audio_url": "https://example.com/recording.mp3",
  "call_type": "inbound",
  "call_time": "2026-01-27T10:30:00",
  "customer_id": "CUST-123"
}
```
Or with base64:
```json
{
  "alert_id": "ALERT-001",
  "audio_data": "<base64>",
  "filename": "recording.mp3"
}
```
Supports all metadata fields inline. Returns `200 {"success": true, "alert_id": "..."}`.

#### GET /presigned-url — Large file upload
```
GET /presigned-url?alert_id=ALERT-001&filename=recording.mp3
```
Response:
```json
{
  "success": true,
  "presigned_url": "https://cn-fraud-analysis.s3.ap-south-1.amazonaws.com/audio/...",
  "s3_key": "audio/ALERT-001__recording.mp3",
  "content_type": "audio/mpeg",
  "expires_in": 900,
  "alert_id": "ALERT-001"
}
```
Then: `PUT <presigned_url>` with `Content-Type: audio/mpeg` and raw audio bytes.

#### POST /metadata/{alert_id} — Metadata after presigned upload
Audio must already exist in S3. Accepts any subset of:
```json
{
  "call_type": "inbound",
  "call_time": "2026-01-27T10:30:00",
  "call_id": "CID-001",
  "customer_id": "CUST-123",
  "account_number": "XXXX4321",
  "customer_mobile": "XXXXXX5678",
  "analyst_id": "EMP-456",
  "disposition_code": "FRAUD_CONFIRMED",
  "recording_file": "recording.mp3",
  "account_holder_name": "John Doe"
}
```

---

### Results API
Base URL: `https://abcde12345.execute-api.ap-south-1.amazonaws.com/prod`
Auth: `x-api-key: <RESULTS_API_KEY>`

#### GET /results/{alert_id}
Returns enhanced transcript + audio URL. Strips: `o_transcription`, `translation_en`, `language_code`.

#### GET /analysis/{alert_id}
Returns fraud analysis JSON (voice analytics, behavioral analysis, red flags, risk score, customer details, resolution).

#### GET /compliance/{alert_id}
Returns compliance audit JSON (10 findings, category scores, overall score, analyst rating).

#### GET /full/{alert_id}
Unified merge of metadata + transcription + analysis + compliance.

#### GET /list
Paginated case list. Query params: `page`, `page_size` (10/25/50/100), `call_direction`, `risk_level`, `search`.

#### GET /summary
Aggregate stats: totals by risk level and call direction, average scores.

---

## Language Support & Routing

### Primary Path (L2b — Gemini/Sarvam)

| Language | Code | Calls Made | Output |
|----------|------|-----------|--------|
| English (India) | en-IN | Call 1 (signals) + Call 2 (transcription) | `transcriptions/` |
| Hindi | hi-IN | Call 1 + Call 2 | `transcriptions/` |
| Marathi | mr-IN | Call 1 + Call 2 + Call 3 (translation) | `transcriptions/` |
| Tamil | ta-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Telugu | te-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Bengali | bn-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Gujarati | gu-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Kannada | kn-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Malayalam | ml-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Odia | or-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |
| Punjabi | pa-IN | Call 1 + Call 2 + Call 3 | `transcriptions/` |

### Fallback Path (L1 → L2 → L7 — AWS Transcribe)

| Language | Code | Path |
|----------|------|------|
| English, Hindi | en-IN, hi-IN | L1 → Transcribe → L2 → Claude enhance → `transcriptions/` |
| Regional (9 langs) | mr-IN…pa-IN | L1 → Transcribe → L2 → `transcriptions_regional/` → L7 → Gemini enhance+translate → `transcriptions/` |

### What L5 and L6 Receive

All transcriptions files arriving at `transcriptions/` follow a consistent JSON schema regardless of language:

```json
{
  "alert_id": "...",
  "file_name": "...",
  "total_duration": "MM:SS",
  "speaker_count": N,
  "segment_count": N,
  "language_code": "en-IN",
  "communication_quality": { ... } | null,
  "transcription": [ {"speaker": "...", "text": "...", "start_time": "...", "end_time": "...", "audio_flag": "..."} ],
  "translation_en": [ ... ] | null,
  "o_transcription": { ... }
}
```

- `translation_en`: Present for regional calls (9 languages). L5 and L6 use this for analysis instead of the native-script `transcription`.
- `language_code`: Used by L5/L6 to populate `language_analysis` output (detected language metadata), not to inspect the translated text.
- Both `translation_en` and `language_code` are stripped from all API responses (internal only).

---

## Prompts & AI Models

### Claude — Fraud Analysis Prompt (L5)
**Bedrock ID:** `K783CCACNI` | **File:** `config/prompts/fraud-analysis-prompt.json`

Analyzes fraud investigation calls for:
- **Voice analytics:** Talk time ratios, sentiment timeline (per-segment emotion with reason), overall sentiment classification, language detection and code-switching patterns
- **Behavioral analysis:** Agent behavior assessment, customer intent classification, escalation risk, cooperation level, deception indicators, tone change narrative
- **Red flags:** Categorized by fraud type (Card Cloning, UPI Fraud, Account Takeover, Vishing, Tech Support Scam, Mule Account, Impossible Travel, etc.)
- **Customer details:** Name, phone, account segment, account number (masked)
- **Transaction details:** Amount, channel, date/time, beneficiary
- **Risk assessment:** `risk_score` (0–100), `risk_level` (LOW/MEDIUM/HIGH/CRITICAL)
- **Resolution:** Reference number, action taken, recovery amount/status, case handler

**Risk score thresholds:**

| Score | Level | When to Use |
|-------|-------|-------------|
| 0–25 | LOW | Customer confirms transaction legitimate; clean outbound verification with no fraud indicators |
| 26–50 | MEDIUM | Suspicious but unresolved — fraud cannot be confirmed or ruled out; minor inconsistencies, amount under Rs. 25,000 |
| 51–75 | HIGH | Confirmed genuine fraud victim with loss under Rs. 1 lakh; friendly fraud with strong deception indicators; suspected ATO under Rs. 1 lakh |
| 76–100 | CRITICAL | Confirmed fraud loss over Rs. 1 lakh; mule accounts (pass-through > Rs. 1 lakh regardless of culpability); organised multi-victim fraud patterns |

For regional calls: receives `translation_en` (English segments) and uses it for all reasoning. `language_analysis` is populated from `language_code` field, not from inspecting the translated text.

For routine verification calls where fraud is ruled out: scores LOW (0–25), no red flags.

### Claude — Compliance Prompt (L6)
**Bedrock ID:** `I5KDHUTF94` | **File:** `config/prompts/compliance-prompt.json`

Audits calls for analyst compliance and quality. Produces exactly 10 findings ordered across 5 categories:

| Category | Weight | What it checks |
|----------|--------|---------------|
| Opening | 15% | Greeting, identification, purpose statement |
| Verification | 25% | Identity verification steps, security questions |
| Compliance | 35% | Regulatory adherence, data handling, investigation integrity |
| Professionalism | 15% | Language, empathy, tone (adapts to call type) |
| Closing | 10% | Summary, next steps, proper sign-off |

Each finding has: `id`, `category`, `severity` (Critical/Warning/Positive), `agentOnly`, `compliant` (bool), `description`, `reasoning`.

**Analyst rating thresholds (derived from `overall_score`):**

| Score | Rating |
|-------|--------|
| 0–50 | Needs Improvement |
| 51–79 | Good |
| 80–100 | Excellent |

Finding severity rules:
- Critical + non-compliant = reduces score
- Warning + non-compliant = reduces score
- Positive severity = does not reduce score (best practice acknowledgement)
- Conditional checks adapt based on `call_type` (fraud_victim / suspect_investigation / verification_call / unclear)

**Score is always recomputed in L6 code** — Claude's arithmetic is never trusted.

### Claude — Enhance Transcript Prompt (L2 fallback path)
**Bedrock ID:** `OVCBH9J98F` | **File:** `config/prompts/enhance-transcript-prompt.json`

Takes raw AWS Transcribe output and:
- Fixes transcription errors using conversation context
- **Preserves original language script** (Devanagari, Tamil, Telugu, Bengali stay native — never romanized)
- Refines generic speaker labels to roles: analyst, customer, grandson, coach, background_voice, unknown, etc.
- Masks PII: account numbers (XXXX + last 4 digits), mobile numbers (XXXXXX + last 4 digits), CIF IDs
- Annotates segments with `audio_flag` where Gemini detected suspicious audio AND transcript supports it
- Preserves exact segment count and timestamps (no merging or splitting)

Gemini audio signals are hints only — Claude only acts on them if the transcript also supports the observation.

### Gemini Prompts (L2b — inline in lambda_function.py)
Three prompts are defined as functions inside L2b. They are extracted by `mlflow/scripts/seed_prompts.py` via AST parsing for MLflow registration.

- **Audio signals prompt** (`get_communication_quality()`): Analyzes raw audio for callClarity, interruptionCount, backgroundVoices, responseLatencyRisk, suspiciousAudioRisk, customerStress, plus language_detected object.
- **Transcription prompt** (`build_transcription_prompt()`): Transcribes audio with speaker labels, PII masking, audio flag annotations. Includes language detection task if Call 1 failed. Output: JSON array of segments.
- **Translation prompt** (`build_translation_prompt()`): Text-only. Translates native-script segments to English segment-by-segment. Must preserve segment count, timestamps, speaker labels, audio flags. Must not include any native script in output.

### Model Reference

| Model | Used in | Purpose |
|-------|---------|---------|
| `global.anthropic.claude-sonnet-4-5-20250929-v1:0` | L2, L5, L6 | Transcript enhancement, fraud analysis, compliance audit |
| `gemini-2.5-flash` (GEMINI_MODEL / GEMINI_SIGNALS_MODEL) | L2, L2b | Audio signals, transcription, translation |
| `gemini-2.5-pro` (GEMINI_FALLBACK_MODEL) | L2b | Last retry fallback for transcription |
| `gemini-2.5-flash` (GEMINI_REGIONAL_MODEL) | L7 | Regional enhancement + translation (fallback path) |
| `saaras:v3` (SARVAM_STT_MODEL) | L2b | Code-mixed Hinglish transcription (production default) |
| `saarika:v2.5` | L2b | Pure-language transcription (lower latency alternative) |

---

## Output Schemas

JSON structures written to S3 by L5 and L6. These are what the Results API returns (minus stripped fields).

### L5 — call_analysis/ (Fraud Analysis Output)

Saved to `call_analysis/{alert_id}__{filename}.json`.

```json
{
  "voice_analytics": {
    "talk_time": {
      "agent_seconds": 159,
      "agent_percentage": 54.3,
      "customer_seconds": 134,
      "customer_percentage": 45.7,
      "silence_percentage": "~12.4%"
    },
    "language_analysis": {
      "languages_detected": ["Hindi", "English"],
      "primary_language": "Hindi",
      "agent_language": "Hindi",
      "customer_language": "Hindi",
      "code_switching": true
    },
    "sentiment_timeline": [
      {
        "timestamp": "00:20",
        "emotion": "Nervous",
        "reason": "Customer said they didn't recognise the transaction"
      }
    ],
    "sentiment_classification": "Negative",
    "behavioral_analysis": {
      "agent_behavior": "Professional",
      "customer_intent": "Genuine",
      "escalation_risk": "Low",
      "cooperation_level": "High",
      "deception_indicators": [],
      "tone_change_narrative": "string — 2–3 sentences on how both speakers' tones evolved"
    },
    "red_flags": ["string — specific fraud indicator grounded in transcript"]
  },
  "overview": {
    "customer_details": {
      "name": "string | null",
      "phone": "XXXXXX5678 | null",
      "segment": "Salaried | Senior / Retired | Business Owner | IT Professional | Student | Homemaker | NRI | null",
      "account": "XXXX9012 | null"
    },
    "transaction_details": {
      "amount": "Rs. 50,000 | null",
      "channel": "UPI | NEFT | RTGS | IMPS | ATM | Debit Card | Credit Card | Net Banking | Mobile Banking | QR Code | null",
      "date_time": "string | null",
      "beneficiary": "string | null"
    },
    "call_summary": "string — 2–4 sentence factual summary",
    "risk_assessment": {
      "risk_score": 75,
      "risk_level": "HIGH"
    }
  },
  "resolution": {
    "reference_number": "string | null",
    "action_taken": "string | null",
    "recovery_amount": "string | null",
    "recovery_status": "string | null",
    "case_handler": {
      "analyst_name": "string | null",
      "analyst_role": "string | null"
    }
  }
}
```

`agent_behavior` labels: `Empathetic` `Directive` `Pushy` `Dismissive` `Professional` `Rushed` `Thorough` `Scripted`

`customer_intent` labels: `Genuine` `Suspicious` `Evasive` `Confused` `Cooperative` `Hostile` `Coached`

`sentiment_classification` values: `Positive` `Negative` `Neutral` `Mixed`

---

### L6 — compliance/ (Compliance Audit Output)

Saved to `compliance/{alert_id}__{filename}.json`. `overall_score` is always computed by L6 code — Claude's value is overwritten.

```json
{
  "call_type": "fraud_victim | suspect_investigation | verification_call | unclear",
  "call_type_reasoning": "string — brief explanation",
  "overall_score": 68,
  "findings": [
    {
      "id": "finding-1",
      "category": "Opening | Verification | Compliance | Professionalism | Closing",
      "severity": "Critical | Warning | Positive",
      "agentOnly": true,
      "compliant": true,
      "description": "string — what compliance check was evaluated",
      "reasoning": "string — evidence from transcript, direct quotes where possible"
    }
  ],
  "scores": {
    "byCategory": {
      "Opening":        {"score": 1, "total": 2, "percentage": 50.0},
      "Verification":   {"score": 2, "total": 2, "percentage": 100.0},
      "Compliance":     {"score": 3, "total": 3, "percentage": 100.0},
      "Professionalism":{"score": 2, "total": 2, "percentage": 100.0},
      "Closing":        {"score": 1, "total": 1, "percentage": 100.0}
    }
  },
  "red_flags": [
    {
      "type": "suicide_mention | customer_abuse | agent_abuse | sensitive_data_leak | third_party_disclosure | investigation_tipped_off | incorrect_advice",
      "description": "string"
    }
  ],
  "analyst_performance": {
    "analyst_name": "string | null",
    "rating": "Needs Improvement | Good | Excellent",
    "performance_note": "string — 2–3 sentences on strengths and gaps"
  }
}
```

Always exactly 10 findings (finding-1 through finding-10), ordered: Opening (2) → Verification (2) → Compliance (3) → Professionalism (2) → Closing (1). Positive-severity findings (finding-8 professionalism, finding-9 empathy) always count as compliant for scoring regardless of the `compliant` field value.

---

## Scripts Reference

All scripts are in `scripts/`. AWS config (account ID, bucket, region, API keys, prompt ARNs) is hardcoded in `scripts/deploy.py` in the `CONFIG` dict — read this file to find current production values.

### Deployment Scripts

**`deploy.py`** — Master deployment. Interactive menu with steps 0–7:
- Step 0: Create IAM roles + apply policies
- Step 1: Deploy all Lambda functions
- Step 2: Configure S3 event notifications
- Step 3: Configure EventBridge rules
- Step 4: Deploy API Gateway endpoints
- Step 5: Update Lambda environment variables
- Step 6: Deploy Bedrock prompts
- Step 7: Run smoke tests

**`deploy_prompts.py`** — Registers or updates all 6 prompts in Bedrock Prompt Management (3 Claude prompts + 3 Gemini prompts). Safe to run repeatedly — creates new versions, does not delete existing.

**Individual Lambda deploy scripts** (`deploy_l2b.py`, `deploy_l7.py`, `deploy_lambda9.py`, `deploy_lambda10.py`, `deploy_compliance_check.py`, `deploy_get_results_compliance.py`, `deploy_metadata_endpoint.py`, `deploy_presigned_url.py`) — Deploy a single Lambda without touching the rest of the stack.

### Update Scripts

**`update_lambdas.py`** — Re-zips Lambda source and calls `update_function_code`. Interactive menu to select which Lambda(s) to update. Does not change env vars or triggers.

**`update_l2_config.py`** — Updates environment variables for L2 and L2b. Use this to switch `TRANSCRIPTION_MODEL` between `sarvam` and `gemini`, or update API keys and model names.

**`update_iam_policies.py`** — Re-reads `config/iam/lambda{N}-permissions.json` and applies to all Lambda roles.

**`update_triggers.py`** — Re-registers S3 event notifications (from `config/events/s3-notification.json`) and EventBridge rules (from `config/events/event-pattern*.json`).

### Data Scripts

**`batch_upload.py`** — Bulk uploader. Scans `data/recordings/` for audio files, matches metadata by filename stem from `data/metadata/`, gets presigned URL from L8, uploads audio, submits metadata. Batches 3 files every 15 minutes to avoid Lambda throttling. Interactive file selection.

**`download_s3.py`** — Interactive S3 data manager. Menu: download by prefix, by filename pattern, or by alert_id (downloads all files across all prefixes for that ID). Also supports delete by alert_id (removes from audio/, transcriptions/, call_analysis/, compliance/).

**`track_file_lifecycle.py`** — Traces a specific audio file through all pipeline stages by querying CloudWatch Logs for each Lambda. Shows timestamps, statuses, and errors per stage.

**`test_upload.py`** — Interactively selects audio files from `data/recordings/` and submits to POST /upload for integration testing.

**`test_presigned_upload.py`** — End-to-end test of the presigned URL flow: GET presigned-url → PUT audio to S3 → POST metadata.

### Monitoring Scripts

**`logs.py`** — Queries CloudWatch Logs for any Lambda (L1–L10). Shows recent log events with timestamps.

**`tail.py`** — Real-time CloudWatch log tail for any Lambda. Polls every few seconds.

**`clear_logs.py`** — Deletes all log events from CloudWatch Log Groups for specified Lambdas.

---

## Evals & LLM Judge

Evaluation suites for all AI prompts used in the pipeline. Each suite tests a specific prompt in isolation against ground truth test cases.

### How Evals Work

```
run_eval.py --version N (or uses 'production' alias)
    ↓
Load prompt from MLflow registered model
    ↓
For each test case in test_cases.json:
    Render prompt with test case input
    Call model (Claude Bedrock or Gemini)
    Score output against expected ground truth
    Run LLM judge (if GEMINI_API_KEY set)
    Log metrics + artifacts to MLflow
    ↓
Print pass/fail summary
```

### fraud-analysis eval (`evals/fraud-analysis/`)
Tests the L5 fraud analysis prompt with pre-labeled transcript test cases.

**Hard checks (must pass):**
- `valid_json` — Response parses as valid JSON
- `risk_level_correct` — risk_level matches expected (exact)
- `customer_intent_correct` — customer_intent classification matches
- `red_flags_present` — All expected red flag types are present

**Soft checks (logged, not blocking):**
- `risk_score_in_range` — Within ±15 of expected score
- `key_red_flag_keywords` — Expected keywords found in red flag descriptions

**LLM judge metrics (Gemini grades 0–10):** `red_flags_specificity`, `risk_justification`, `intent_grounding`, `overall_coherence`

### fraud-compliance eval (`evals/fraud-compliance/`)
Tests the L6 compliance prompt with pre-labeled call transcripts.

**Hard checks:**
- `valid_json`
- `call_type_correct` — Detected call type matches expected
- `findings_count_correct` — Must produce exactly 10 findings

**Soft checks:**
- `overall_score_in_range` — Within ±10 of expected (note: L6 recomputes anyway)
- `critical_findings_pattern` — Critical findings have correct compliant status

**LLM judge metrics (Gemini grades 0–10):** `finding_reasoning_quality`, `red_flags_relevance`, `analyst_performance_fairness`, `overall_coherence`

### gemini-audio-signals eval (`evals/gemini-audio-signals/`)
Tests L2b Call 1 audio signal extraction against real audio files.

**Hard checks (exact match):** `backgroundVoices`, `suspiciousAudioRisk`, `responseLatencyRisk`, `callClarity`

**Soft checks:** `customerStress`, `language_detected.primary_language`, `code_switching`, `within_one_level` (tolerance of ±1 on ordinal risk scales)

Requires audio files referenced in test_cases.json to exist in `data/audio/`.

### gemini-transcription eval (`evals/gemini-transcription/`)
Tests L2b Call 2 transcription against real audio files. Does not exact-match transcript text (wording varies); validates structure and key properties.

**Hard checks:**
- `valid_json`
- `segment_count_close` — Within ±30% of expected (minimum tolerance ±3 segments)
- `speakers_valid` — All speakers are in expected allowed set
- `language_code_correct` — Detected language matches expected
- `pii_not_exposed` — No unmasked 10–12 digit number strings in output
- `audio_flag_present` — If `suspiciousAudioRisk` is high/medium, at least one segment must have `audio_flag`

**Soft checks:** `segment_count_exact`, `expected_speakers_found`

### gemini-translation eval (`evals/gemini-translation/`)
Tests L2b Call 3 / L7 translation with native-script input segments.

**Hard checks:**
- `segment_count_exact` — Output must have identical segment count to input
- `speakers_preserved` — Speaker labels unchanged
- `timestamps_preserved` — start_time/end_time unchanged
- `no_native_script` — No Devanagari, Tamil, Telugu, Bengali, etc. Unicode in English output
- `numbers_preserved` — Numeric values identical between input and output
- `audio_flags_preserved` — audio_flag values unchanged

**Soft checks:** `spot_check_phrases` — distinctive English terms expected in translations

### LLM Judge (`evals/shared/llm_judge.py`)
Shared utility for qualitative scoring of model outputs. Used by fraud-analysis and fraud-compliance evals.

**Functions:**
- `call_gemini_judge(prompt_text, api_key, model)` — Calls Gemini generateContent, strips markdown fences, parses JSON
- `judge_compliance_output(transcript_str, actual, expected, api_key)` — Scores compliance output on 4 metrics
- `judge_fraud_analysis_output(transcript_str, actual, expected, api_key)` — Scores fraud analysis on 4 metrics

Returns `{metric_name: {score: 0-10, justification: "..."}}}` or `None` on error (non-blocking).

---

## MLflow Prompt Registry

MLflow is used as a prompt version management system. Prompts are stored in MLflow, versioned, and the `production` alias points to the active version.

### Starting MLflow
```bash
cd mlflow
docker-compose up -d
```
Access UI at `http://localhost:5000`. PostgreSQL runs on port 5433.

### Seeding Prompts (`mlflow/scripts/seed_prompts.py`)

Interactive menu:
1. **List prompts** — Show all registered models and their versions
2. **Register all** — First-time setup: register all 6 prompts from source
3. **Register single** — Register one prompt by name
4. **Update prompt** — Create new version from current source, optionally promote to `production`
5. **Update model config** — Change model name or inference params
6. **Set alias** — Move `production` alias to a specific version

**Source extraction:**
- Claude prompts: Parsed from `config/prompts/{name}-prompt.json` via `extract_bedrock_prompt()`
- Gemini prompts: Extracted from L2b `lambda_function.py` via AST parsing (`extract_gemini_prompts()`) — reads the 3 prompt-building functions directly from source

### Registered Prompt Names
- `fraud-analysis` — Claude fraud analysis (L5)
- `fraud-compliance` — Claude compliance audit (L6)
- `enhance-transcript` — Claude transcript enhancement (L2 fallback)
- `gemini-audio-signals` — Gemini audio quality signals (L2b Call 1)
- `gemini-transcription` — Gemini/Sarvam transcription (L2b Call 2)
- `gemini-translation` — Gemini/Sarvam translation (L2b Call 3)

---

## Configuration & IAM

### IAM Structure

Each Lambda has a dedicated execution role with least-privilege permissions. Two files per Lambda in `config/iam/`:

- `config/iam/trust-policy.json` — Shared trust policy allowing `lambda.amazonaws.com` to assume the role
- `config/iam/lambda{N}-permissions.json` — Lambda-specific actions and resource ARNs

Summary of per-Lambda IAM:

| Lambda | Key Permissions |
|--------|----------------|
| L1 | `transcribe:StartTranscriptionJob`, `s3:GetObject` on `audio/*` |
| L2 | `s3:GetObject/PutObject/PutObjectTagging` on `audio/*`, `transcriptions/*`, `transcriptions_regional/*`; `bedrock:Converse/GetPrompt` |
| L2b | `s3:GetObject/PutObject` on `audio/*`, `transcriptions/*`; `lambda:InvokeFunction` on L1 |
| L3 | `s3:PutObject` on `audio/*`, `metadata/*`; `s3:ListBucket` |
| L4 | `s3:GetObject/ListBucket` on `transcriptions/*`, `call_analysis/*`, `compliance/*` |
| L5 | `s3:GetObject` on `transcriptions/*`; `s3:PutObject` on `call_analysis/*`; `bedrock:Converse/GetPrompt` |
| L6 | `s3:GetObject` on `transcriptions/*`; `s3:PutObject` on `compliance/*`; `bedrock:Converse/GetPrompt` |
| L7 | `s3:GetObject` on `transcriptions_regional/*`; `s3:PutObject` on `transcriptions/*` |
| L8 | `s3:PutObject` on `audio/*` (for presigned URL scope); `s3:ListBucket` |
| L9 | `s3:GetObject/ListBucket` on all result prefixes + `metadata/*` |
| L10 | Same as L9 |

### Event Configuration

**S3 Notifications** (`config/events/s3-notification.json`):
```
audio/          → L2b (ObjectCreated)
transcriptions/ → L5  (ObjectCreated, .json suffix)
transcriptions_regional/ → L7 (ObjectCreated, .json suffix)
```

**EventBridge Rules:**
- `config/events/event-pattern.json` — AWS Transcribe job completed/failed → L2
- `config/events/event-pattern-compliance.json` — S3 Object Created on `transcriptions/` → L6

Note: L5 is triggered by S3 notification; L6 is triggered by EventBridge (both fire when `transcriptions/` is written). L6 handles both event formats in its handler.

---

## AWS Infrastructure

| Resource | Value |
|----------|-------|
| Region | ap-south-1 |
| S3 Bucket | cn-fraud-analysis (public read for audio URLs) |
| Upload API ID | klmno13579 |
| Results API ID | b8rmuu37w2 |
| Lambda Runtime | Python 3.11 |
| Bedrock Cross-Region Profile | global.* prefix on model IDs |
| Bedrock `enhance-transcript` Prompt ID | OVCBH9J98F |
| Bedrock `fraud-analysis` Prompt ID | K783CCACNI |
| Bedrock `fraud-compliance` Prompt ID | I5KDHUTF94 |

### S3 Bucket Layout

```
cn-fraud-analysis/
├── audio/                   # Input: {alert_id}__{filename}.mp3
├── metadata/                # CRM data: {alert_id}__meta.json
│                            # Fields: call_type, call_time, call_id, customer_id,
│                            #         account_number, customer_mobile, analyst_id,
│                            #         disposition_code, recording_file, account_holder_name
├── transcriptions/          # Final transcripts (all languages) → triggers L5 + L6
├── transcriptions_regional/ # Intermediate: regional fallback path (L2 → L7 only)
├── call_analysis/           # Fraud analysis output: {alert_id}__*.json
└── compliance/              # Compliance audit output: {alert_id}__*.json
```

Audio files have S3 object tags set by processing Lambdas:
- `transcribed=true` — set by L2 after fallback path processing
- `gemini_transcribed=true` — set by L2b after primary path processing

These tags are used for idempotency checks.

---

## Deployment Guide

### Prerequisites
- AWS CLI configured with credentials for account `123456789012`, region `ap-south-1`
- Python 3.11+
- Docker (for MLflow local server)

### Full Deployment (First Time)
```bash
python scripts/deploy.py
```
Select `a` for full deployment or run steps 0–7 individually.

### Deploy a Single Lambda (After Code Changes)
```bash
python scripts/update_lambdas.py
# Select Lambda(s) from interactive menu
```

### Update Transcription Backend
```bash
python scripts/update_l2_config.py
# Change TRANSCRIPTION_MODEL to 'sarvam' or 'gemini'
```

### Deploy Prompts Only
```bash
python scripts/deploy_prompts.py
```

### Start MLflow
```bash
cd mlflow && docker-compose up -d
# UI: http://localhost:5000
```

### Seed Prompts into MLflow
```bash
python mlflow/scripts/seed_prompts.py
# Select option 2 (register all) for first-time setup
```

### Run Tests
```bash
pytest tests/
```

### Run an Eval
```bash
cd evals/fraud-analysis
python run_eval.py
# Or: python run_eval.py --version 3
```

---

## Data Directory

All paths under `data/` are gitignored — never committed (contain PII and audio recordings).

```
data/
├── audio/              # Source audio files for upload testing
├── recordings/         # Audio files for batch_upload.py
├── metadata/           # CRM metadata JSONs matched to recordings by filename stem
├── aws_s3-download/    # S3 downloads from AWS Transcribe pipeline runs
│   ├── transcriptions/
│   ├── call_analysis/
│   └── compliance/
├── gemini_s3-download/ # S3 downloads from Gemini pipeline runs
│   ├── transcriptions/
│   ├── call_analysis/
│   └── compliance/
└── sarvam_s3-download/ # S3 downloads from Sarvam pipeline runs
    ├── transcriptions/
    ├── call_analysis/
    └── compliance/
```

---

## Key Design Decisions

**L2b as primary, L1/L2/L7 as fallback** — Gemini/Sarvam transcribes directly from audio in a single Lambda call, bypassing AWS Transcribe entirely for the happy path. Fallback is invoked via Lambda:Invoke, not via S3 re-trigger. L1/L2/L7 are never decommissioned — they handle quota failures, API outages, and audio that Gemini rejects.

**Sarvam for production transcription** — `saaras:v3` handles code-mixed Hindi-English (Hinglish) with higher accuracy than Gemini 2.5 Flash. Switch to Gemini by setting `TRANSCRIPTION_MODEL=gemini`. `saarika:v2.5` is available for pure-language calls where lower latency matters more than code-mix handling.

**Call 3 is a separate API call** — Translation is not combined with transcription to avoid MAX_TOKENS errors on long regional-language transcripts (Marathi, Tamil, etc. can be verbose).

**Gemini as listening aid, not judge** — Audio signals from Gemini (Call 1 / L2) tell Claude where to look in the transcript more carefully. They are never the sole basis for any fraud flag, red flag, or compliance finding. Claude infers everything from transcript evidence.

**L5 via S3 notification, L6 via EventBridge** — Both trigger on `transcriptions/` writes but use different mechanisms. L6 handles both event payload formats in its handler (S3 event format and EventBridge event format).

**Compliance score always recomputed in code** — Claude's `overall_score` is overwritten by L6 with an exact weighted formula. This prevents floating-point or rounding inconsistencies in Claude's arithmetic from affecting downstream scoring.

**`translation_en` and `language_code` are internal** — Stored in transcription files for L5/L6 to use, always stripped from API responses. `language_analysis` in L5/L6 output is derived from `language_code`, not from inspecting translated text.

**Original script preserved** — Devanagari, Tamil, Telugu, Bengali, Gujarati, Kannada, Malayalam, Odia, Gurmukhi stay in native script in the transcript. English translation is a parallel field. This ensures the transcript is auditable in the original language.

**urllib only in Lambdas** — No `requests` library dependency. All HTTP calls use Python's built-in `urllib.request` to keep Lambda deployment packages small and avoid dependency management.

**Bedrock read_timeout=90s** — Prevents silent Lambda timeouts on large/complex transcripts (Marathi, long calls). Connect timeout is 10s.

**Public S3 URLs for audio** — Audio files are publicly readable via `https://{bucket}.s3.{region}.amazonaws.com/audio/{key}`. No presigned read URLs, no expiration on audio access.

**alert_id from client** — The unique identifier for each case is provided by the calling application (CRM/case management system), not generated by the pipeline. Format: alphanumeric, hyphens, underscores.

---

## Environment Variables Reference

### Lambda 2b (gemini-transcription)

| Variable | Description | Example |
|----------|-------------|---------|
| `GEMINI_API_KEY` | Google Gemini API key | AIzaSy... |
| `GEMINI_MODEL` | Gemini model for Calls 2 & 3 | gemini-2.5-flash |
| `GEMINI_SIGNALS_MODEL` | Gemini model for Call 1 (audio signals) | gemini-2.5-flash |
| `GEMINI_FALLBACK_MODEL` | Optional model for final Gemini retry | gemini-2.5-pro |
| `TRANSCRIPTION_MODEL` | `sarvam` or `gemini` | sarvam |
| `SARVAM_API_KEY` | Sarvam AI API key | sk_... |
| `SARVAM_STT_MODEL` | Sarvam model name | saaras:v3 |
| `L1_FUNCTION_NAME` | Lambda 1 function name for fallback | start-transcription-fraud-analysis |
| `REGIONAL_LANGUAGE_CODES` | Comma-separated regional codes | mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN |
| `MAX_RETRIES` | API retry attempts | 3 |
| `S3_BUCKET` | S3 bucket name | cn-fraud-analysis |
| `S3_INPUT_PREFIX` | Audio prefix | audio/ |
| `OUTPUT_PREFIX` | Transcription output prefix | transcriptions/ |

### Lambda 2 (enhance-and-save — fallback)

| Variable | Description |
|----------|-------------|
| `ENHANCE_PROMPT_ARN` | Bedrock prompt ARN for enhance-transcript |
| `ENHANCE_PROMPT_VERSION` | Bedrock prompt version ID |
| `GEMINI_MODEL` | Gemini model for audio signals |
| `REGIONAL_LANGUAGE_CODES` | Regional codes to route to L7 |
| `REGIONAL_OUTPUT_PREFIX` | Output prefix for regional (transcriptions_regional/) |

### Lambda 5 & 6 (analysis + compliance)

| Variable | Description |
|----------|-------------|
| `PROMPT_ARN` | Bedrock prompt ARN (fraud-analysis or compliance) |
| `PROMPT_VERSION` | Bedrock prompt version ID |
| `INPUT_PREFIX` | transcriptions/ |
| `OUTPUT_PREFIX` | call_analysis/ or compliance/ |
| `MAX_RETRIES` | Bedrock retry attempts |

### Lambda 7 (regional-analysis)

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_REGIONAL_MODEL` | Gemini model for regional enhancement | 
| `INPUT_PREFIX` | transcriptions_regional/ |
| `OUTPUT_PREFIX` | transcriptions/ |

---

## Tests

Unit tests for the shared eval utilities. No integration tests — all external calls are mocked.

**Location:** `tests/`

| File | What it tests |
|------|--------------|
| `tests/evals/test_llm_judge.py` | 11 unit tests for `evals/shared/llm_judge.py` |
| `tests/conftest.py` | Adds `evals/` to `sys.path` so `from shared.llm_judge import ...` resolves |

**What `test_llm_judge.py` covers:**
- Successful Gemini API response → parsed judge scores returned
- Markdown code fence stripping from Gemini response before JSON parse
- JSON parse failure → `None` returned (non-blocking, does not crash eval)
- Missing metric fields → handled gracefully
- `judge_compliance_output()` and `judge_fraud_analysis_output()` both covered
- All Gemini calls mocked via `unittest.mock.patch` — no real API calls made

```bash
pytest tests/
```

---

## Documentation Reference

Supplementary documentation in `docs/`. These files provide historical context, operational guidance, and evaluation frameworks not in the main README.

| File | Contents |
|------|---------|
| `docs/bug_fixes.md` | BUG-001 through BUG-029+ — each entry has severity, status, root cause, fix, and date. Read this before debugging any known issue. |
| `docs/transcription-report.md` | Accuracy and quality comparison across AWS Transcribe, Gemini, and Sarvam transcription backends. Basis for the Sarvam production default. |
| `docs/transcription_evaluation_framework.md` | Rubric and methodology for evaluating transcription output quality. |
| `docs/superpowers/plans/` | Step-by-step implementation plans for features already built — useful for understanding how a feature was designed. |
| `docs/superpowers/specs/` | Technical specs: MLflow prompt registry design, compliance LLM-judge design. |
