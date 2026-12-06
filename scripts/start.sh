#!/bin/bash
# Run the Memora Hub in this terminal and open the dashboard.
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [ -x "$PY" ] || PY=python3
(sleep 1.5 && open "http://localhost:${MEMORA_PORT:-8787}" 2>/dev/null) &
exec "$PY" server/app.py
