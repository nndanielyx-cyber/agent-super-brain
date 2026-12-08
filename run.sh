#!/usr/bin/env bash
# BrainHub 中枢 + bh CLI 等价入口（Mac/Linux）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
if [ "$#" -gt 0 ] && [ "$1" = "bh" ]; then
  shift
  exec "$PY" "$ROOT/scripts/bh.py" "$@"
fi
exec "$PY" "$ROOT/gates/run_gates.py" "$@"
