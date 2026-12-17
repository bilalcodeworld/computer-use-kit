#!/bin/bash
# Install the OpenCode computer-use setup (skill + agent + MCP servers).
# Usage: ./install.sh            (installs both MCP servers)
#        ./install.sh --no-python (maccontrol only, skips the Python server)
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OC="${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}"
MAC_SRC="$KIT/maccontrol"
CU_SRC="$KIT/open-computer-use"
DO_PYTHON=1
[[ "${1:-}" == "--no-python" ]] && DO_PYTHON=0

say() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

say "1/5  skill + agent -> $OC"
mkdir -p "$OC/skills/computer-use/references" "$OC/agents"
cp "$KIT/opencode/skills/computer-use/SKILL.md" "$OC/skills/computer-use/SKILL.md"
cp "$KIT/opencode/skills/computer-use/references/app-testing.md" "$OC/skills/computer-use/references/app-testing.md"
cp "$KIT/opencode/agents/computer-use.md" "$OC/agents/computer-use.md"
ls -1 "$OC/skills/computer-use" "$OC/agents/computer-use.md"

say "2/5  build maccontrol (Swift)"
if ! command -v swift >/dev/null 2>&1; then
  echo "Xcode command line tools missing. Run: xcode-select --install" >&2
  exit 1
fi
swift build -c release --package-path "$MAC_SRC"
MAC_BIN="$MAC_SRC/.build/release/maccontrol"
"$MAC_BIN" status || true

CU_BIN=""
if [[ "$DO_PYTHON" == "1" ]]; then
  say "3/5  python env for open-computer-use"
  PY="$(command -v python3)"
  "$PY" - <<'PY' || { echo "Need Python 3.10+ (brew install python@3.12)" >&2; exit 1; }
import sys
sys.exit(0 if sys.version_info >= (3, 10) else 1)
PY
  "$PY" -m venv "$CU_SRC/.venv"
  "$CU_SRC/.venv/bin/pip" install -q -U pip wheel
  "$CU_SRC/.venv/bin/pip" install -q -e "$CU_SRC"
  CU_BIN="$CU_SRC/.venv/bin/open-computer-use-mcp"
  "$CU_BIN" --self-test || true
else
  say "3/5  skipped python server (--no-python)"
fi

say "4/5  patch OpenCode config"
if [[ -f "$OC/opencode.jsonc" || -f "$OC/opencode.json" ]]; then
  python3 "$KIT/install/patch_config.py" "$OC" "$MAC_BIN" "$CU_BIN"
else
  echo "No config found in $OC; creating opencode.jsonc with just the MCP entries."
  python3 "$KIT/install/patch_config.py" "$OC" "$MAC_BIN" "$CU_BIN"
fi

say "5/5  permissions check"
"$MAC_BIN" status || true
if [[ -n "$CU_BIN" ]]; then
  "$CU_SRC/.venv/bin/python" -m open_computer_use.server --doctor || true
fi

cat <<EOF

Done. Next steps on this machine:
  1. System Settings > Privacy & Security > Accessibility        -> enable the app
     that launches OpenCode (Terminal / iTerm / OpenCode.app).
  2. System Settings > Privacy & Security > Screen Recording     -> enable the same app.
  3. Quit and reopen OpenCode, then run:  /reload   (or start a new session).
  4. In a session ask: "use the computer-use skill" and it should call maccontrol_status,
     then maccontrol_observe before acting.

maccontrol binary: $MAC_BIN
EOF
