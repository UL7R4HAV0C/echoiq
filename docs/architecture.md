# Architecture — EchoIQ

Canonical reference for the deployed pipeline. For per-endpoint request/response shape see `prompts-and-apis.md`. For acceptance criteria mapping see `problem-statement.md`.

## Topology

```
                       Client (Next.js static)
                                │
                  ┌─────────────┴──────────────┐
                  │                            │
                  ▼                            ▼
        API Gateway (upload)           API Gateway (results)
                  │                            │
                  ▼                            ▼
     EchoIQ_receive_and_upload       EchoIQ_get_results
     EchoIQ_presigned_url            EchoIQ_get_full
                  │                   EchoIQ_get_list
                  │  (audio PUT)
                  ▼
                S3: echoiq-demo-bucket/audio/
                  │
                  │ S3 ObjectCreated
                  ▼
     EchoIQ_gemini_transcription  ──►  transcriptions/<base>.json
                                           │
                 ┌─────────────────────────┴─────────────────────┐
                 │ S3 ObjectCreated                              │ EventBridge
                 ▼                                               ▼
     EchoIQ_voice_features (container)      EchoIQ_dialect_demographics
        ├── voice_features/<base>.json       └── dialect_demographics/<base>.json
        └── audio_cleaned/<base>.wav                     │
                 │                                       │
                 │ S3 ObjectCreated                      │ EventBridge
                 └───────────────┬───────────────────────┘
                                 ▼
                      EchoIQ_call_analysis
                                 │
                                 ▼
                      call_analysis/<base>.json
                                 │
                                 ▼
                   GET /full, /results, /analysis
```

**Fan-in / race handling:** voice_features and dialect_demographics run in parallel off the transcription write. call_analysis is triggered by writes to EITHER `voice_features/` (S3 direct) OR `dialect_demographics/` (EventBridge rule `EchoIQ_trigger_call_analysis_on_dialect`). Whichever finishes last fires call_analysis with all 3 inputs ready. First fire (if only one input is ready) logs `WAIT:MISSING` and exits cleanly.

## Lambdas

| Lambda | Trigger | Type | Purpose |
|---|---|---|---|
| `EchoIQ_receive_and_upload` | API GW | zip | POST /upload — alternate path, takes audio + metadata |
| `EchoIQ_presigned_url` | API GW | zip | GET /presigned-url — primary upload path |
| `EchoIQ_gemini_transcription` | S3 `audio/` | zip | 3 LLM calls: communication_quality + transcription + translation (regional only) |
| `EchoIQ_voice_features` | S3 `transcriptions/` | container | librosa 6-feature extraction per borrower turn + noise-reduced WAV |
| `EchoIQ_dialect_demographics` | EventBridge `transcriptions/` | zip | 2 LLM calls: Flash + Pro consensus on dialect + demographics |
| `EchoIQ_call_analysis` | S3 `voice_features/` + EventBridge `dialect_demographics/` | zip | Claude Opus 4.7 fusion: per-turn emotions + narrative + Lambda-side distress escalation |
| `EchoIQ_get_results` | API GW | zip | GET /results, /analysis |
| `EchoIQ_get_full` | API GW | zip | GET /full, /fusion/evaluation |
| `EchoIQ_get_list` | API GW | zip | GET /list, /summary |

## LLM provider chain (4-tier fallback, audio calls)

Gemini preview models throw 503s under load. Both Gemini LLM Lambdas implement the same tier chain:

```
1. Gemini preview     (2 attempts, 20s/40s backoff)
2. OpenAI primary     (2 attempts, 10s/20s backoff)
3. Gemini 2.5 stable  (1 attempt)
4. OpenAI stable      (1 attempt)
```

Per-call-site mapping:

| Call | Gemini primary | OpenAI | Gemini stable |
|---|---|---|---|
| communication_quality | `GEMINI_MODEL_FLASH` | `OPENAI_MODEL_AUDIO` | `GEMINI_MODEL_FLASH_STABLE` |
| transcription | `GEMINI_MODEL_FLASH` | `OPENAI_MODEL_AUDIO` | `GEMINI_MODEL_FLASH_STABLE` |
| translation (text-only) | `GEMINI_MODEL_FLASH_LITE` | `OPENAI_MODEL_TEXT` | *(skip — flash-lite already stable)* |
| dialect — Flash | `GEMINI_MODEL_FLASH` | `OPENAI_MODEL_AUDIO` | `GEMINI_MODEL_FLASH_STABLE` |
| dialect — Pro | `GEMINI_MODEL_PRO` | `OPENAI_MODEL_AUDIO` | `GEMINI_MODEL_PRO_STABLE` |

Implemented per-Lambda as `_call_llm(tiers, prompt, file_obj=..., local_path=..., audio_format=...)`. Tier list is a list of `(provider, model, attempts)` tuples. See `gemini-transcription-fraud-analysis/lambda_function.py` and `dialect-demographics/lambda_function.py`.

Log markers for debugging:
```
LLM_ERROR provider=<gemini|openai> model=<...> attempt=N/M error=<...>
LLM_TIER_EXHAUSTED provider=<...> model=<...>
LLM_FALLBACK from=<...> to=<...>
LLM_SUCCESS provider=<...> model=<...> attempt=N
```

## Bonus coverage (PS — distress escalation)

Real-time supervisor flag computed **Lambda-side** (not LLM) in `call_analysis`:

```python
for turn in turns:
    if turn.probabilities.Distress >= DISTRESS_THRESHOLD:   # env var, default 0.80
        turn.distress_flag = True
        # first crossing populates summary.supervisor_alert
summary.distress_escalation = <any turn crossed>
```

Confidence-trajectory bonus (demographic confidence rising turn-by-turn) is produced by Claude as `summary.demographic_confidence_trajectory` — exactly 5 checkpoints (turn 0, 25%, 50%, 75%, final), each carrying `low|medium|high` per dimension plus a short evidence note.

## S3 layout (`echoiq-demo-bucket`)

| Prefix | Writer | Reader |
|---|---|---|
| `audio/` | presigned-url upload | transcription |
| `audio_cleaned/` | voice_features | get_full, get_results |
| `transcriptions/` | transcription | voice_features, dialect_demographics, call_analysis, get_* |
| `voice_features/` | voice_features | call_analysis |
| `dialect_demographics/` | dialect_demographics | call_analysis |
| `call_analysis/` | call_analysis | get_full, get_results, get_list |
| `metadata/` | receive_and_upload | get_full, get_list |
| `fusion/` | offline notebook (Phase 3) | get_full (`/fusion/evaluation`) |

## Known open items

- **Turn-index mismatch**: `voice_features.per_turn_features[].turn_index` uses raw transcription segment indices (e.g. 0, 2, 4, 6, …) while Claude's `analysis.turns[].turn_index` uses 0..N-1 borrower-only indexing. Frontend / offline fusion need a join helper; cleanest fix is to normalize one to the other.
- **fusion/evaluation.json**: offline AUC artifact not yet produced — hard must-pass criterion for the demo.

## Out of scope

No auth, no multi-tenancy, no rate limiting, no DynamoDB, no queue workers. Everything is S3-event-driven Lambda + API Gateway GETs.
