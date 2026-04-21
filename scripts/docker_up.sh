#!/usr/bin/env bash
# Bring up both dev containers. Run from WSL at repo root: ./scripts/docker_up.sh
set -euo pipefail

cd "$(dirname "$0")/.."

# Sanity checks
if [ ! -f "backend/.env" ]; then
  echo "ERROR: backend/.env not found. Copy backend/.env.example and fill it in."
  exit 1
fi

if [ ! -f "frontend/package.json" ]; then
  echo "WARNING: frontend/ is not scaffolded yet. Skipping the frontend service."
  echo "        Run ./scripts/init_frontend.sh first, then this script again."
  exec docker compose up backend
fi

if [ ! -f "frontend/.env.local" ]; then
  echo "WARNING: frontend/.env.local not found. Copying from .env.example..."
  cp frontend/.env.example frontend/.env.local
fi

exec docker compose up
