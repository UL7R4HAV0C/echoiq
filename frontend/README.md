# Frontend — Next.js

Everything runs in Docker. No local Node install required.

## First-time scaffold (once per laptop)

From repo root in `WSL`:
```
./scripts/init_frontend.sh
```
This runs `create-next-app` inside a throwaway Node 20 container and leaves the scaffolded Next.js project in `./frontend/`.

## Workflow

**Start:**
```
docker compose up frontend
```
Dev server on `http://localhost:3000`. Calls the backend at `http://localhost:8000` via `NEXT_PUBLIC_API_URL`.

**Apply code changes:**
1. Edit any file in `frontend/src/`.
2. Reload:
   ```
   docker compose restart frontend
   ```
3. Refresh your browser.

No polling-based file watchers — restart manually after each change.

**Add an npm dependency:**
```
docker compose exec frontend pnpm add <lib>
```
`package.json` and `pnpm-lock.yaml` update on the host via the volume mount. Restart the container:
```
docker compose restart frontend
```

**Shell into the container:**
```
docker compose exec frontend sh
```

## Environment

```
cp frontend/.env.example frontend/.env.local
```

`.env.local`:
```
NEXT_PUBLIC_API_URL=http://localhost:8000
```
Anything prefixed `NEXT_PUBLIC_` is exposed to the browser.

## Production build

Pranshu runs this. `infrastructure/deploy_frontend.py` handles `pnpm build` + S3 sync + CloudFront invalidation. After scaffolding, add this to `next.config.js` so `pnpm build` produces static files:
```js
/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'export',
  images: { unoptimized: true },
};
module.exports = nextConfig;
```

## Rules
- API calls go through a single `src/lib/api.ts` axios client
- Update `docs/api-contract.md` when a request or response shape changes
