# EchoIQ — Collections AI Hackathon

Two-person team repo for a 36-hour AI hackathon. **Problem picked: #6 EchoIQ — Customer Emotion & Dialect Intelligence** (see [`docs/problem-statement.md`](./docs/problem-statement.md)). Deploys to AWS.

## Team

| Role | Owner |
|---|---|
| Backend + AWS deployment | Pranshu |
| Frontend + demo polish | Pranshu |

Both members drive with **Claude Code**:
- Planning / brainstorming / picking the problem: **Opus 4.7** — `claude --model opus`
- Implementation / coding: **Sonnet 4.6** — `claude --model sonnet`

## Stack

- **Backend:** FastAPI (Python 3.11) — runs in Docker locally, deploys as a container
- **Frontend:** Next.js 14 + Tailwind + shadcn/ui — runs in Docker locally, static export for production
- **LLM:** Claude via Amazon Bedrock (Anthropic API as fallback)
- **Deploy:** AWS — backend on App Runner, frontend on S3 + CloudFront
- **DB:** DynamoDB or RDS Postgres (decided after picking problem)
- **Region:** `ap-south-1`

All runtime versions are pinned in [`docs/tech-stack.md`](./docs/tech-stack.md).

## Local dev philosophy

**No Python or Node on the host.** Both services run in Docker containers with volume-mounted source code, so:
- You edit files on your host with any editor.
- After any code change, run `docker compose restart <service>` — we do NOT use polling-based file watchers.
- Both team members get the same Python/Node/pnpm versions automatically.
- Dependency changes require a `docker compose build <service>` — nothing else.
- No testing framework. Verify via `curl` or the Swagger UI at `http://localhost:8000/docs`.

## Repo layout

```
.
├── docs/              # problem, architecture, API contract, demo script, tech stack
├── backend/           # FastAPI service (Pranshu owns)
├── frontend/          # Next.js app
├── infrastructure/    # AWS deploy scripts (boto3)
├── notebooks/         # quick experiments
├── scripts/           # dev helpers (docker_up, init_frontend, etc.)
└── docker-compose.yml # local dev orchestration
```

## Getting started

> Run all commands in `WSL` from the repo root unless stated otherwise.

1. Read [`PREREQUISITES.md`](./PREREQUISITES.md) and complete every item **before** the hackathon.
2. Scaffold the Next.js frontend (one-time, runs in a throwaway Node container):
   ```
   ./scripts/init_frontend.sh
   ```
3. Copy env files:
   ```
   cp backend/.env.example backend/.env
   cp frontend/.env.example frontend/.env.local
   ```
   Fill in `backend/.env` with AWS credentials and any API keys.
4. Start both services:
   ```
   ./scripts/docker_up.sh
   ```
   Backend on `http://localhost:8000`, frontend on `http://localhost:3000`.
5. After editing code:
   ```
   docker compose restart backend     # or frontend
   ```
6. Tail logs / shell into a container:
   ```
   docker compose logs -f backend
   docker compose exec backend bash
   ```

For detail, see:
- [`backend/README.md`](./backend/README.md) — backend-specific commands and structure
- [`frontend/README.md`](./frontend/README.md) — frontend-specific commands
- [`docs/tech-stack.md`](./docs/tech-stack.md) — version lock
- [`docs/aws-deployment.md`](./docs/aws-deployment.md) — production deploy
- [`CLAUDE.md`](./CLAUDE.md) — how Claude Code is configured for this repo

## During the hackathon

- Fill in [`docs/problem-statement.md`](./docs/problem-statement.md) in the first 2 hours.
- Keep [`docs/api-contract.md`](./docs/api-contract.md) as the single source of truth between backend and frontend.
- Follow the hour-by-hour plan in [`docs/timeline.md`](./docs/timeline.md).
