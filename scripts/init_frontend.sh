#!/usr/bin/env bash
# Scaffold Next.js inside a Docker container. Zero local Node required.
# Run once per machine, from WSL at repo root: ./scripts/init_frontend.sh
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f "frontend/package.json" ]; then
  echo "frontend/package.json already exists. Skipping scaffold."
  exit 0
fi

echo "Scaffolding Next.js inside node:20 container..."
echo "(This runs npx create-next-app without needing Node on your machine.)"
echo ""

docker run --rm -it \
  -v "$(pwd)/frontend:/app" \
  -w /app \
  node:20-slim \
  sh -c "npm install -g pnpm@9 && npx --yes create-next-app@latest . --typescript --tailwind --app --src-dir --import-alias '@/*' --use-pnpm --no-git --yes"

echo ""
echo "Next.js scaffold complete at ./frontend/"
echo ""
echo "Next steps:"
echo "  1. cp frontend/.env.example frontend/.env.local"
echo "  2. docker compose up frontend"
echo ""
echo "The Next.js dev server will be at http://localhost:3000"
