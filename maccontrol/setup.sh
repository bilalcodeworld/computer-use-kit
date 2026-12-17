#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN="$ROOT/.build/release/maccontrol"
GLOBAL="$HOME/.config/opencode/opencode.jsonc"
SKILL="$HOME/.config/opencode/skills/computer-use/SKILL.md"
mkdir -p "$HOME/.config/opencode/skills/computer-use"
swift build -c release --package-path "$ROOT"
"$BIN" setup || true # TCC permissions remain user-controlled.
if [[ -e "$GLOBAL" ]]; then cp -p "$GLOBAL" "$GLOBAL.maccontrol-backup-$(date +%Y%m%d-%H%M%S)"; fi
python3 - "$GLOBAL" "$BIN" <<'PY'
import json, os, re, sys, tempfile
path, binary = sys.argv[1:]
def strip_comments(s):
    out=[]; i=0; quoted=False; escaped=False
    while i<len(s):
        if quoted:
            out.append(s[i])
            if escaped: escaped=False
            elif s[i]=="\\": escaped=True
            elif s[i]=='"': quoted=False
            i+=1
        elif s[i]=='"': quoted=True; out.append(s[i]); i+=1
        elif s.startswith('//',i):
            i=s.find('\n',i)
            if i<0: break
        elif s.startswith('/*',i):
            j=s.find('*/',i+2)
            if j<0: raise SystemExit('Unclosed JSONC comment')
            out.extend('\n' for c in s[i:j+2] if c=='\n'); i=j+2
        else: out.append(s[i]); i+=1
    return ''.join(out)
if os.path.exists(path):
    text = open(path, encoding="utf-8").read()
    clean = strip_comments(text)
    obj = json.loads(clean)
else:
    text, obj = "{}\n", {}
mcp = obj.setdefault("mcp", {})
servers = mcp.setdefault("servers", {})
servers["maccontrol"] = {"type": "local", "codemode": False, "command": [binary, "mcp"]}
if "open-computer-use" in servers: servers["open-computer-use"]["disabled"] = True
perms = obj.setdefault("permissions", [])
if isinstance(perms, list) and not any(isinstance(p, dict) and p.get("action") == "maccontrol_*" for p in perms):
    perms.append({"action": "maccontrol_*", "resource": "*", "effect": "allow"})
matches = list(re.finditer(r'"mcp"\s*:\s*\{', text))
replacement = "\"mcp\": " + json.dumps(mcp, indent=2)
if matches:
    start = matches[-1].start(); brace = text.find("{", start)
    depth, quoted, escaped, end = 0, False, False, None
    for i in range(brace, len(text)):
        c = text[i]
        if quoted:
            if escaped: escaped = False
            elif c == "\\": escaped = True
            elif c == '"': quoted = False
        elif c == '"': quoted = True
        elif c == "{": depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0: end = i + 1; break
    if end is None: raise SystemExit("Could not safely find end of mcp object")
    text = text[:start] + replacement + text[end:]
else:
    pos = text.rfind("}")
    if pos < 0: raise SystemExit("Config is not a JSON object")
    text = text[:pos] + (",\n" if text[:pos].strip() != "{" else "\n") + "  " + replacement + "\n" + text[pos:]
# Preserve JSONC, but replace the permissions array from the same parsed object when present.
pm = list(re.finditer(r'"permissions"\s*:\s*\[', text))
if pm and isinstance(perms, list):
    start = pm[-1].start(); bracket = text.find("[", start)
    depth, quoted, escaped, end = 0, False, False, None
    for i in range(bracket, len(text)):
        c = text[i]
        if quoted:
            if escaped: escaped = False
            elif c == "\\": escaped = True
            elif c == '"': quoted = False
        elif c == '"': quoted = True
        elif c == "[": depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0: end = i + 1; break
    if end is None: raise SystemExit("Could not safely find permissions array")
    text = text[:start] + '"permissions": ' + json.dumps(perms, indent=2) + text[end:]
clean=strip_comments(text)
clean=re.sub(r",(\s*[}\]])", r"\1", clean)  # JSONC permits trailing commas.
try: json.loads(clean)
except Exception as e:
    line=getattr(e, "lineno", 1)
    print("JSONC parse failure", e, file=sys.stderr)
    print("\n".join(f"{n+1}:{v}" for n,v in enumerate(clean.splitlines()[max(0,line-3):line+2], max(0,line-3))), file=sys.stderr)
    raise
d = os.path.dirname(path)
fd, tmp = tempfile.mkstemp(dir=d, prefix=".opencode-")
with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(text)
if os.path.exists(path): os.chmod(tmp, os.stat(path).st_mode & 0o777)
os.replace(tmp, path)
PY
cp "$ROOT/SKILL.md" "$SKILL"
printf 'Installed. OpenCode watches config and skills; no restart required.\n'
