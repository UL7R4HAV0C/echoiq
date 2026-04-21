# API Contract

This document is the **single source of truth** for the backend ↔ frontend boundary. Update it before changing any endpoint. Both members must agree on changes.

**Base URL:**
- Dev: `http://localhost:8000`
- Prod: `https://<app-runner-url>.awsapprunner.com`

**API prefix:** `/api/v1`

## Conventions
- All request/response bodies are JSON
- All timestamps are ISO 8601 UTC strings (e.g. `2026-04-23T10:00:00Z`)
- Errors return `{ "error": string, "detail"?: any }` with appropriate HTTP status
- Authentication: none for the hackathon (CORS restricts origins)

---

## Endpoints

### `GET /health`
Liveness check.

**Response 200**
```json
{ "status": "ok", "version": "0.1.0" }
```

---

### `POST /api/v1/example`
_Placeholder — replace with real endpoints once the problem is picked._

**Request**
```json
{
  "input": "string"
}
```

**Response 200**
```json
{
  "id": "uuid",
  "result": "string",
  "created_at": "2026-04-23T10:00:00Z"
}
```

**Errors**
- `400` — invalid input
- `500` — LLM or AWS failure

---

## Change log

| Date | Change | By |
|---|---|---|
| 2026-04-21 | initial scaffold | Pranshu |
