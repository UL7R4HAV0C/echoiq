# Infrastructure

AWS deployment scripts using `boto3`. Run from `PowerShell` on Windows (AWS CLI is not installed in WSL).

## Why boto3, not AWS CLI
AWS CLI isn't installed in this project's WSL environment. For any non-trivial AWS operation, these boto3 scripts are the reliable path — they avoid CLI quoting issues, especially when pushing large payloads.

## Files

| File | Purpose | Where to run |
|---|---|---|
| `aws_config.example.json` | Template for resource names/ARNs | — |
| `aws_config.json` | Your real config (gitignored) | — |
| `deploy_backend.py` | Build, push to ECR, trigger App Runner deploy | `PowerShell` |
| `deploy_frontend.py` | Build Next.js, sync to S3, invalidate CloudFront | `PowerShell` |

## First-time setup

1. Complete AWS pre-provisioning steps in [`../PREREQUISITES.md`](../PREREQUISITES.md)
2. Copy the config template:
   - Run in `PowerShell`: `copy infrastructure\aws_config.example.json infrastructure\aws_config.json`
3. Fill in `aws_config.json` with your real ARNs, bucket names, distribution ID.
4. Create the App Runner service **once** in the AWS Console (easier than CLI for initial setup). Copy its ARN into `aws_config.json`.

## Usage

### Deploy backend
Run in `PowerShell` from project root:
```
python infrastructure/deploy_backend.py
```

Flags:
- `--tag <name>` — image tag (default: `latest`)
- `--skip-build` — skip Docker build/push, just trigger a redeploy of the existing image
- `--teardown` — delete the App Runner service

### Deploy frontend
Run in `PowerShell` from project root:
```
python infrastructure/deploy_frontend.py
```

Flags:
- `--skip-build` — skip `pnpm build`, just re-sync existing `frontend/out/`
- `--teardown` — empty the S3 bucket (doesn't delete the bucket itself)
