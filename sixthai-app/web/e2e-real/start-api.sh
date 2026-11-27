#!/usr/bin/env bash
# Starts the REAL api for the real-backend e2e: SQLite, in-process worker, demo mode (no model key),
# small English Whisper. Data goes to E2E_DATA_DIR (default /tmp/sixthai-e2e-data), never into the repo.
set -euo pipefail
VENV="${SIXTHAI_VENV:-$(cd "$(dirname "$0")/../../.." && pwd)/sixthai-spike/.venv}"
# shellcheck disable=SC1091
. "$VENV/bin/activate"
export HF_HUB_DISABLE_XET=1
export DATA_DIR="${E2E_DATA_DIR:-/tmp/sixthai-e2e-data}"
mkdir -p "$DATA_DIR"
export REDIS_URL="" DATABASE_URL="" EVAL_MODE=true ANTHROPIC_API_KEY=""
export ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD=admin-password-1
export WHISPER_MODEL="${WHISPER_MODEL:-tiny.en}"
export JWT_SECRET=e2e-only-secret-not-for-production COOKIE_SECURE=false
cd "$(dirname "$0")/../../api"
exec python -m uvicorn app.main:app --host 127.0.0.1 --port "${E2E_API_PORT:-8000}" --log-level info
