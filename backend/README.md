# Backend — Lambda Fleet

EchoIQ runs on **9 AWS Lambdas behind 2 API Gateways** (upload + results). No local FastAPI server. Source lives under `backend/lambdas/`.

## Structure

```
backend/
├── .env                      # shared config (git-ignored; read by deploy scripts)
├── .env.example              # committed template
├── requirements.txt          # shared deps for container Lambdas (librosa, scikit-learn, etc.)
└── lambdas/                  # (formerly "Legacy/") — active codebase
    ├── README.md             # original pipeline README — still relevant for deploy flow
    ├── dialect_script.py     # standalone Gemini dual-model dialect POC — reference only
    ├── lambdas/              # one directory per Lambda function
    │   ├── receive-and-upload-fraud-analysis/
    │   ├── generate-presigned-url-fraud-analysis/
    │   ├── gemini-transcription-fraud-analysis/
    │   ├── voice-features/            # NEW — container Lambda (librosa)
    │   ├── dialect-demographics/      # NEW — zip Lambda (Gemini dual-model)
    │   ├── call-analysis-fraud-analysis/   # to be converted to container (Claude + fusion)
    │   ├── get-results-fraud-analysis/
    │   ├── get-full-fraud-analysis/
    │   └── get-list-fraud-analysis/
    ├── config/
    │   ├── events/           # S3 notifications + EventBridge rule JSONs
    │   ├── iam/              # per-Lambda permissions + trust policy
    │   └── prompts/          # Bedrock Prompt-Management prompt JSONs
    └── scripts/              # deploy + ops (boto3)
```

Rename-in-place is the plan — directory names will migrate from `*-fraud-analysis` → `EchoIQ_<name>` conventions during implementation. See `docs/superpowers/plans/2026-04-23-echoiq-implementation.md`.

## Workflow

All AWS operations via boto3 scripts — **never raw AWS CLI from WSL**.

**Deploy a zip Lambda (`PowerShell` from repo root):**

```
python backend/lambdas/scripts/deploy_<script>.py
```

**Build + push a container Lambda (`Git Bash` — Docker required):**

```
# Build + tag
docker build -t echoiq-voice-features backend/lambdas/lambdas/voice-features/
docker tag echoiq-voice-features:latest <account>.dkr.ecr.ap-south-1.amazonaws.com/echoiq-voice-features:latest

# Push to ECR
docker push <account>.dkr.ecr.ap-south-1.amazonaws.com/echoiq-voice-features:latest
```

Then update the Lambda's image URI via a boto3 script.

**Test a Lambda locally (`PowerShell` from repo root):**

```
python backend/lambdas/scripts/test_upload.py <path-to-audio.mp3>
```

**Tail Lambda logs (`PowerShell`):**

```
python backend/lambdas/scripts/tail.py EchoIQ_<name>
```

## Rules

- Each Lambda reads env vars via `os.environ["KEY"]` — no silent defaults, fail loudly on missing config.
- Lambdas use `REGION` not `AWS_REGION` (reserved).
- Prompts live inside each Lambda's directory (or `backend/lambdas/config/prompts/` for Bedrock Prompt-Managed ones).
- Output JSON schema changes → update `docs/api-contract.md` in the same commit.
- Resource naming: Lambdas = `EchoIQ_<name>`; S3 bucket = `echoiq-demo-bucket`.
