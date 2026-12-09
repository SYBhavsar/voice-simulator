#!/usr/bin/env bash
# One command: migrate, seed the judge rule and demo user, then start the backend and the frontend.
#   ./dev.sh                    run everything; seeds the judge rule, demo user and starter scenarios
#   NO_SEED=1 ./dev.sh          skip the seed entirely
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_PORT="${BACKEND_PORT:-8000}"
cd "$ROOT/backend"

[ -f .env ] || cp .env.example .env
[ -f "$ROOT/frontend/.env" ] || cp "$ROOT/frontend/.env.example" "$ROOT/frontend/.env"

if [ ! -x .venv/bin/uvicorn ]; then
  echo "==> Installing backend dependencies (uv sync)"
  uv sync
fi
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "==> Installing frontend dependencies (npm install)"
  (cd "$ROOT/frontend" && npm install --no-audit --no-fund)
fi

echo "==> Migrating"
.venv/bin/alembic upgrade head

if [ -z "${NO_SEED:-}" ]; then
  echo "==> Seeding the judge rule, demo user and scenarios"
  .venv/bin/python -m app.seed
fi

pids=()
cleanup() { trap - INT TERM EXIT; kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup INT TERM EXIT

echo "==> Backend  http://localhost:${BACKEND_PORT}  (docs: /docs)"
.venv/bin/uvicorn app.main:app --port "$BACKEND_PORT" --reload &
pids+=($!)

echo "==> Frontend http://localhost:$(grep -E '^VITE_PORT=' "$ROOT/frontend/.env" | cut -d= -f2 || true)"
(cd "$ROOT/frontend" && exec npx vite) &
pids+=($!)

wait -n
