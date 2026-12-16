#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
if [[ -n "${FAB_PYTHON:-}" ]]; then exec "$FAB_PYTHON" "$ROOT/quick_start.py" "$@"; fi
if [[ -x "$ROOT/.venv-linux/bin/python" ]]; then exec "$ROOT/.venv-linux/bin/python" "$ROOT/quick_start.py" "$@"; fi
if [[ -x "$ROOT/.venv/bin/python" ]]; then exec "$ROOT/.venv/bin/python" "$ROOT/quick_start.py" "$@"; fi
exec "$(command -v python3 || command -v python)" "$ROOT/quick_start.py" "$@"
