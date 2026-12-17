"""Tiny MCP stdio client for driving maccontrol in tests."""
import base64, json, os, subprocess

BIN = os.path.join(os.path.dirname(__file__), "..", ".build", "release", "maccontrol")


class MC:
    def __init__(self):
        self.p = subprocess.Popen([BIN, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())["result"]

    def call(self, tool, save=None, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        out = json.loads(r["content"][0]["text"])
        if save and len(r["content"]) > 1:
            open(save, "wb").write(base64.b64decode(r["content"][1]["data"]))
        return out

    def find(self, label, role=None, **obs):
        o = self.call("observe", **obs)
        for e in o["elements"]:
            if label.lower() in (e.get("label", "") + "|" + e.get("value", "")).lower() and (not role or e["role"] == role):
                return e
        return None

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=5)


def show(tag, r, n=400):
    print(tag, json.dumps(r, ensure_ascii=False)[:n])
