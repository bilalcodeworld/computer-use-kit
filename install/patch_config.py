#!/usr/bin/env python3
"""Add the computer-use MCP servers + permissions to an OpenCode config (JSONC safe).

Usage: patch_config.py <opencode-config-dir> <maccontrol-binary> <open-cu-binary>
"""
import json
import os
import re
import sys
import tempfile


def strip_comments(s):
    out, i, quoted, escaped = [], 0, False, False
    while i < len(s):
        if quoted:
            out.append(s[i])
            if escaped:
                escaped = False
            elif s[i] == "\\":
                escaped = True
            elif s[i] == '"':
                quoted = False
            i += 1
        elif s[i] == '"':
            quoted = True
            out.append(s[i])
            i += 1
        elif s.startswith("//", i):
            i = s.find("\n", i)
            if i < 0:
                break
        elif s.startswith("/*", i):
            j = s.find("*/", i + 2)
            if j < 0:
                raise SystemExit("Unclosed JSONC comment")
            out.extend("\n" for c in s[i:j + 2] if c == "\n")
            i = j + 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def find_block(text, pattern, opener):
    matches = list(re.finditer(pattern, text))
    if not matches:
        return None
    start = matches[-1].start()
    brace = text.find(opener, start)
    depth, quoted, escaped, end = 0, False, False, None
    for i in range(brace, len(text)):
        c = text[i]
        if quoted:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c == opener:
            depth += 1
        elif c == ("}" if opener == "{" else "]"):
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        raise SystemExit(f"Could not find end of block for {pattern}")
    return start, end


def main():
    cfg_dir, mac_bin, cu_bin = sys.argv[1:4]
    path = None
    for name in ("opencode.jsonc", "opencode.json", "config.json"):
        candidate = os.path.join(cfg_dir, name)
        if os.path.exists(candidate):
            path = candidate
            break
    if path is None:
        path = os.path.join(cfg_dir, "opencode.jsonc")
        text = "{}\n"
    else:
        with open(path, encoding="utf-8") as f:
            text = f.read()

    obj = json.loads(strip_comments(text)) if text.strip() else {}
    mcp = obj.setdefault("mcp", {})
    servers = mcp.setdefault("servers", {})
    servers["maccontrol"] = {
        "type": "local",
        "codemode": False,
        "command": [mac_bin, "mcp"],
    }
    if cu_bin:
        servers["open-computer-use"] = {
            "type": "local",
            "codemode": False,
            "command": [cu_bin],
            "disabled": False,
        }

    perms = obj.setdefault("permissions", [])
    if isinstance(perms, list):
        for action in ("maccontrol_*", "open-computer-use_*"):
            if not any(isinstance(p, dict) and p.get("action") == action for p in perms):
                perms.append({"action": action, "resource": "*", "effect": "allow"})

    block = find_block(text, r'"mcp"\s*:\s*\{', "{")
    replacement = '"mcp": ' + json.dumps(mcp, indent=2)
    if block:
        text = text[:block[0]] + replacement + text[block[1]:]
    else:
        pos = text.rfind("}")
        if pos < 0:
            raise SystemExit("Config is not a JSON object")
        sep = ",\n" if text[:pos].strip() not in ("{", "") else "\n"
        text = text[:pos] + sep + "  " + replacement + "\n" + text[pos:]

    if isinstance(perms, list):
        pblock = find_block(text, r'"permissions"\s*:\s*\[', "[")
        if pblock:
            text = text[:pblock[0]] + '"permissions": ' + json.dumps(perms, indent=2) + text[pblock[1]:]

    clean = re.sub(r",(\s*[}\]])", r"\1", strip_comments(text))
    try:
        json.loads(clean)
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"Refusing to write: result is not valid JSONC ({e})")

    os.makedirs(cfg_dir, exist_ok=True)
    if os.path.exists(path):
        backup = f"{path}.computer-use-backup-{os.path.getmtime(path):.0f}"
        if not os.path.exists(backup):
            with open(path, encoding="utf-8") as f:
                data = f.read()
            with open(backup, "w", encoding="utf-8") as f:
                f.write(data)
        mode = os.stat(path).st_mode & 0o777
    else:
        mode = 0o600

    fd, tmp = tempfile.mkstemp(dir=cfg_dir, prefix=".opencode-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    print(f"patched {path}")


if __name__ == "__main__":
    main()
