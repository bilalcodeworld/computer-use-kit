from __future__ import annotations

import math
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from typing import Any

from ..display import screen_info
from ..permissions import accessibility_trusted, import_ax, screen_recording_trusted
from ..types import CachedElement, add_element, element_from_index, frame_center
from .base import ComputerBackend
from .input_utils import (
    KEY_ALIASES,
    capture_screenshot_png,
    normalize_button,
    perform_drag,
    perform_scroll,
    require_pyautogui,
    run_clipboard_paste,
)


def import_appkit() -> Any:
    try:
        import AppKit  # type: ignore

        return AppKit
    except Exception:
        return None


def import_quartz() -> Any:
    try:
        import Quartz  # type: ignore

        return Quartz
    except Exception:
        return None


def ax_const(name: str, fallback: str) -> str:
    for module in (import_ax(), import_quartz()):
        if module is not None:
            value = getattr(module, name, None)
            if value is not None:
                return str(value)
    return fallback


AX_CHILDREN = ax_const("kAXChildrenAttribute", "AXChildren")
AX_VISIBLE_CHILDREN = ax_const("kAXVisibleChildrenAttribute", "AXVisibleChildren")
AX_WINDOWS = ax_const("kAXWindowsAttribute", "AXWindows")
AX_FOCUSED_WINDOW = ax_const("kAXFocusedWindowAttribute", "AXFocusedWindow")
AX_MAIN_WINDOW = ax_const("kAXMainWindowAttribute", "AXMainWindow")
AX_MENU_BAR = ax_const("kAXMenuBarAttribute", "AXMenuBar")
AX_EXTRAS_MENU_BAR = ax_const("kAXExtrasMenuBarAttribute", "AXExtrasMenuBar")
AX_ROLE = ax_const("kAXRoleAttribute", "AXRole")
AX_ROLE_DESCRIPTION = ax_const("kAXRoleDescriptionAttribute", "AXRoleDescription")
AX_SUBROLE = ax_const("kAXSubroleAttribute", "AXSubrole")
AX_TITLE = ax_const("kAXTitleAttribute", "AXTitle")
AX_DESCRIPTION = ax_const("kAXDescriptionAttribute", "AXDescription")
AX_HELP = ax_const("kAXHelpAttribute", "AXHelp")
AX_VALUE = ax_const("kAXValueAttribute", "AXValue")
AX_PLACEHOLDER = ax_const("kAXPlaceholderValueAttribute", "AXPlaceholderValue")
AX_ENABLED = ax_const("kAXEnabledAttribute", "AXEnabled")
AX_FOCUSED = ax_const("kAXFocusedAttribute", "AXFocused")
AX_SELECTED = ax_const("kAXSelectedAttribute", "AXSelected")
AX_POSITION = ax_const("kAXPositionAttribute", "AXPosition")
AX_SIZE = ax_const("kAXSizeAttribute", "AXSize")
AX_IDENTIFIER = ax_const("kAXIdentifierAttribute", "AXIdentifier")
AX_URL = ax_const("kAXURLAttribute", "AXURL")
AX_PRESS = ax_const("kAXPressAction", "AXPress")
AX_RAISE = ax_const("kAXRaiseAction", "AXRaise")
AX_SHOW_MENU = ax_const("kAXShowMenuAction", "AXShowMenu")
AX_CONFIRM = ax_const("kAXConfirmAction", "AXConfirm")


def scalarize(value: Any, max_len: int = 400) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        # PyObjC NSNumber subclasses int but keeps its own __str__/attrs.
        return int(value) if type(value) is not int else value
    if isinstance(value, float):
        return float(value) if type(value) is not float else value
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, (str, os.PathLike)):
        text = str(value)
        return text if len(text) <= max_len else text[: max_len - 3] + "..."
    if isinstance(value, (list, tuple)):
        out = [scalarize(item, max_len=120) for item in value[:8]]
        if len(value) > 8:
            out.append(f"... {len(value) - 8} more")
        return out
    text = str(value)
    return text if len(text) <= max_len else text[: max_len - 3] + "..."


def ax_copy(element: Any, attribute: str) -> Any | None:
    ax = import_ax()
    if ax is None or element is None:
        return None
    try:
        result = ax.AXUIElementCopyAttributeValue(element, attribute, None)
    except Exception:
        return None
    if isinstance(result, tuple):
        if len(result) >= 2:
            err, value = result[0], result[1]
            return value if err == 0 else None
        return None
    return result


def ax_set(element: Any, attribute: str, value: Any) -> bool:
    ax = import_ax()
    if ax is None or element is None:
        return False
    try:
        result = ax.AXUIElementSetAttributeValue(element, attribute, value)
    except Exception:
        return False
    if isinstance(result, tuple):
        return bool(result and result[0] == 0)
    return result == 0 or result is None


def ax_actions(element: Any) -> list[str]:
    ax = import_ax()
    if ax is None or element is None:
        return []
    try:
        result = ax.AXUIElementCopyActionNames(element, None)
    except Exception:
        return []
    if isinstance(result, tuple):
        if len(result) >= 2 and result[0] == 0 and result[1] is not None:
            actions = [str(action) for action in ax_sequence(result[1])]
        else:
            return []
    else:
        actions = [str(action) for action in result or []]
    # AppKit sometimes reports responder selectors ("Name:Copy\nTarget:...")
    # instead of action names; those can never be performed.
    return [action for action in actions if "\n" not in action and not action.startswith("Name:")]


def ax_perform(element: Any, action: str) -> bool:
    ax = import_ax()
    if ax is None or element is None:
        return False
    try:
        result = ax.AXUIElementPerformAction(element, action)
    except Exception:
        return False
    if isinstance(result, tuple):
        return bool(result and result[0] == 0)
    return result == 0 or result is None


