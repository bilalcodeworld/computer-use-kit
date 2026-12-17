"""Live end-to-end smoke test for every MCP tool against real apps.

Spawns the MCP server over stdio (the same entry point OpenCode uses) and
drives safe, reversible actions on Finder, Calculator and TextEdit.

Usage:
    ./.venv/bin/python scripts/live_smoke.py
    ./.venv/bin/python scripts/live_smoke.py --backend macos --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.mcp_client import MCPClient  # noqa: E402


class Smoke:
    def __init__(self, backend: str) -> None:
        self.client = MCPClient(backend)
        self.results: list[dict] = []

    def call(self, name: str, arguments: dict | None = None) -> dict:
        response = self.client.tool_call(name, arguments)
        result = response.get("result", {})
        content = result.get("content") or []
        data = {}
        if content and content[0].get("type") == "text":
            try:
                data = json.loads(content[0]["text"])
            except json.JSONDecodeError:
                data = {"text": content[0]["text"]}
        if result.get("isError"):
            data.setdefault("error", content[0].get("text") if content else "tool error")
        return data

    def step(self, name: str, fn) -> dict:
        try:
            detail = fn()
            self.results.append({"tool": name, "ok": True, "detail": detail})
            print(f"PASS  {name}: {json.dumps(detail)[:220]}")
            return detail
        except Exception as exc:
            self.results.append({"tool": name, "ok": False, "error": str(exc)})
            print(f"FAIL  {name}: {exc}")
            return {}

    @staticmethod
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise AssertionError(message)

    def find_element(self, tree: dict | None, *, title: str | None = None,
                     role: str | None = None, action: str | None = None) -> dict:
        stack = [tree] if tree else []
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            node_role = str(node.get("role", "")).lower().replace("ax", "", 1)
            node_role = node_role.replace("_", " ")
            title_ok = title is None or str(node.get("title", "")).strip().lower() == title.lower()
            role_ok = role is None or role.replace(" ", "") in node_role.replace(" ", "")
            action_ok = action is None or action in (node.get("actions") or [])
            if title_ok and role_ok and action_ok and node.get("element_index") is not None:
                return node
            stack.extend(node.get("children") or [])
        raise AssertionError(f"element not found title={title!r} role={role!r} action={action!r}")

    def _has_title(self, tree: dict, title: str) -> bool:
        stack = [tree]
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            if str(node.get("title", "")).lower() == title.lower():
                return True
            stack.extend(node.get("children") or [])
        return False

    def run(self) -> list[dict]:
        client = self.client
        client.start()

        init = client.initialize()
        self.step("initialize", lambda: {
            "protocol": init["result"]["protocolVersion"],
            "server": init["result"]["serverInfo"]["name"],
        })
        tools = client.tools_list()["result"]["tools"]
        self.step("tools/list", lambda: {"count": len(tools)})
        self.require(len(tools) == 17, f"expected 17 tools, got {len(tools)}")

        status = self.step("get_status", lambda: self.call("get_status"))
        self.require(status.get("screen", {}).get("coordinate_space") == "screen_points",
                     "missing screen model")

        apps = self.step("list_apps", lambda: self.call("list_apps", {"query": "Finder"}))
        self.require(any(a.get("name") == "Finder" for a in apps.get("apps", [])),
                     "Finder missing from list_apps")

        state = self.step("get_app_state", lambda: self.call(
            "get_app_state", {"app": "Finder", "max_elements": 400}))
        tree = state.get("accessibility_tree")
        self.require(isinstance(tree, dict) and tree.get("children"), "empty Finder tree")
        self.require(state.get("app", {}).get("active") is True, "Finder not activated")
        screenshot_ok = bool(state.get("screenshot"))

        windows = self.step("list_windows", lambda: self.call("list_windows", {"app": "Finder"}))
        self.require(windows.get("windows"), "no Finder windows")

        focus = self.step("focus_window", lambda: self.call(
            "focus_window", {"app": "Finder", "window_index": 0}))
        self.require(focus.get("result", {}).get("success") is not False, "focus_window failed")

        analyze = self.step("analyze_screenshot", lambda: self.call(
            "analyze_screenshot", {"app": "Finder", "ocr": True, "annotate": False}))
        self.step("screenshot_diff", lambda: self.call(
            "screenshot_diff", {"before": "last", "tolerance": 12}))

        locate = self.step("visual_locate", lambda: self.call(
            "visual_locate", {"description": "File menu", "app": "Finder"}))
        self.require(locate.get("count", 0) >= 1, "visual_locate found nothing for File menu")

        # Calculator: click a digit, then wait for the display to show it.
        calc = self.step("get_app_state:Calculator", lambda: self.call(
            "get_app_state", {"app": "Calculator", "max_elements": 400, "include_screenshot": False}))
        button = self.find_element(calc.get("accessibility_tree"), title="1", role="button")
        click = self.step("click", lambda: self.call(
            "click", {"element_index": button["element_index"]}))
        self.require(click.get("success") is not False, "click failed")
        wait = self.step("wait_for", lambda: self.call(
            "wait_for", {"app": "Calculator", "text": "1", "timeout_ms": 5000}))
        self.require(wait.get("matched") is True, "wait_for did not see the digit")

        calc = self.call("get_app_state", {
            "app": "Calculator", "max_elements": 400, "include_screenshot": False})
        tree = calc.get("accessibility_tree") or {}
        clear_title = "All Clear" if self._has_title(tree, "All Clear") else "Clear"
        clear = self.find_element(tree, title=clear_title, role="button")
        action = self.step("perform_secondary_action", lambda: self.call(
            "perform_secondary_action",
            {"element_index": clear["element_index"], "action": "AXPress"}))
        self.require(action.get("success") is not False, "perform_secondary_action failed")

        self.step("press_key", lambda: self.call("press_key", {"key": "Escape"}))
        self.step("scroll", lambda: self.call(
            "scroll", {"direction": "down", "pages": 0.2, "x": 200, "y": 400,
                       "coordinate_space": "screen"}))
        self.step("drag", lambda: self.call(
            "drag", {"from_x": 200, "from_y": 400, "to_x": 215, "to_y": 415,
                     "coordinate_space": "screen", "duration": 0.2}))
        self.step("visual_click", lambda: self.call(
            "visual_click", {"description": "File menu", "app": "Finder"}))
        self.call("press_key", {"key": "Escape"})

        # TextEdit: create an untitled document, type, then undo everything.
        self.call("get_app_state", {"app": "TextEdit", "include_screenshot": False})
        self.call("press_key", {"key": "cmd+n"})
        time.sleep(0.6)
        textedit = self.call("get_app_state", {
            "app": "TextEdit", "max_elements": 500, "include_screenshot": False})
        area = self.find_element(textedit.get("accessibility_tree"), role="text area")
        typed = self.step("type_text", lambda: self.call(
            "type_text", {"text": "smoke 123"}))
        self.require(typed.get("success") is not False, "type_text failed")
        self.call("press_key", {"key": "cmd+z"})

        def set_value() -> dict:
            result = self.call("set_value",
                               {"element_index": area["element_index"], "value": "smoke"})
            self.call("press_key", {"key": "cmd+z"})
            return result
        self.step("set_value", set_value)

        client.close()

        self.step("summary", lambda: {
            "tools_exercised": len({r["tool"] for r in self.results}),
            "failures": [r["tool"] for r in self.results if not r["ok"]],
            "screenshot_present": screenshot_ok,
            "ocr_blocks": len(analyze.get("ocr", [])) if isinstance(analyze.get("ocr"), list) else None,
        })
        return self.results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default=os.environ.get("OPEN_CU_BACKEND", "macos"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    results = Smoke(args.backend).run()
    failures = [item for item in results if not item["ok"]]
    if args.json:
        print(json.dumps(results, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
