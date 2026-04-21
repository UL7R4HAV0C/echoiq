# AWS Deployment Plan

## Region
`ap-south-1` (Mumbai). Bedrock Claude 3.5 Sonnet is available there and latency is lowest for an India-based team/judges.

## Architecture

```
User
  ↓
CloudFront (CDN + HTTPS)
  ├── /*                → S3 static bucket (frontend)
  └── /api/*  (optional) → App Runner (backend)

App Runner (Docker container, FastAPI)
  ├── Amazon Bedrock (Claude 3.5 Sonnet)
  ├── DynamoDB (structured data)
  └── S3 (file storage)
```

## Why these choices
- **App Runner** over Lambda: no cold starts, no 15-min timeout, Docker deploys in ~5 minutes, no Kubernetes to manage.
- **S3 + CloudFront** over Amplify: simpler, no build-step surprises. `next export` produces static files we drop in S3.
- **Bedrock** over direct Anthropic API: AWS-native, IAM auth, billing already in place through AWS credits.
- **DynamoDB** over RDS: no connection pool management, pay-per-request pricing fits hackathon volume, SDK is straightforward.

## Pre-provisioned resources (done Day 0 — see `PREREQUISITES.md`)
- [ ] Bedrock model access approved
- [ ] ECR repo `hackathon-backend`
- [ ] S3 bucket `hackathon-2026-web`
- [ ] CloudFront distribution
- [ ] IAM roles `HackathonBackendRole` + `HackathonAppRunnerAccessRole`

## Deployment commands

### First-time backend deploy

1. Build + push image to ECR (run in `Git Bash` because it's Docker):
   ```
   docker build -t hackathon-backend backend/
   docker tag hackathon-backend:latest <ACCOUNT>.dkr.ecr.ap-south-1.amazonaws.com/hackathon-backend:latest
   ```
2. ECR login (run in `CMD`):
   ```
   aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <ACCOUNT>.dkr.ecr.ap-south-1.amazonaws.com
   ```
3. Push (run in `Git Bash`):
   ```
   docker push <ACCOUNT>.dkr.ecr.ap-south-1.amazonaws.com/hackathon-backend:latest
   ```
4. Create the App Runner service in the AWS console, pointing at the ECR image. Select `HackathonAppRunnerAccessRole` and `HackathonBackendRole`. Port `8000`. Copy the service ARN into `infrastructure/aws_config.json`.

### Subsequent backend deploys

Run in `PowerShell` from project root:
```
python infrastructure/deploy_backend.py
```
This builds, pushes, and triggers a new App Runner deployment.

### Frontend deploy

Run in `PowerShell` from project root:
```
python infrastructure/deploy_frontend.py
```
This runs `pnpm build`, syncs `frontend/out/` to S3, and invalidates CloudFront.

## Environment variables injected into App Runner

| Name | Purpose | Example |
|---|---|---|
| `REGION` | AWS region (never use `AWS_REGION` — reserved) | `ap-south-1` |
| `BEDROCK_MODEL_ID` | Which Claude model to use | `anthropic.claude-3-5-sonnet-20241022-v2:0` |
| `DYNAMO_TABLE` | DynamoDB table name | `hackathon-data` |
| `S3_BUCKET` | S3 bucket for user uploads | `hackathon-2026-uploads` |
| `CORS_ORIGINS` | Allowed frontend origins | `https://d111abc.cloudfront.net` |
| `ANTHROPIC_API_KEY` | Fallback if Bedrock fails | (optional) |

## Teardown after hackathon

Don't leave App Runner running — it's not free tier.
```
python infrastructure/deploy_backend.py --teardown
python infrastructure/deploy_frontend.py --teardown
```
Or delete the services manually in the AWS console.
