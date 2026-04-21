# Backend — FastAPI

Flat layout, no tests, no venv. Everything runs in Docker.

## Structure

```
backend/
├── Dockerfile
├── .dockerignore
├── .env.example
├── requirements.txt
└── app/
    ├── __init__.py
    ├── main.py       # FastAPI app + /health
    ├── config.py     # settings via pydantic-settings
    ├── routes.py     # all /api/v1/* endpoints
    ├── schemas.py    # Pydantic request/response models
    ├── llm.py        # Claude client (Bedrock + Anthropic fallback)
    └── aws.py        # S3 + DynamoDB helpers
```

## Workflow

All commands run in `WSL` from the repo root.

**Start:**
```
docker compose up backend
```
Backend on `http://localhost:8000`, Swagger at `/docs`.

**Apply code changes:**
1. Edit any file under `backend/app/`.
2. Reload:
   ```
   docker compose restart backend
   ```
3. Refresh your browser / rerun curl.

There is intentionally **no file-watching / auto-reload**. Polling-based watchers are flaky on the WSL/Windows FS boundary, so we restart manually.

**Add a Python dependency:**
1. Edit `backend/requirements.txt`.
2. Rebuild:
   ```
   docker compose build backend
   docker compose up backend
   ```

**Shell into the running container:**
```
docker compose exec backend bash
```

**Tail logs:**
```
docker compose logs -f backend
```

## Rules
- Every endpoint uses a Pydantic request + response model
- LLM calls go through `app.llm.llm_client` — never call SDKs directly in routes
- AWS calls go through `app.aws.*`
- When you change a request/response shape, update `docs/api-contract.md` in the same commit
