"""macOS permission checks for accessibility, screen recording and input.

The MCP server is usually launched by a host application (OpenCode, Codex,
Claude Desktop...). TCC attributes the permission to the *responsible* app, so
the status here is the status of that host, which is what matters: a black
screenshot with no error is the classic symptom of a missing Screen Recording
grant.
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
from typing import Any


def import_ax() -> Any:
    """Import the Accessibility bindings.

    PyObjC 13 moved every ``AX*`` symbol into ``ApplicationServices``. Older
    releases exposed them from ``Quartz``, and a few environments still ship
    them through ``HIServices``. Try all three.
    """
    for module_name in ("ApplicationServices", "HIServices", "Quartz"):
        try:
            module = __import__(module_name)
        except Exception:
            continue
        if getattr(module, "AXUIElementCreateApplication", None) is not None:
            return module
    return None


def _quartz() -> Any:
    try:
        import Quartz  # type: ignore
        return Quartz
    except Exception:
        return None


def accessibility_trusted() -> bool | None:
    """Return True/False for the Accessibility grant, None when unknowable."""
    ax = import_ax()
    if ax is None or getattr(ax, "AXIsProcessTrusted", None) is None:
        return None
    try:
        return bool(ax.AXIsProcessTrusted())
    except Exception:
        return None


def screen_recording_trusted() -> bool | None:
    """Return True/False for the Screen Recording grant, None when unknowable."""
    quartz = _quartz()
    if quartz is None or not hasattr(quartz, "CGPreflightScreenCaptureAccess"):
        return None
    try:
        return bool(quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return None


def request_screen_recording() -> bool:
    """Trigger the macOS Screen Recording prompt (first call only)."""
    quartz = _quartz()
    if quartz is None or not hasattr(quartz, "CGRequestScreenCaptureAccess"):
        return False
    try:
        return bool(quartz.CGRequestScreenCaptureAccess())
    except Exception:
        return False


def request_accessibility() -> bool:
    """Ask macOS to show the Accessibility prompt for this process."""
    ax = import_ax()
    if ax is None or not hasattr(ax, "AXIsProcessTrustedWithOptions"):
        return False
    try:
        return bool(ax.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True}))
    except Exception:
        return False


def input_monitoring_trusted() -> bool | None:
    """Best-effort Input Monitoring check (needed for global key taps, not AX)."""
    if platform.system() != "Darwin":
        return None
    try:
        import Quartz  # type: ignore

        if hasattr(Quartz, "CGPreflightListenEventAccess"):
            return bool(Quartz.CGPreflightListenEventAccess())
    except Exception:
        pass
    return None


def responsible_process() -> dict[str, Any]:
    """Describe the process whose TCC identity the user must grant."""
    info: dict[str, Any] = {
        "python": sys.executable,
        "pid": os.getpid(),
    }
    pump = os.environ.get("__CFBundleIdentifier")
    if pump:
        info["bundle_identifier"] = pump
    try:
        from AppKit import NSRunningApplication  # type: ignore

        app = NSRunningApplication.currentApplication()
        if app is not None:
            name = app.localizedName()
            if name:
                info["name"] = str(name)
            bundle = app.bundleIdentifier()
            if bundle:
                info["bundle_identifier"] = str(bundle)
    except Exception:
        pass
    info.setdefault("name", os.path.basename(sys.executable))
    return info


def automation_permission(app_name: str | None = None) -> dict[str, Any] | None:
    """Report Apple Events permission for a target app, when it can be queried."""
    if not app_name or platform.system() != "Darwin":
        return None
    script = (
        'tell application "System Events" to get name\n'
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script], capture_output=True, text=True, timeout=3, check=False
        )
        return {"ok": result.returncode == 0, "error": result.stderr.strip() or None}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def permissions_report() -> dict[str, Any]:
    """Full permission snapshot, safe to expose as a tool result."""
    ax = accessibility_trusted()
    screen = screen_recording_trusted()
    input_mon = input_monitoring_trusted()
    report: dict[str, Any] = {
        "platform": platform.platform(),
        "process": responsible_process(),
        "accessibility": {
            "granted": ax,
            "needed_for": "accessibility trees, element actions, keyboard/mouse control",
        },
        "screen_recording": {
            "granted": screen,
            "needed_for": "screenshots, OCR and visual_click (screenshots are black without it)",
        },
        "input_monitoring": {"granted": input_mon},
        "ready": bool(ax),
        "visual_ready": bool(ax) and bool(screen),
    }
    hints: list[str] = []
    if not ax:
        hints.append(
            "Enable Accessibility for the host app in System Settings > Privacy & Security > "
            "Accessibility, then restart the host app."
        )
    if screen is False:
        hints.append(
            "Enable Screen Recording for the host app in System Settings > Privacy & Security > "
            "Screen Recording, then restart the host app. Until then screenshots are black."
        )
    if hints:
        report["hints"] = hints
    return report
