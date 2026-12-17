#!/bin/bash
# Run the Visual Agent (Codex-like autonomous desktop automation)
# Usage: ./run_visual_agent.sh --app Safari --task "Go to github.com"

set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENV_PYTHON="$ROOT_DIR/.venv/bin/python"

if [ ! -x "$VENV_PYTHON" ]; then
    VENV_PYTHON="python3"
fi

exec "$VENV_PYTHON" "$ROOT_DIR/scripts/visual_agent.py" "$@"