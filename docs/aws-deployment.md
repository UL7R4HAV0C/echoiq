# AWS Deployment

Region: `ap-south-1` (Mumbai). Account: `123456789012`.

## Resources

- **Lambdas (10)** — `EchoIQ_*` prefix. 8 zip + 2 container (`voice_features`, partially `call_analysis` via container for future use). Includes `EchoIQ_text_analysis` (transcript-only path, invoked async by `receive_and_upload` on `POST /upload-transcription`).
- **API Gateways (2)** — `EchoIQ_upload_api` (presigned URL + metadata + transcript upload) and `EchoIQ_results_api` (GET endpoints).
- **S3 bucket** — `echoiq-demo-bucket` with 8 prefixes (`audio/`, `audio_cleaned/`, `transcriptions/`, `voice_features/`, `dialect_demographics/`, `call_analysis/`, `metadata/`, `fusion/`). EventBridge notifications enabled.
- **Frontend** — S3 bucket `echoiq-demo-bucket-frontend` + CloudFront distribution `EDISTID12345XX`. Live at `https://d1234567890abc.cloudfront.net`. State saved in `scripts/frontend_deploy_state.json`.
- **EventBridge rules** — `EchoIQ_trigger_dialect_demographics` (fires dialect on transcriptions writes) and `EchoIQ_trigger_call_analysis_on_dialect` (fires call_analysis when dialect lands — race-safe fan-in).
- **Bedrock prompt** — `EchoIQ_echoiq_emotion_analysis` (ID `PROMPTID01`). Lambda uses `DRAFT` version to pull latest without redeploy.
- **IAM role** — `EchoIQ_echoiq_lambda_role` attached to every Lambda.
- **ECR repo** — `echoiq-voice-features` (for the container-based voice_features Lambda).

## All deploy commands run from PowerShell at repo root

### One-time setup
```
python backend/lambdas/scripts/setup_ecr_and_iam.py
python backend/lambdas/scripts/setup_s3.py
python backend/lambdas/scripts/deploy_prompts.py
python backend/lambdas/scripts/deploy_all.py
python backend/lambdas/scripts/setup_triggers.py
python backend/lambdas/scripts/setup_api_gateways.py
```

### Iterative deploy (what you use daily)

Deploy all 10 Lambdas:
```
python backend/lambdas/scripts/deploy_all.py
```

Deploy a subset (substring match on name or dir):
```
python backend/lambdas/scripts/deploy_all.py transcription dialect
python backend/lambdas/scripts/deploy_all.py call_analysis
```

Deploy Bedrock prompt only (after editing `backend/lambdas/config/prompts/fraud-analysis-prompt.json`):
```
python backend/lambdas/scripts/deploy_prompts.py
```

Rewire triggers (after editing `setup_triggers.py`):
```
python backend/lambdas/scripts/setup_triggers.py
```

### No-IAM-drift on update

`deploy_all.py`'s UPDATE path explicitly does NOT touch IAM roles. Roles are assigned once at creation by `setup_ecr_and_iam.py` and never rebound.

### Zip packaging with pip-vendored deps

Any Lambda dir containing a `requirements.txt` has its deps vendored into the zip at deploy time via `pip install --platform manylinux2014_x86_64 --python-version 3.11 --only-binary=:all:`. Currently only `gemini-transcription-fraud-analysis/` and `dialect-demographics/` have one (both pin `google-genai` + `openai`). Other Lambdas ship source-only, zip unchanged vs. before.

## Env vars (`backend/.env` — git-ignored)

| Group | Vars |
|---|---|
| AWS | `REGION`, `AWS_ACCOUNT_ID`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `LAMBDA_ROLE_ARN`, `S3_BUCKET` |
| Gemini primary | `GEMINI_API_KEY`, `GEMINI_MODEL_PRO`, `GEMINI_MODEL_FLASH`, `GEMINI_MODEL_FLASH_LITE` |
| Gemini stable fallback | `GEMINI_MODEL_PRO_STABLE`, `GEMINI_MODEL_FLASH_STABLE` |
| OpenAI primary | `OPENAI_API_KEY`, `OPENAI_MODEL_AUDIO`, `OPENAI_MODEL_TEXT` |
| OpenAI stable fallback | `OPENAI_MODEL_AUDIO_STABLE`, `OPENAI_MODEL_TEXT_STABLE` |
| Bedrock | `BEDROCK_MODEL_ID`, `BEDROCK_EMOTION_PROMPT_ARN`, `BEDROCK_EMOTION_PROMPT_VERSION` |

`AWS_REGION` is a reserved Lambda env key — we use `REGION` instead.

## Utility scripts

| Script | Purpose |
|---|---|
| `list_openai_models.py` | Lists OpenAI models available to your key, grouped by audio-capable / realtime / text / other. Used once to pick `OPENAI_MODEL_*` values. |
| `download_s3.py` | Interactive S3 browser — download by prefix, by filename/alert_id, or delete by alert_id(s) or full filename stem. Points at `echoiq-demo-bucket`. |
| `deploy_frontend.py` | Builds the Vite frontend and deploys to S3 + CloudFront. First run creates resources; re-runs reuse existing bucket/distribution and invalidate cache. |
| `clear_logs.py` | Wipes CloudWatch log groups for the Lambdas. |
| `tail.py` / `logs.py` | Tail log groups without needing the full CloudWatch console. |
| `batch_upload.py` | Bulk seed audio into `audio/` for testing. |

## Deployment patterns to avoid

- **Never** run `aws` CLI directly from WSL — not installed there. Use CMD one-liners or boto3 scripts from PowerShell.
- **Never** commit `backend/.env` — it contains the API keys and AWS access keys.
- **Never** set `AWS_REGION` as a Lambda env var — reserved, throws `InvalidParameterValueException`.
- **Never** bypass `deploy_all.py` with `aws lambda update-function-configuration` — you'll break the strict-env-var contract (Lambdas `os.environ["KEY"]` on every startup).
