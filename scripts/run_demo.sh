#!/usr/bin/env bash
# Reset demo state and launch Two-Key Claw dashboard + backend on 0.0.0.0:8787
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$REPO_DIR"

export TKC_MODE="${TKC_MODE:-live}"
export TKC_PORT="${TKC_PORT:-8787}"

PYTHON_BIN=".venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="python3"
fi

echo "Starting Two-Key Claw (TKC_MODE=$TKC_MODE) on http://0.0.0.0:$TKC_PORT ..."
exec "$PYTHON_BIN" -m uvicorn server.app:app --host 0.0.0.0 --port "$TKC_PORT"
