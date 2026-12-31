#!/usr/bin/env bash
# Local/CI smoke-run for AlertUSDC, mirroring the Render start command.
set -euo pipefail

PORT="${PORT:-8080}"
APP_MODULE="${APP_MODULE:-app:app}"
export PORT

if [ "${1:-}" = "--prod" ]; then
  pip install --no-cache-dir flask gunicorn
  exec gunicorn "$APP_MODULE" --bind "0.0.0.0:${PORT}" --workers 1 --timeout 30
else
  exec python3 -B app.py
fi