def ax_unpack_value(value: Any, kind_name: str) -> Any | None:
    ax = import_ax()
    if ax is None or value is None:
        return None
    kind = getattr(ax, kind_name, None)
    if kind is None:
        quartz = import_quartz()
        kind = getattr(quartz, kind_name, None) if quartz is not None else None
    if kind is None:
        return None
    try:
        result = ax.AXValueGetValue(value, kind, None)
    except TypeError:
        try:
            result = ax.AXValueGetValue(value, kind)
        except Exception:
            return None
    except Exception:
        return None
    if isinstance(result, tuple):
        if len(result) >= 2 and result[0]:
            return result[1]
        if len(result) == 1:
            return result[0]
        return None
    return result


def ax_sequence(value: Any) -> list[Any]:
    """Normalize PyObjC NSArray/CFArray results to a Python list.

    PyObjC returns ``__NSArrayM`` objects that support indexing and ``len`` but
    are *not* ``isinstance(value, list)``. Assuming a Python list silently
    produced empty accessibility trees for every AppKit app.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    try:
        return [value[index] for index in range(len(value))]
    except Exception:
        return [value]


def point_to_xy(point: Any) -> tuple[float, float] | None:
    if point is None:
        return None
    if hasattr(point, "x") and hasattr(point, "y"):
        return float(point.x), float(point.y)
    if isinstance(point, (list, tuple)) and len(point) >= 2:
        return float(point[0]), float(point[1])
    return None


def size_to_wh(size: Any) -> tuple[float, float] | None:
    if size is None:
        return None
    if hasattr(size, "width") and hasattr(size, "height"):
        return float(size.width), float(size.height)
    if isinstance(size, (list, tuple)) and len(size) >= 2:
        return float(size[0]), float(size[1])
    return None


def ax_frame(element: Any) -> dict[str, float] | None:
    pos = point_to_xy(ax_unpack_value(ax_copy(element, AX_POSITION), "kAXValueCGPointType"))
    size = size_to_wh(ax_unpack_value(ax_copy(element, AX_SIZE), "kAXValueCGSizeType"))
    if pos is None or size is None:
        return None
    x, y = pos
    width, height = size
    if width <= 0 or height <= 0:
        return None
    return {
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "center_x": round(x + width / 2, 2),
        "center_y": round(y + height / 2, 2),
    }


def is_ax_trusted() -> bool | None:
    return accessibility_trusted()


def is_screen_recording_trusted() -> bool | None:
    return screen_recording_trusted()


def _window_stack() -> list[dict[str, Any]]:
    """On-screen windows ordered front-to-back.

    macOS 27's ``NSWorkspace.frontmostApplication`` and
    ``NSRunningApplication.isActive`` report system agents (loginwindow,
    Universal Control) even when a normal app owns the front window, so window
    stacking is the only reliable "who is in front" signal.
    """
    quartz = import_quartz()
    if quartz is None:
        return []
    try:
        infos = quartz.CGWindowListCopyWindowInfo(
            getattr(quartz, "kCGWindowListOptionOnScreenOnly", 1)
            | getattr(quartz, "kCGWindowListExcludeDesktopElements", 16),
            getattr(quartz, "kCGNullWindowID", 0),
        )
    except Exception:
        return []
    stack = []
    for info in infos or []:
        bounds = info.get("kCGWindowBounds") or {}
        area = float(bounds.get("Width", 0)) * float(bounds.get("Height", 0))
        stack.append(
            {
                "pid": int(info.get("kCGWindowOwnerPID") or 0),
                "name": info.get("kCGWindowOwnerName"),
                "layer": int(info.get("kCGWindowLayer") or 0),
                "area": area,
                "title": info.get("kCGWindowName"),
                "bounds": bounds,
            }
        )
    return stack


def _frontmost_pid() -> int | None:
    for window in _window_stack():
        if window["layer"] == 0 and window["area"] > 2000 and window["pid"]:
            return window["pid"]
    return None


def _frontmost_name() -> str | None:
    for window in _window_stack():
        if window["layer"] == 0 and window["area"] > 2000 and window["pid"]:
            return str(window["name"]) if window["name"] else None
    return None


def _onscreen_window_count(pid: int) -> int:
    return sum(1 for window in _window_stack() if window["pid"] == int(pid) and window["layer"] == 0)


def _ns_frontmost_pid() -> int | None:
    appkit = import_appkit()
    if appkit is None:
        return None
    with suppress(Exception):
        app = appkit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is not None:
            return int(app.processIdentifier())
    return None


def _is_regular_app(pid: int) -> bool:
    appkit = import_appkit()
    if appkit is None:
        return False
    with suppress(Exception):
        app = appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if app is not None:
            return int(app.activationPolicy()) == 0
    return False


def _effective_frontmost_pid() -> int | None:
    """Frontmost app, including windowless apps that own the menu bar.

    CGWindowList is authoritative while an app has a normal window, but apps
    like Preview with no open document never appear in layer 0. For those,
    NSWorkspace's frontmostApplication is the only signal, so use it when the
    reported app has no on-screen window of its own.
    """
    cg_pid = _frontmost_pid()
    ns_pid = _ns_frontmost_pid()
    if (ns_pid and ns_pid != cg_pid and _onscreen_window_count(ns_pid) == 0
            and _is_regular_app(ns_pid)):
        return ns_pid
    return cg_pid


def _is_frontmost(pid: int) -> bool:
    return _effective_frontmost_pid() == int(pid)


def _app_record(app: Any, frontmost_pid: int | None) -> dict[str, Any] | None:
    name = app.localizedName()
    bundle_id = app.bundleIdentifier()
    pid = int(app.processIdentifier())
    if not name and not bundle_id:
        return None
    launch_date = app.launchDate()
    policy = None
    with suppress(Exception):
        policy = int(app.activationPolicy())
    record: dict[str, Any] = {
        "name": str(name) if name else str(bundle_id),
        "bundleIdentifier": str(bundle_id) if bundle_id else None,
        "pid": pid,
        "running": True,
        "active": pid == frontmost_pid,
        "hidden": bool(app.isHidden()) if hasattr(app, "isHidden") else False,
        "launchDate": str(launch_date) if launch_date is not None else None,
        "activationPolicy": {0: "regular", 1: "accessory", 2: "prohibited"}.get(policy, policy),
        "source": "NSWorkspace",
    }
    with suppress(Exception):
        url = app.bundleURL()
        if url is not None:
            record["path"] = str(url.path())
    return record


def _running_apps(include_background: bool = False) -> list[dict[str, Any]]:
    """List user-facing running apps (regular activation policy by default).

    Without the policy filter this returns ~60 launchd daemons, Dock extras and
    helper processes, which is useless to an agent and buries the real apps.
    """
    appkit = import_appkit()
    if appkit is None:
        return _running_apps_from_cgwindows()
    frontmost = _effective_frontmost_pid()
    apps: list[dict[str, Any]] = []
    try:
        for app in appkit.NSWorkspace.sharedWorkspace().runningApplications():
            record = _app_record(app, frontmost)
            if record is None:
                continue
            if not include_background and record.get("activationPolicy") not in ("regular", None):
                continue
            apps.append(record)
    except Exception:
        return _running_apps_from_cgwindows()
    if not apps:
        return _running_apps_from_cgwindows()
    apps.sort(key=lambda item: (not item.get("active", False), (item.get("name") or "").lower()))
    return apps


def _running_apps_from_cgwindows() -> list[dict[str, Any]]:
    quartz = import_quartz()
    if quartz is None:
        return []
    try:
        infos = quartz.CGWindowListCopyWindowInfo(
            getattr(quartz, "kCGWindowListOptionOnScreenOnly", 1),
            getattr(quartz, "kCGNullWindowID", 0),
        )
    except Exception:
        return []
    if not infos:
        return []
    frontmost = _effective_frontmost_pid()
    by_pid: dict[int, dict[str, Any]] = {}
    for info in infos:
        name = info.get("kCGWindowOwnerName")
        pid = info.get("kCGWindowOwnerPID")
        if not name or pid is None:
            continue
        pid_int = int(pid)
        item = by_pid.setdefault(
            pid_int,
            {
                "name": str(name),
                "bundleIdentifier": None,
                "pid": pid_int,
                "running": True,
                "active": pid_int == frontmost,
                "windowCount": 0,
                "source": "CGWindowList",
            },
        )
        item["windowCount"] += 1
    return list(by_pid.values())


def _running_apps_from_osascript() -> list[dict[str, Any]]:
    script = (
        'tell application "System Events" to get name of every process whose background only is false'
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script], capture_output=True, text=True, timeout=4, check=False
        )
    except Exception:
        return []
    names = [part.strip() for part in re.split(r",|\n", result.stdout) if part.strip()]
    frontmost = _frontmost_name()
    return [
        {"name": name, "bundleIdentifier": None, "running": True, "active": name == frontmost, "source": "osascript"}
        for name in names
    ]


def _running_apps_from_ps() -> list[dict[str, Any]]:
    try:
        result = subprocess.run(
            ["ps", "-axo", "pid=,comm="], capture_output=True, text=True, timeout=4, check=False
        )
    except Exception:
        return []
    apps = []
    seen: set[tuple[int, str]] = set()
    for line in result.stdout.splitlines():
        match = re.match(r"\s*(\d+)\s+(.+?\.app)/Contents/MacOS/(.+)$", line)
        if not match:
            continue
        pid = int(match.group(1))
        app_path = match.group(2)
        executable = match.group(3)
        name = Path(app_path).stem or executable
        key = (pid, name)
        if key in seen:
            continue
        seen.add(key)
        apps.append(
            {
                "name": name,
                "bundleIdentifier": None,
                "pid": pid,
                "path": app_path,
                "running": True,
                "active": False,
                "source": "ps",
            }
        )
    return apps


_installed_cache: tuple[float, list[dict[str, Any]]] | None = None
_recent_cache: dict[int, tuple[float, list[dict[str, Any]]]] = {}


def _bundle_info(path: str) -> dict[str, Any]:
    """Read name/bundle id from an app bundle without launching it."""
    name = Path(path).stem
    bundle_id = None
    plist = Path(path) / "Contents" / "Info.plist"
    try:
        import plistlib

        with open(plist, "rb") as handle:
            data = plistlib.load(handle)
        display = data.get("CFBundleDisplayName") or data.get("CFBundleName")
        if display:
            name = str(display)
        if data.get("CFBundleIdentifier"):
            bundle_id = str(data["CFBundleIdentifier"])
    except Exception:
        pass
    return {"name": name, "bundleIdentifier": bundle_id, "path": path}


def _installed_apps(limit: int = 500) -> list[dict[str, Any]]:
    global _installed_cache
    now = time.monotonic()
    if _installed_cache and now - _installed_cache[0] < 120:
        return _installed_cache[1]

    paths: list[str] = []
    try:
        result = subprocess.run(
            ["mdfind", "kMDItemContentType == 'com.apple.application-bundle'"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        paths = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except Exception:
        paths = []
    if not paths:
        roots = [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]
        for root in roots:
            if not root.exists():
                continue
            paths.extend(str(p) for p in root.rglob("*.app"))

    seen: set[str] = set()
    apps: list[dict[str, Any]] = []
    for path in paths:
        if not path.endswith(".app") or path in seen:
            continue
        seen.add(path)
        info = _bundle_info(path)
        info.update({"running": False, "source": "Spotlight"})
        apps.append(info)
        if len(apps) >= limit:
            break
    apps.sort(key=lambda item: (item.get("name") or "").lower())
    _installed_cache = (now, apps)
    return apps


def _recent_apps(days: int = 14, limit: int = 40) -> list[dict[str, Any]]:
    days = max(1, int(days))
    now = time.monotonic()
    cached = _recent_cache.get(days)
    if cached and now - cached[0] < 120:
        return cached[1]

    query = (
        'kMDItemContentType == "com.apple.application-bundle" '
        f"&& kMDItemLastUsedDate >= $time.now(-{days * 24 * 60 * 60})"
    )
    try:
        result = subprocess.run(
            ["mdfind", query], capture_output=True, text=True, timeout=6, check=False
        )
    except Exception:
        return []
    paths = [line.strip() for line in result.stdout.splitlines() if line.strip()][:limit]

    def metadata(path: str) -> dict[str, Any]:
        info = _bundle_info(path)
        try:
            meta = subprocess.run(
                [
                    "mdls", "-raw",
                    "-name", "kMDItemLastUsedDate",
                    "-name", "kMDItemUseCount",
                    path,
                ],
                capture_output=True, text=True, timeout=2, check=False,
            )
            # mdls -raw with several -name flags joins values with NUL, not newlines.
            parts = [part.strip() for part in re.split(r"[\0\n]", meta.stdout) if part.strip()]
        except Exception:
            parts = []
        info["lastUsed"] = parts[0] if len(parts) >= 1 and parts[0] != "(null)" else None
        info["usageFrequency"] = parts[1] if len(parts) >= 2 and parts[1] != "(null)" else None
        info.update({"running": False, "source": "Spotlight"})
        return info

    apps: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for info in pool.map(metadata, paths):
            apps.append(info)
    apps.sort(key=lambda item: (item.get("name") or "").lower())
    _recent_cache[days] = (now, apps)
    return apps


def _merge_app_lists(running: list[dict[str, Any]], recent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}

    def key(item: dict[str, Any]) -> str:
        return (item.get("bundleIdentifier") or item.get("name") or item.get("path") or "").lower()

    for item in recent:
        merged[key(item)] = dict(item)
    for item in running:
        existing = merged.get(key(item))
        if existing is None:
            # A running app may be keyed by name when its bundle id is hidden.
            by_name = next(
                (k for k, v in merged.items() if (v.get("name") or "").lower() == (item.get("name") or "").lower()),
                None,
            )
            existing = merged.get(by_name) if by_name else None
        record = dict(existing or {})
        record.update({field: value for field, value in item.items() if value is not None})
        record["running"] = True
        merged[key(record)] = record
        if existing is not None:
            for stale_key in [k for k, v in merged.items() if v is existing]:
                merged.pop(stale_key, None)

    return sorted(
        merged.values(),
        key=lambda item: (not item.get("running", False), (item.get("name") or "").lower()),
    )


def _app_match_score(app: dict[str, Any], needle: str) -> int:
    name = (app.get("name") or "").lower()
    bundle = (app.get("bundleIdentifier") or "").lower()
    path = (app.get("path") or "").lower()
    stem = Path(path).stem.lower() if path else ""
    if needle in (name, bundle, stem):
        return 100
    if needle in name or needle in bundle or needle in stem:
        return 60
    if name.startswith(needle) or bundle.startswith(needle) or stem.startswith(needle):
        return 50
    needle_parts = [part for part in re.split(r"[\s._-]+", needle) if part]
    haystack = f"{name} {bundle} {stem}"
    if needle_parts and all(part in haystack for part in needle_parts):
        return 40
    return 0


def _find_running_app(app_name: str, include_background: bool = False) -> dict[str, Any] | None:
    needle = app_name.lower().strip()
    if not needle:
        return None
    apps = _running_apps(include_background=include_background)
    scored = [(_app_match_score(app, needle), app) for app in apps]
    scored = [(score, app) for score, app in scored if score > 0]
    if not scored:
        return None
    scored.sort(key=lambda pair: (pair[0], pair[1].get("active", False)), reverse=True)
    return scored[0][1]


def _pid_from_osascript(app_name: str) -> int | None:
    escaped = app_name.replace("\\", "\\\\").replace('"', '\\"')
    script = f'''
    tell application "System Events"
      set candidateProcesses to application processes whose bundle identifier is "{escaped}"
      if (count of candidateProcesses) is 0 then
        set candidateProcesses to application processes whose name is "{escaped}"
      end if
      if (count of candidateProcesses) is greater than 0 then
        return unix id of item 1 of candidateProcesses
      end if
    end tell
    '''
    try:
        result = subprocess.run(
            ["osascript", "-e", script], capture_output=True, text=True, timeout=4, check=False
        )
    except Exception:
        return None
    text = result.stdout.strip()
    return int(text) if text.isdigit() else None


def _wait_for_app(app_name: str, timeout: float = 8.0) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app = _find_running_app(app_name, include_background=True)
        if app is not None:
            return app
        time.sleep(0.2)
    return None


def _activate(app: dict[str, Any], app_name: str) -> bool:
    """Best-effort foregrounding. Returns True when the app is frontmost."""
    appkit = import_appkit()
    pid = app.get("pid")
    if pid is None:
        return False
    if _is_frontmost(int(pid)):
        return True

    if appkit is not None:
        with suppress(Exception):
            running_app = appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
            if running_app is not None:
                if running_app.isHidden():
                    running_app.unhide()
                options = getattr(appkit, "NSApplicationActivateIgnoringOtherApps", 1)
                running_app.activateWithOptions_(options)
                for _ in range(6):
                    if _is_frontmost(int(pid)):
                        return True
                    time.sleep(0.1)

    bundle_id = app.get("bundleIdentifier")
    path = app.get("path")
    commands: list[list[str]] = []
    if bundle_id:
        commands.append(["open", "-b", str(bundle_id)])
    if path:
        commands.append(["open", str(path)])
    if not bundle_id and not path:
        commands.append(["open", "-a", app_name])
    for command in commands:
        with suppress(Exception):
            subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
        for _ in range(10):
            if _is_frontmost(int(pid)):
                return True
            time.sleep(0.1)

    # AppleScript activation is allowed for automation-enabled apps and is a
    # useful third path when Launch Services refuses to raise a background app.
    target = bundle_id or app_name
    with suppress(Exception):
        subprocess.run(
            ["osascript", "-e", f'tell application id "{target}" to activate'],
            capture_output=True, text=True, timeout=5, check=False,
        )
    for _ in range(10):
        if _is_frontmost(int(pid)):
            return True
        time.sleep(0.1)
    # Menu-bar-only apps never own a layer-0 window, so there is nothing to
    # verify; the activation commands above either worked or silently no-oped.
    return _onscreen_window_count(int(pid)) == 0


def _launch_or_activate_app(app_name: str) -> dict[str, Any]:
    app = _find_running_app(app_name)
    if app is None:
        if app_name.endswith(".app") or "/" in app_name:
            command = ["open", app_name]
        elif re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+", app_name):
            command = ["open", "-b", app_name]
        else:
            command = ["open", "-a", app_name]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or f"Could not launch app {app_name!r}"
            raise RuntimeError(detail)
        app = _wait_for_app(app_name)
        if app is None:
            app = _wait_for_app(Path(app_name).stem if "/" in app_name else app_name)

    if app is None:
        pid = _pid_from_osascript(app_name)
        if pid is None:
            raise RuntimeError(f"Could not find or launch app {app_name!r}")
        app = {
            "name": app_name,
            "bundleIdentifier": app_name if "." in app_name else None,
            "pid": pid,
            "running": True,
            "active": False,
            "source": "pid-fallback",
        }

    frontmost = _activate(app, app_name)
    refreshed = _find_running_app(str(app.get("bundleIdentifier") or app_name), include_background=True)
    if refreshed is not None:
        app = refreshed
    app["active"] = _is_frontmost(int(app.get("pid") or -1))
    app["frontmost"] = frontmost or app["active"]
    # Activation can succeed before the app draws its first window (Safari,
    # Chrome, Electron apps). Wait briefly so callers get a usable tree.
    deadline = time.monotonic() + 2.5
    while not app["active"] and time.monotonic() < deadline:
        time.sleep(0.15)
        app["active"] = _is_frontmost(int(app.get("pid") or -1))
        app["frontmost"] = frontmost or app["active"]
    app["frontmostApp"] = _frontmost_name()
    if not app["frontmost"]:
        raise RuntimeError(
            f"App {app_name!r} is running (pid {app.get('pid')}), but macOS kept "
            f"{app.get('frontmostApp')!r} in the foreground. Another window may be modal or the "
            "display may be asleep; bring the app forward manually and retry."
        )
    return app


def _app_ax_element(pid: int) -> Any | None:
    ax = import_ax()
    if ax is None:
        return None
    try:
        element = ax.AXUIElementCreateApplication(pid)
    except Exception:
        return None
    if element is None:
        return None
    with suppress(Exception):
        if hasattr(ax, "AXUIElementSetMessagingTimeout"):
            ax.AXUIElementSetMessagingTimeout(element, 2.0)
    return element


def _element_key(element: Any) -> tuple[Any, ...]:
    """Stable identity for deduplicating AX wrappers that point at one element."""
    role = scalarize(ax_copy(element, AX_ROLE))
    title = scalarize(ax_copy(element, AX_TITLE)) or scalarize(ax_copy(element, AX_DESCRIPTION))
    frame = ax_frame(element) or {}
    return (
        role,
        title,
        round(float(frame.get("x", 0))),
        round(float(frame.get("y", 0))),
        round(float(frame.get("width", 0))),
        round(float(frame.get("height", 0))),
    )


def _dedupe_elements(elements: list[Any]) -> list[Any]:
    seen: set[tuple[Any, ...]] = set()
    unique: list[Any] = []
    for element in elements:
        key = _element_key(element)
        if key in seen:
            continue
        seen.add(key)
        unique.append(element)
    return unique


def _window_elements(app_element: Any) -> list[Any]:
    windows = [window for window in ax_sequence(ax_copy(app_element, AX_WINDOWS))
               if ax_copy(window, AX_ROLE) is not None]
    windows = _dedupe_elements(windows)
    focused = ax_copy(app_element, AX_FOCUSED_WINDOW)
    if focused is not None and ax_copy(focused, AX_ROLE) is not None:
        if _element_key(focused) not in {_element_key(window) for window in windows}:
            windows.insert(0, focused)
    return windows


def _window_elements_ready(app_element: Any, timeout: float = 1.2) -> list[Any]:
    """Window list that tolerates the gap between activation and first paint."""
    windows = _window_elements(app_element)
    deadline = time.monotonic() + timeout
    while not windows and time.monotonic() < deadline:
        time.sleep(0.15)
        windows = _window_elements(app_element)
    return windows


def _window_info(window: Any, index: int) -> dict[str, Any]:
    return {
        "index": index,
        "title": scalarize(ax_copy(window, AX_TITLE)),
        "role": scalarize(ax_copy(window, AX_ROLE)),
        "subrole": scalarize(ax_copy(window, AX_SUBROLE)),
        "frame": ax_frame(window),
        "main": bool(ax_copy(window, ax_const("kAXMainAttribute", "AXMain"))),
        "focused": bool(ax_copy(window, AX_FOCUSED)),
    }


def _child_elements(element: Any) -> list[Any]:
    children: list[Any] = []
    for attribute in (AX_CHILDREN, AX_VISIBLE_CHILDREN):
        children.extend(ax_sequence(ax_copy(element, attribute)))
    return _dedupe_elements(children)


def _build_accessibility_tree(
    element: Any,
    app_name: str,
    *,
    max_depth: int,
    max_elements: int,
    depth: int = 0,
    window_label: str | None = None,
    counter: list[int] | None = None,
) -> dict[str, Any] | None:
    if element is None:
        return None
    counter = counter if counter is not None else [0]
    if counter[0] >= max_elements:
        return None

    role = scalarize(ax_copy(element, AX_ROLE))
    title = scalarize(ax_copy(element, AX_TITLE))
    description = scalarize(ax_copy(element, AX_DESCRIPTION))
    value = scalarize(ax_copy(element, AX_VALUE))
    frame = ax_frame(element)
    label = title or description

    cached = CachedElement(
        element=element,
        frame=frame,
        app=app_name,
        role=str(role) if role is not None else None,
        title=str(label) if label is not None else None,
        value=str(value) if isinstance(value, (str, int, float)) else None,
        window=window_label,
    )
    element_index = add_element(cached)
    counter[0] += 1

    node: dict[str, Any] = {"element_index": element_index}
    fields = {
        "role": role,
        "subrole": scalarize(ax_copy(element, AX_SUBROLE)),
        # Many AppKit apps expose only AXDescription (e.g. Calculator digits,
        # toolbar glyphs). Agents need that accessible name as ``title``.
        "title": label,
        "description": description,
        "roleDescription": scalarize(ax_copy(element, AX_ROLE_DESCRIPTION)),
        "identifier": scalarize(ax_copy(element, AX_IDENTIFIER)),
        "help": scalarize(ax_copy(element, AX_HELP)),
        "value": scalarize(ax_copy(element, AX_VALUE)),
        "placeholder": scalarize(ax_copy(element, AX_PLACEHOLDER)),
        "url": scalarize(ax_copy(element, AX_URL), max_len=300),
        "enabled": scalarize(ax_copy(element, AX_ENABLED)),
        "focused": scalarize(ax_copy(element, AX_FOCUSED)),
        "selected": scalarize(ax_copy(element, AX_SELECTED)),
        "frame": frame,
    }
    if window_label:
        node["window"] = window_label
    for key, value in fields.items():
        if value not in (None, "", [], {}):
            node[key] = value

    actions = ax_actions(element)
    if actions:
        node["actions"] = actions

    if depth < max_depth and counter[0] < max_elements:
        children = []
        for child in _child_elements(element):
            child_node = _build_accessibility_tree(
                child,
                app_name,
                max_depth=max_depth,
                max_elements=max_elements,
                depth=depth + 1,
                window_label=window_label,
                counter=counter,
            )
            if child_node is not None:
                children.append(child_node)
            if counter[0] >= max_elements:
                break
        if children:
            node["children"] = children

    return node


MODIFIER_ALIASES = {
    "super": "command",
    "cmd": "command",
    "command": "command",
    "meta": "command",
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "opt": "alt",
    "shift": "shift",
    "fn": "fn",
}

#: Human spellings that differ from pyautogui's key names.
EXTRA_KEY_ALIASES = {
    "return": "enter",
    "escape": "esc",
    "del": "delete",
    "backspace": "backspace",
    "page_up": "pageup",
    "page_down": "pagedown",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "spacebar": "space",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "forwarddelete": "fwddelete",
    "forward_delete": "fwddelete",
    "volume_up": "volumeup",
    "volume_down": "volumedown",
    "volume_mute": "volumemute",
    "print_screen": "printscreen",
}


def normalize_key_token(token: str) -> str:
    token = token.strip()
    if not token:
        return ""
    lowered = token.lower().replace("-", "_")
    if lowered.startswith("kp_") and lowered[3:].isdigit():
        return lowered[3:]
    return MODIFIER_ALIASES.get(lowered) or EXTRA_KEY_ALIASES.get(lowered) or KEY_ALIASES.get(lowered) or lowered


def parse_key_combination(key: str) -> list[str]:
    parts = [normalize_key_token(part) for part in re.split(r"[+\s]+", key) if part.strip()]
    return [part for part in parts if part]


def _press_key_sequence(key: str) -> None:
    pyautogui = require_pyautogui()
    parts = parse_key_combination(key)
    if not parts:
        raise RuntimeError("key must not be empty")
    valid = set(getattr(pyautogui, "KEYBOARD_KEYS", []))
    for part in parts:
        if valid and part not in valid:
            raise RuntimeError(f"Unknown key {part!r}. Valid examples: command, shift, alt, ctrl, enter, tab, esc, up, f5.")
    if len(parts) == 1:
        pyautogui.press(parts[0])
        return
    modifiers = [part for part in parts[:-1] if part in {"command", "ctrl", "alt", "shift", "fn"}]
    key_name = parts[-1]
    try:
        for modifier in modifiers:
            pyautogui.keyDown(modifier)
        pyautogui.press(key_name)
    finally:
        for modifier in reversed(modifiers):
            pyautogui.keyUp(modifier)


def _type_literal_text(text: str) -> str:
    if not text:
        return "noop"
    pyautogui = require_pyautogui()
    # Short ASCII text is fine through synthetic key events. Everything else
    # (unicode, newlines, long text) goes through the clipboard: pyautogui.write
    # only handles single key codes and is very slow for long strings.
    if len(text) <= 120 and all(32 <= ord(char) <= 126 for char in text):
        pyautogui.write(text, interval=0.005)
        return "keyboard"
    run_clipboard_paste(text)
    return "clipboard-paste"


def _normalize_ax_action(action: str, available: list[str]) -> str:
    if not action:
        raise RuntimeError("action is required")
    if action in available:
        return action
    normalized = action.lower().replace("_", "").replace("-", "")
    if normalized.startswith("ax"):
        normalized = normalized[2:]
    for candidate in available:
        stripped = candidate.lower().removeprefix("ax").replace("_", "").replace("-", "")
        if normalized == stripped or normalized == candidate.lower():
            return candidate
    for candidate in available:
        if normalized in candidate.lower().replace("_", "").replace("-", ""):
            return candidate
    fallback = "AX" + action[:1].upper() + action[1:]
    if fallback in available:
        return fallback
    raise RuntimeError(f"Action {action!r} is not available. Available actions: {available}")


class MacOSBackend(ComputerBackend):
    name = "macos"

    # -- app discovery -------------------------------------------------
    def list_apps(self, **kwargs) -> list[dict[str, Any]]:
        days = int(kwargs.get("recent_days", 14))
        include_recent = bool(kwargs.get("include_recent", True))
        include_installed = bool(kwargs.get("include_installed", False))
        include_background = bool(kwargs.get("include_background", False))
        query = str(kwargs.get("query") or "").strip().lower()
        limit = int(kwargs.get("limit", 200))

        running = _running_apps(include_background=include_background)
        recent = _recent_apps(days=days) if include_recent else []
        installed = _installed_apps() if include_installed or (not running and not recent) else []
        apps = _merge_app_lists(running, recent + installed)
        if query:
            apps = [
                app for app in apps
                if query in (app.get("name") or "").lower()
                or query in (app.get("bundleIdentifier") or "").lower()
                or query in (app.get("path") or "").lower()
            ]
        return apps[:limit]

    def activate_or_launch_app(self, app_name: str) -> dict[str, Any]:
        return _launch_or_activate_app(app_name)

    # -- screenshot ----------------------------------------------------
    def capture_screenshot(self, **kwargs) -> tuple[str, int, int, str]:
        return capture_screenshot_png()

    def screen_size(self) -> dict[str, int]:
        info = screen_info()
        main = next((display for display in info["displays"] if display.get("main")), None)
        if main is None:
            return {"width": 0, "height": 0}
        return {"width": int(main["width"]), "height": int(main["height"])}

    def get_screen_info(self) -> dict[str, Any]:
        info = screen_info()
        info["main_display"] = next((d for d in info["displays"] if d.get("main")), None)
        return info

    def get_permissions(self) -> dict[str, Any]:
        from ..permissions import permissions_report

        return permissions_report()

    # -- accessibility tree -------------------------------------------
    def get_windows(self, app_name: str, pid: int) -> list[dict[str, Any]]:
        app_element = _app_ax_element(pid)
        if app_element is None:
            raise RuntimeError(
                f"Could not connect to {app_name!r} through the Accessibility API. "
                "Check that Accessibility permission is granted."
            )
        windows = _window_elements_ready(app_element)
        if not windows:
            # Some apps expose UI directly on the application element.
            children = _child_elements(app_element)
            windows = [child for child in children if "window" in str(ax_copy(child, AX_ROLE)).lower()]
        return [_window_info(window, index) for index, window in enumerate(windows)]

    def get_accessibility_tree(self, app_name: str, pid: int, **kwargs) -> dict[str, Any] | None:
        max_depth = int(kwargs.get("max_depth", 7))
        max_elements = int(kwargs.get("max_elements", 200))
        window_index = kwargs.get("window_index")
        include_menubar = bool(kwargs.get("include_menubar", True))

        app_element = _app_ax_element(pid)
        if app_element is None:
            raise RuntimeError(
                f"Could not connect to {app_name!r} through the Accessibility API. "
                "Grant Accessibility permission to the host app and retry."
            )

        windows = _window_elements_ready(app_element)
        if window_index is not None:
            try:
                windows = [windows[int(window_index)]]
            except (IndexError, ValueError, TypeError):
                raise RuntimeError(
                    f"window_index {window_index!r} is out of range; app has {len(windows)} window(s)."
                ) from None

        counter = [0]
        app_frame = ax_frame(app_element)
        role = scalarize(ax_copy(app_element, AX_ROLE)) or "AXApplication"
        root_cached = CachedElement(
            element=app_element,
            frame=app_frame,
            app=app_name,
            role=str(role),
            title=app_name,
            window=None,
        )
        root_index = add_element(root_cached)
        counter[0] += 1
        root: dict[str, Any] = {
            "element_index": root_index,
            "role": role,
            "title": app_name,
            "pid": pid,
            "windowCount": len(windows),
        }
        if app_frame:
            root["frame"] = app_frame

        children: list[dict[str, Any]] = []
        for index, window in enumerate(windows):
            label = scalarize(ax_copy(window, AX_TITLE)) or f"window {index}"
            node = _build_accessibility_tree(
                window,
                app_name,
                max_depth=max_depth,
                max_elements=max_elements,
                depth=1,
                window_label=str(label),
                counter=counter,
            )
            if node is not None:
                node["windowIndex"] = index
                children.append(node)
            if counter[0] >= max_elements:
                break

        if not children:
            # No windows (menu-bar-only app, or a windowless state). Walk the
            # application element so menus and status items remain reachable.
            for child in _child_elements(app_element):
                node = _build_accessibility_tree(
                    child,
                    app_name,
                    max_depth=max_depth,
                    max_elements=max_elements,
                    depth=1,
                    window_label=None,
                    counter=counter,
                )
                if node is not None:
                    children.append(node)
                if counter[0] >= max_elements:
                    break

        if include_menubar and counter[0] < max_elements:
            menu_bar = ax_copy(app_element, AX_MENU_BAR)
            if menu_bar is not None:
                menu_node = _build_accessibility_tree(
                    menu_bar,
                    app_name,
                    max_depth=min(3, max_depth),
                    max_elements=max_elements,
                    depth=1,
                    window_label="menu bar",
                    counter=counter,
                )
                if menu_node is not None:
                    menu_node["menuBar"] = True
                    children.append(menu_node)

        if children:
            root["children"] = children
        root["truncated"] = counter[0] >= max_elements
        root["elementCount"] = counter[0]
        return root

    def focus_window(self, app_name: str, pid: int, window_index: int = 0, title: str | None = None) -> dict[str, Any]:
        app_element = _app_ax_element(pid)
        if app_element is None:
            raise RuntimeError(f"Could not connect to {app_name!r}.")
        windows = _window_elements(app_element)
        target = None
        if title:
            for window in windows:
                if str(ax_copy(window, AX_TITLE) or "").lower() == title.lower():
                    target = window
                    break
        if target is None:
            try:
                target = windows[int(window_index)]
            except (IndexError, ValueError, TypeError):
                raise RuntimeError(
                    f"window_index {window_index!r} is out of range; app has {len(windows)} window(s)."
                ) from None
        if not ax_perform(target, AX_RAISE):
            with suppress(Exception):
                ax_set(target, ax_const("kAXMainAttribute", "AXMain"), True)
        _activate(_find_running_app(app_name, include_background=True) or {"pid": pid}, app_name)
        return {"success": True, "window": _window_info(target, int(window_index))}

    # -- actions -------------------------------------------------------
    def click(self, element_index: str | None, x: int | None, y: int | None, **kwargs) -> dict[str, Any]:
        from ..display import pixel_to_point

        button = normalize_button(str(kwargs.get("mouse_button", "left")))
        click_count = int(kwargs.get("click_count", 1))
        space = str(kwargs.get("coordinate_space", "screenshot"))

        if element_index is not None and x is None and y is None:
            cached = element_from_index(str(element_index))
            from ..types import is_pressable_role

            if (
                button == "left"
                and click_count == 1
                and is_pressable_role(cached.role)
                and AX_PRESS in ax_actions(cached.element)
                and ax_perform(cached.element, AX_PRESS)
            ):
                return {"success": True, "method": "AXPress", "element_index": str(element_index)}
            cx, cy = frame_center(cached.frame)
        else:
            if x is None or y is None:
                raise RuntimeError("click requires either element_index or both x and y")
            if space == "screenshot":
                px, py = pixel_to_point(float(x), float(y))
            elif space == "screen":
                px, py = float(x), float(y)
            else:
                raise RuntimeError("coordinate_space must be 'screenshot' or 'screen'")
            cx, cy = int(round(px)), int(round(py))

        pyautogui = require_pyautogui()
        pyautogui.click(x=cx, y=cy, clicks=max(click_count, 1), button=button, interval=0.08)
        return {"success": True, "method": "mouse", "x": cx, "y": cy, "button": button, "click_count": click_count}

    def drag(self, from_x: int, from_y: int, to_x: int, to_y: int, **kwargs) -> dict[str, Any]:
        from ..display import pixel_to_point

        duration = float(kwargs.get("duration", 0.35))
        space = str(kwargs.get("coordinate_space", "screenshot"))
        if space == "screenshot":
            from_point = pixel_to_point(float(from_x), float(from_y))
            to_point = pixel_to_point(float(to_x), float(to_y))
            from_x, from_y = int(round(from_point[0])), int(round(from_point[1]))
            to_x, to_y = int(round(to_point[0])), int(round(to_point[1]))
        perform_drag(from_x, from_y, to_x, to_y, duration=duration)
        return {"success": True, "from": [from_x, from_y], "to": [to_x, to_y], "duration": duration}

    def press_key(self, key: str, **kwargs) -> dict[str, Any]:
        _press_key_sequence(key)
        return {"success": True, "key": key, "keys": parse_key_combination(key)}

    def type_text(self, text: str, **kwargs) -> dict[str, Any]:
        method = _type_literal_text(text)
        return {"success": True, "chars": len(text), "method": method}

    def scroll(self, element_index: str | None = None, direction: str = "down", pages: float = 1, **kwargs) -> dict[str, Any]:
        from ..display import pixel_to_point

        direction = str(direction).lower()
        x = kwargs.get("x")
        y = kwargs.get("y")
        space = str(kwargs.get("coordinate_space", "screenshot"))
        if element_index:
            cached = element_from_index(str(element_index))
            cx, cy = frame_center(cached.frame)
        elif x is not None and y is not None:
            if space == "screenshot":
                cx, cy = (int(round(value)) for value in pixel_to_point(float(x), float(y)))
            else:
                cx, cy = int(x), int(y)
        else:
            raise RuntimeError("scroll requires element_index or x/y")
        perform_scroll(cx, cy, direction, float(pages))
        return {"success": True, "x": cx, "y": cy, "direction": direction, "pages": float(pages)}

    def set_value(self, element_index: str, value: str, **kwargs) -> dict[str, Any]:
        cached = element_from_index(str(element_index))
        current = scalarize(ax_copy(cached.element, AX_VALUE))

        if ax_set(cached.element, AX_VALUE, value):
            time.sleep(0.05)
            updated = scalarize(ax_copy(cached.element, AX_VALUE))
            if updated == value or updated is None:
                return {"success": True, "method": "AXValue", "element_index": element_index, "verified": updated == value}

        x, y = frame_center(cached.frame)
        pyautogui = require_pyautogui()
        pyautogui.click(x=x, y=y)
        _press_key_sequence("command+a")
        method = _type_literal_text(value)
        time.sleep(0.1)
        updated = scalarize(ax_copy(cached.element, AX_VALUE))
        return {
            "success": True,
            "method": f"click-select-{method}",
            "element_index": element_index,
            "previous": current,
            "verified": updated == value,
        }

    def perform_action(self, element_index: str, action: str, **kwargs) -> dict[str, Any]:
        cached = element_from_index(str(element_index))
        available = ax_actions(cached.element)
        ax_action = _normalize_ax_action(action, available)
        if not ax_perform(cached.element, ax_action):
            raise RuntimeError(f"Could not perform {ax_action!r}. Available actions: {available}")
        return {"success": True, "element_index": element_index, "action": ax_action}

    def clear_cache(self) -> None:
        from ..types import clear_cache

        clear_cache()

    def flat_elements(self, app: str | None = None) -> list[dict[str, Any]]:
        from ..types import flat_elements as fe

        return fe(app)

    def element_from_index(self, index: str) -> Any:
        return element_from_index(index)

    def is_accessibility_trusted(self) -> bool | None:
        return is_ax_trusted()

    def is_screen_recording_trusted(self) -> bool | None:
        return is_screen_recording_trusted()


def create_backend() -> MacOSBackend:
    return MacOSBackend()

