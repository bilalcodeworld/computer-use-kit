from __future__ import annotations

import base64
import json
import os
import platform
import time
import traceback
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from . import SERVER_NAME, SERVER_VERSION, __version__
from . import audit as _audit
from . import safety as _safety
from . import types as _types
from .display import pixel_to_point, screen_info
from .permissions import permissions_report
from .vision import ocr_extract

PROTOCOL_VERSION = "2025-06-18"

INSTRUCTIONS = (
    "Desktop control server. Call get_app_state first for the target app, read the returned "
    "accessibility tree and screenshot, then act with element indexes. Element indexes expire on "
    "every new tree: always reuse the latest snapshot. Screenshot coordinates are pixels of the "
    "returned image; click/drag accept coordinate_space='screenshot' (default) or 'screen' (macOS "
    "points). Use wait_for instead of fixed sleeps, and get_status first when a tool misbehaves."
)


def json_dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def pretty_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def ok_text(data: Any) -> dict[str, Any]:
    text = data if isinstance(data, str) else pretty_json(data)
    return {"content": [{"type": "text", "text": text}]}


def error_result(message: str, details: Any | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": message}
    if details is not None:
        payload["details"] = details
    return {"isError": True, "content": [{"type": "text", "text": pretty_json(payload)}]}


def get_backend() -> Any:
    """Build the requested backend. Never silently fall back to the fake one."""
    requested = os.environ.get("OPEN_CU_BACKEND")
    if requested:
        backend_name = requested.strip()
    elif platform.system() == "Darwin":
        backend_name = "macos"
    elif os.environ.get("DISPLAY"):
        backend_name = "linux-x11"
    else:
        raise RuntimeError(
            "No desktop backend available: platform has no display. Set OPEN_CU_BACKEND=fake only "
            "for tests, or run with a desktop session."
        )

    try:
        if backend_name == "fake":
            from .backends.fake import create_backend

            return create_backend()
        if backend_name == "macos":
            from .backends.macos import create_backend

            return create_backend()
        if backend_name == "linux-x11":
            from .backends.linux_x11 import create_backend

            return create_backend()
    except Exception as exc:
        raise RuntimeError(f"Could not start the {backend_name!r} backend: {exc}") from exc
    raise RuntimeError(
        f"Unknown OPEN_CU_BACKEND {backend_name!r}. Use macos, linux-x11, or fake."
    )


backend: Any = None
_audit.configure(os.environ.get("OPEN_CU_AUDIT_LOG"))
_safety.configure_safety(
    max_actions=int(os.environ.get("OPEN_CU_MAX_ACTIONS", "0")),
    max_per_minute=int(os.environ.get("OPEN_CU_MAX_PER_MINUTE", "0")),
)


def _screen_warning() -> dict[str, Any] | None:
    permissions = permissions_report()
    if permissions.get("screen_recording", {}).get("granted") is False:
        return {
            "screen_recording": False,
            "message": (
                "Screen Recording permission is not granted to the host app, so screenshots are "
                "black. Accessibility-tree tools still work. Grant it in System Settings > "
                "Privacy & Security > Screen Recording and restart the host app."
            ),
            "settings_url": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
            "open_command": "open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'",
        }
    return None


def _start_snapshot() -> None:
    _types.begin_snapshot()


def _tree_elements(tree: dict[str, Any] | None) -> list[dict[str, Any]]:
    elements: list[dict[str, Any]] = []
    if not tree:
        return elements

    def walk(node: dict[str, Any]) -> None:
        role = str(node.get("role") or "").lower()
        value = node.get("value") if isinstance(node.get("value"), (str, int, float)) else None
        if any(token in role for token in ("static text", "text field", "text area", "combo box")):
            # The visible content of a text control is its value; AXDescription
            # is often just a generic label like "Input".
            label = value or node.get("title") or node.get("description")
        else:
            label = node.get("title") or node.get("description") or value
        label = label or node.get("placeholder")
        entry: dict[str, Any] = {
            "index": node.get("element_index", ""),
            "element_index": node.get("element_index", ""),
            "role": node.get("role"),
            "title": label,
            "label": label,
            "frame": node.get("frame"),
            "enabled": node.get("enabled", True),
            "selected": node.get("selected"),
            "window": node.get("window"),
            "actions": node.get("actions"),
        }
        elements.append(entry)
        for child in node.get("children", []):
            walk(child)

    walk(tree)
    return elements


def _tool_get_app_state(args: dict[str, Any], be: Any) -> dict[str, Any]:
    app_name = args.get("app")
    if not app_name:
        raise RuntimeError("'app' is required")
    max_depth = int(args.get("max_depth", 7))
    max_elements = int(args.get("max_elements", 200))
    include_screenshot = args.get("include_screenshot", True)
    annotate = args.get("annotate_screenshot", False)
    window_index = args.get("window_index")

    app_info = be.activate_or_launch_app(str(app_name))
    pid = int(app_info.get("pid", 0))
    _start_snapshot()

    tree = be.get_accessibility_tree(
        str(app_name), pid,
        max_depth=max_depth,
        max_elements=max_elements,
        window_index=window_index,
        include_menubar=bool(args.get("include_menubar", True)),
    )
    _save_tree_snapshot(tree)
    _types.LAST_APP = str(app_name)

    filter_type = args.get("filter")
    if filter_type and tree:
        tree = _types.filter_tree(tree, str(filter_type))

    windows: list[dict[str, Any]] = []
    with suppress(Exception):
        windows = be.get_windows(str(app_name), pid)

    payload: dict[str, Any] = {
        "app": app_info,
        "windows": windows,
        "accessibility_tree": tree,
        "coordinate_spaces": {
            "accessibility_frames": "screen_points",
            "screenshot": "screenshot_pixels",
            "click_default": "screenshot",
        },
        "screen": screen_info(),
        "permissions": permissions_report(),
    }
    warning = _screen_warning()
    if warning:
        payload["warning"] = warning

    content: list[dict[str, Any]] = [{"type": "text", "text": pretty_json(payload)}]
    if include_screenshot:
        b64, width, height, method = be.capture_screenshot()
        if not b64:
            warning = warning or {}
            warning["message"] = "Screenshot capture returned no data."
            payload["warning"] = warning
        else:
            screenshot_bytes = base64.b64decode(b64)
            _types.LAST_SCREENSHOT = screenshot_bytes
            payload["screenshot"] = {
                "width": width,
                "height": height,
                "method": method,
                "space": "screenshot_pixels",
            }
            content[0] = {"type": "text", "text": pretty_json(payload)}
            if annotate:
                elements = _tree_elements(tree)
                try:
                    from .vision import annotate_screenshot as _annotate

                    annotated = _annotate(screenshot_bytes, elements)
                    content.append({
                        "type": "image",
                        "data": base64.b64encode(annotated).decode("ascii"),
                        "mimeType": "image/png",
                    })
                except Exception:
                    content.append({"type": "image", "data": b64, "mimeType": "image/png"})
            else:
                content.append({"type": "image", "data": b64, "mimeType": "image/png"})
    return {"content": content}


def _tool_list_apps(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return {
        "apps": be.list_apps(
            include_recent=args.get("include_recent", True),
            recent_days=int(args.get("recent_days", 14)),
            include_installed=args.get("include_installed", False),
            include_background=args.get("include_background", False),
            query=args.get("query"),
            limit=int(args.get("limit", 200)),
        )
    }


def _tool_get_status(args: dict[str, Any], be: Any) -> dict[str, Any]:
    payload = {
        "server": {"name": SERVER_NAME, "version": SERVER_VERSION},
        "backend": getattr(be, "name", type(be).__name__),
        "platform": platform.platform(),
        "permissions": permissions_report(),
        "screen": screen_info(),
        "safety": {
            "max_actions": _safety._budget.max_actions,
            "max_per_minute": _safety._rate_limiter.max_per_minute,
            "actions_used": _safety._budget.count,
            "emergency_stop_file": _safety._EMERGENCY_STOP_FILE or None,
            "emergency_stop_active": _safety.check_emergency_stop(),
        },
        "audit_log": _audit.get_path(),
        "metrics": _audit.get_metrics(),
        "env": {
            key: os.environ.get(key)
            for key in (
                "OPEN_CU_BACKEND", "OPEN_CU_FAILSAFE", "OPEN_CU_MAX_ACTIONS",
                "OPEN_CU_MAX_PER_MINUTE", "OPEN_CU_AUDIT_LOG", "OPEN_CU_EMERGENCY_STOP_FILE",
            )
        },
    }
    warning = _screen_warning()
    if warning:
        payload["warning"] = warning
        payload["settings_url"] = warning["settings_url"]
    return payload


def _tool_list_windows(args: dict[str, Any], be: Any) -> dict[str, Any]:
    app_name = args.get("app")
    if not app_name:
        raise RuntimeError("'app' is required")
    app_info = be.activate_or_launch_app(str(app_name))
    return {
        "app": app_info,
        "windows": be.get_windows(str(app_name), int(app_info.get("pid", 0))),
    }


def _tool_focus_window(args: dict[str, Any], be: Any) -> dict[str, Any]:
    app_name = args.get("app")
    if not app_name:
        raise RuntimeError("'app' is required")
    app_info = be.activate_or_launch_app(str(app_name))
    _start_snapshot()
    return {
        "app": app_info,
        "result": be.focus_window(
            str(app_name),
            int(app_info.get("pid", 0)),
            int(args.get("window_index", 0)),
            args.get("title"),
        ),
    }


def _tool_click(args: dict[str, Any], be: Any) -> dict[str, Any]:
    element_index = args.get("element_index")
    x = args.get("x")
    y = args.get("y")
    if element_index is not None:
        cached = _types.element_from_index(str(element_index))
        if cached.app:
            be.activate_or_launch_app(cached.app)
    return be.click(
        element_index=str(element_index) if element_index is not None else None,
        x=int(x) if x is not None else None,
        y=int(y) if y is not None else None,
        mouse_button=args.get("mouse_button", "left"),
        click_count=int(args.get("click_count", 1)),
        coordinate_space=args.get("coordinate_space", "screenshot"),
    )


def _tool_drag(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return be.drag(
        int(args["from_x"]), int(args["from_y"]),
        int(args["to_x"]), int(args["to_y"]),
        duration=float(args.get("duration", 0.35)),
        coordinate_space=args.get("coordinate_space", "screenshot"),
    )


def _tool_press_key(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return be.press_key(args["key"])


def _tool_type_text(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return be.type_text(args["text"])


def _tool_scroll(args: dict[str, Any], be: Any) -> dict[str, Any]:
    if not args.get("element_index") and (args.get("x") is None or args.get("y") is None):
        raise RuntimeError("element_index or x/y coordinates are required for scroll")
    return be.scroll(
        element_index=str(args["element_index"]) if args.get("element_index") else None,
        direction=args.get("direction", "down"),
        pages=float(args.get("pages", 1)),
        x=args.get("x"),
        y=args.get("y"),
        coordinate_space=args.get("coordinate_space", "screenshot"),
    )


def _tool_set_value(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return be.set_value(args["element_index"], args["value"])


def _tool_perform_secondary_action(args: dict[str, Any], be: Any) -> dict[str, Any]:
    return be.perform_action(args["element_index"], args["action"])


def _tool_analyze_screenshot(args: dict[str, Any], be: Any) -> dict[str, Any]:
    do_ocr = args.get("ocr", True)
    do_annotate = args.get("annotate", True)
    app_name = args.get("app")

    tree = None
    app_info = None
    if app_name:
        app_info = be.activate_or_launch_app(str(app_name))
        _start_snapshot()
        tree = be.get_accessibility_tree(str(app_name), int(app_info.get("pid", 0)))
        _types.LAST_APP = str(app_name)

    b64, width, height, method = be.capture_screenshot()
    screenshot_bytes = base64.b64decode(b64)
    _types.LAST_SCREENSHOT = screenshot_bytes

    payload: dict[str, Any] = {
        "screen_size": {"width": width, "height": height},
        "capture_method": method,
        "coordinate_space": "screenshot_pixels",
    }
    if app_info:
        payload["app"] = app_info

    elements = _tree_elements(tree)
    if elements:
        payload["elements"] = elements
        payload["description"] = __import__("open_computer_use.vision", fromlist=["describe_elements"]).describe_elements(elements)

    if do_ocr:
        ocr_results = ocr_extract(screenshot_bytes)
        for item in ocr_results:
            sx, sy = pixel_to_point(item["x"], item["y"])
            item["screen_rect"] = {"x": round(sx, 2), "y": round(sy, 2)}
        payload["ocr"] = ocr_results

    warning = _screen_warning()
    if warning:
        payload["warning"] = warning

    content: list[dict[str, Any]] = [{"type": "text", "text": pretty_json(payload)}]
    if do_annotate and elements:
        try:
            from .vision import annotate_screenshot as _annotate

            annotated = _annotate(screenshot_bytes, elements)
            content.append({"type": "image", "data": base64.b64encode(annotated).decode("ascii"), "mimeType": "image/png"})
        except Exception:
            content.append({"type": "image", "data": b64, "mimeType": "image/png"})
    else:
        content.append({"type": "image", "data": b64, "mimeType": "image/png"})
    return {"content": content}


def _decode_image_bytes(value: str) -> bytes:
    if value.startswith("data:"):
        value = value.split(",", 1)[-1]
    return base64.b64decode(value)


def _tool_screenshot_diff(args: dict[str, Any], be: Any) -> dict[str, Any]:
    from . import vision

    before_arg = args.get("before")
    if not before_arg:
        raise RuntimeError("'before' is required (base64 PNG or 'last')")
    if before_arg == "last":
        if not _types.LAST_SCREENSHOT:
            raise RuntimeError("No previous screenshot in this session. Pass a base64 'before' image.")
        before_bytes = _types.LAST_SCREENSHOT
    else:
        before_bytes = _decode_image_bytes(before_arg)

    after_arg = args.get("after")
    if after_arg:
        after_bytes = _decode_image_bytes(after_arg)
    else:
        b64, width, height, method = be.capture_screenshot()
        after_bytes = base64.b64decode(b64)
        _types.LAST_SCREENSHOT = after_bytes

    threshold = float(args.get("threshold", 0.5))
    tolerance = int(args.get("tolerance", 12))
    result = vision.diff_screenshots(before_bytes, after_bytes, threshold=threshold, tolerance=tolerance)

    regions_points = []
    for region in result["regions"]:
        sx, sy = pixel_to_point(region["x"], region["y"])
        ex, ey = pixel_to_point(region["x"] + region["width"], region["y"] + region["height"])
        regions_points.append({
            "x": round(sx, 1), "y": round(sy, 1),
            "width": round(ex - sx, 1), "height": round(ey - sy, 1),
            "percentage": region.get("percentage"),
        })

    content: list[dict[str, Any]] = [
        {"type": "text", "text": pretty_json({
            "changed": result["changed"],
            "change_percent": result.get("change_percent", 0),
            "changed_pixels": result.get("changed_pixels", 0),
            "tolerance": tolerance,
            "regions": result["regions"],
            "regions_screen_points": regions_points,
            "coordinate_space": "screenshot_pixels",
        })}
    ]
    if result.get("diff_image"):
        content.append({
            "type": "image",
            "data": base64.b64encode(result["diff_image"]).decode("ascii"),
            "mimeType": "image/png",
        })
    return {"content": content}


def _visual_matches(be: Any, description: str, app_name: str | None, strategy: str, max_results: int) -> list[Any]:
    from . import matcher

    ocr_results: list[dict[str, Any]] = []
    if strategy in ("ocr", "combined", "auto"):
        b64, width, height, method = be.capture_screenshot()
        if b64:
            _types.LAST_SCREENSHOT = base64.b64decode(b64)
            ocr_results = ocr_extract(_types.LAST_SCREENSHOT)
            for item in ocr_results:
                item["x"] = int(item["x"])
                item["y"] = int(item["y"])
    elements = _types.flat_elements(app_name)
    return matcher.find_elements(
        description,
        elements=elements,
        ocr_results=ocr_results,
        match_strategy=strategy,
        max_results=max_results,
    )


def _tool_visual_click(args: dict[str, Any], be: Any) -> dict[str, Any]:
    description = str(args.get("description", "")).strip()
    if not description:
        raise RuntimeError("'description' is required")
    app_name = args.get("app")
    strategy = args.get("match_strategy", "combined")
    click_count = int(args.get("click_count", 1))
    if (strategy == "ocr" and getattr(be, "name", "") == "macos"
            and permissions_report().get("screen_recording", {}).get("granted") is False):
        raise RuntimeError(
            "match_strategy='ocr' needs Screen Recording: screenshots are black. Use the "
            "accessibility tree, or grant Screen Recording and restart the host app."
        )

    if app_name:
        app_info = be.activate_or_launch_app(str(app_name))
        _start_snapshot()
        be.get_accessibility_tree(str(app_name), int(app_info.get("pid", 0)), max_elements=500)
        _types.LAST_APP = str(app_name)

    matches = _visual_matches(be, description, app_name, strategy, max_results=1)
    if not matches:
        return error_result(
            "No matching element found for: " + description,
            {"description": description, "strategy": strategy,
             "hint": "Call get_app_state and pass a quoted label from the tree. OCR is unavailable "
                     "while Screen Recording is off."},
        )

    best = matches[0]
    if best.source == "accessibility" and best.element_index:
        from .types import is_pressable_role

        result = be.click(element_index=best.element_index, x=None, y=None, click_count=click_count)
        screen_x = best.frame.get("center_x") if best.frame else None
        screen_y = best.frame.get("center_y") if best.frame else None
    else:
        px = best.frame.get("center_x", 0) if best.frame else 0
        py = best.frame.get("center_y", 0) if best.frame else 0
        screen_x, screen_y = pixel_to_point(float(px), float(py))
        result = be.click(
            element_index=None,
            x=int(round(screen_x)),
            y=int(round(screen_y)),
            click_count=click_count,
            coordinate_space="screen",
        )

    payload: dict[str, Any] = {
        "clicked": True,
        "match": {
            "element_index": best.element_index,
            "role": best.role,
            "title": best.title,
            "score": best.score,
            "source": best.source,
            "coordinate_space": best.coordinate_space,
            "frame": best.frame,
        },
        "coordinates_screen": {
            "x": round(screen_x, 1) if screen_x is not None else None,
            "y": round(screen_y, 1) if screen_y is not None else None,
        },
        "click_result": result,
    }
    if best.frame:
        sx, sy = pixel_to_point(best.frame.get("x", 0), best.frame.get("y", 0))
        ex, ey = pixel_to_point(
            best.frame.get("x", 0) + best.frame.get("width", 0),
            best.frame.get("y", 0) + best.frame.get("height", 0),
        )
        payload["match"]["frame_screenshot"] = {
            "x": round(sx, 1), "y": round(sy, 1),
            "width": round(ex - sx, 1), "height": round(ey - sy, 1),
        }
    return payload


def _tool_visual_locate(args: dict[str, Any], be: Any) -> dict[str, Any]:
    description = str(args.get("description", "")).strip()
    if not description:
        raise RuntimeError("'description' is required")
    app_name = args.get("app")
    strategy = args.get("match_strategy", "combined")
    max_results = int(args.get("max_results", 5))
    if (strategy == "ocr" and getattr(be, "name", "") == "macos"
            and permissions_report().get("screen_recording", {}).get("granted") is False):
        raise RuntimeError(
            "match_strategy='ocr' needs Screen Recording: screenshots are black. Use the "
            "accessibility tree, or grant Screen Recording and restart the host app."
        )

    if app_name:
        app_info = be.activate_or_launch_app(str(app_name))
        _start_snapshot()
        be.get_accessibility_tree(str(app_name), int(app_info.get("pid", 0)), max_elements=500)
        _types.LAST_APP = str(app_name)

    matches = _visual_matches(be, description, app_name, strategy, max_results=max_results)

    items = []
    for match in matches:
        entry: dict[str, Any] = {
            "element_index": match.element_index,
            "role": match.role,
            "title": match.title,
            "score": match.score,
            "source": match.source,
            "coordinate_space": match.coordinate_space,
            "frame": match.frame,
        }
        if match.ocr_text:
            entry["ocr_text"] = match.ocr_text
        if match.frame:
            if match.coordinate_space == "screenshot":
                px = match.frame.get("center_x", 0)
                py = match.frame.get("center_y", 0)
                sx, sy = pixel_to_point(float(px), float(py))
            else:
                sx = match.frame.get("center_x", 0)
                sy = match.frame.get("center_y", 0)
            entry["click_point_screen"] = {"x": round(sx, 1), "y": round(sy, 1)}
        items.append(entry)

    return {"matches": items, "count": len(items), "description": description, "strategy": strategy}


def _tool_wait_for(args: dict[str, Any], be: Any) -> dict[str, Any]:
    """Poll the app until text/element appears, or the screen changes/stabilises."""
    from . import matcher, vision

    condition = str(args.get("condition", "text"))
    selector = str(args.get("text") or args.get("description") or "").strip()
    app_name = args.get("app")
    timeout_ms = int(args.get("timeout_ms", 8000))
    interval_ms = max(50, int(args.get("interval_ms", 250)))
    strategy = args.get("match_strategy", "combined")
    if condition in ("text", "element") and not selector:
        raise RuntimeError("'text' is required for condition 'text'/'element'")

    app_info = None
    tree: dict[str, Any] | None = None
    if app_name:
        app_info = be.activate_or_launch_app(str(app_name))

    started = time.monotonic()
    deadline = started + timeout_ms / 1000.0
    baseline: bytes | None = None
    stable_frames = 0
    last_result: Any = None
    match: dict[str, Any] | None = None

    while time.monotonic() < deadline:
        if app_name and app_info:
            _start_snapshot()
            tree = be.get_accessibility_tree(
                str(app_name), int(app_info.get("pid", 0)), max_elements=500
            )
            _types.LAST_APP = str(app_name)

        if condition in ("text", "element"):
            ocr_results: list[dict[str, Any]] = []
            if strategy in ("ocr", "combined", "auto"):
                b64, width, height, method = be.capture_screenshot()
                if b64:
                    _types.LAST_SCREENSHOT = base64.b64decode(b64)
                    ocr_results = ocr_extract(_types.LAST_SCREENSHOT)
            elements = _tree_elements(tree)
            matches = matcher.find_elements(
                selector, elements=elements, ocr_results=ocr_results,
                match_strategy=strategy, max_results=1,
            )
            if matches:
                best = matches[0]
                match = {
                    "element_index": best.element_index,
                    "role": best.role,
                    "title": best.title,
                    "score": best.score,
                    "source": best.source,
                    "frame": best.frame,
                    "coordinate_space": best.coordinate_space,
                }
                break
        else:
            b64, width, height, method = be.capture_screenshot()
            frame = base64.b64decode(b64) if b64 else b""
            if condition == "change":
                if baseline is None:
                    baseline = frame
                else:
                    diff = vision.diff_screenshots(baseline, frame, threshold=float(args.get("threshold", 0.5)))
                    last_result = {"changed": diff["changed"], "change_percent": diff["change_percent"]}
                    if diff["changed"]:
                        break
            elif condition == "stable":
                if baseline is None:
                    baseline = frame
                else:
                    diff = vision.diff_screenshots(baseline, frame, threshold=float(args.get("threshold", 0.5)))
                    if diff["changed"]:
                        stable_frames = 0
                        baseline = frame
                    else:
                        stable_frames += 1
                    last_result = {"stable_frames": stable_frames, "change_percent": diff["change_percent"]}
                    if stable_frames >= 2:
                        break
            else:
                raise RuntimeError("condition must be one of: text, element, change, stable")

        time.sleep(interval_ms / 1000.0)

    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    payload = {
        "matched": bool(match) or (condition == "change" and bool(last_result and last_result.get("changed"))) or
                   (condition == "stable" and stable_frames >= 2),
        "condition": condition,
        "selector": selector or None,
        "elapsed_ms": elapsed_ms,
        "match": match,
        "result": last_result,
    }
    if app_name:
        payload["app"] = app_name
    return payload


def _save_tree_snapshot(tree: dict[str, Any] | None) -> None:
    if not os.environ.get("OPEN_CU_SNAPSHOT_TREES") or tree is None:
        return
    directory = os.environ.get("OPEN_CU_ARTIFACT_DIR", "artifacts")
    os.makedirs(f"{directory}/trees", exist_ok=True)
    path = f"{directory}/trees/tree-{time.time():.6f}.json"
    try:
        with open(path, "w") as handle:
            json.dump(tree, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _save_failure_bundle(error: str, request_id: Any, tool_name: str, args: dict[str, Any]) -> None:
    from . import failure

    with suppress(Exception):
        failure.create_failure_bundle(
            error=error,
            tb=traceback.format_exc(),
            request={"id": request_id, "tool": tool_name, "args": _redact(args)},
            audit_log_path=_audit.get_path(),
            screenshot=_types.LAST_SCREENSHOT or None,
        )


def _redact(args: dict[str, Any]) -> dict[str, Any]:
    safe = {}
    for key, value in args.items():
        if key in ("value", "text") and isinstance(value, str):
            safe[key] = value if len(value) <= 80 else value[:77] + "..."
        elif key in ("before", "after") and isinstance(value, str):
            safe[key] = f"<{len(value)} chars>"
        else:
            safe[key] = value
    return safe


TOOL_HANDLERS: dict[str, Callable[[dict[str, Any], Any], Any]] = {
    "get_app_state": _tool_get_app_state,
    "list_apps": _tool_list_apps,
    "get_status": _tool_get_status,
    "list_windows": _tool_list_windows,
    "focus_window": _tool_focus_window,
    "click": _tool_click,
    "drag": _tool_drag,
    "press_key": _tool_press_key,
    "type_text": _tool_type_text,
    "scroll": _tool_scroll,
    "set_value": _tool_set_value,
    "perform_secondary_action": _tool_perform_secondary_action,
    "analyze_screenshot": _tool_analyze_screenshot,
    "screenshot_diff": _tool_screenshot_diff,
    "visual_click": _tool_visual_click,
    "visual_locate": _tool_visual_locate,
    "wait_for": _tool_wait_for,
}


def handle_request(message: dict[str, Any]) -> dict[str, Any] | None:
    global backend
    if "id" not in message:
        return None

    request_id = message["id"]
    method = message.get("method")
    params = message.get("params") or {}

    if backend is None and method == "tools/call":
        backend = get_backend()

    try:
        if method == "initialize":
            client_version = params.get("protocolVersion") or PROTOCOL_VERSION
            result = {
                "protocolVersion": client_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
                "instructions": INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            from .tools import TOOLS

            result = {"tools": TOOLS}
        elif method == "tools/call":
            _call_start = time.monotonic()
            name = params.get("name")
            if not name or name not in TOOL_HANDLERS:
                _lat = (time.monotonic() - _call_start) * 1000
                _audit.log_action(str(name), {}, "error: unknown tool", error=f"Unknown tool: {name}", latency_ms=_lat)
                return {
                    "jsonrpc": "2.0", "id": request_id,
                    "result": error_result(f"Unknown tool: {name}"),
                }
            allowed, reason = _safety.check_action_allowed()
            if not allowed:
                _lat = (time.monotonic() - _call_start) * 1000
                _audit.log_action(name, {}, f"blocked: {reason}", latency_ms=_lat)
                return {"jsonrpc": "2.0", "id": request_id, "result": error_result(reason)}
            arguments = params.get("arguments") or {}
            try:
                tool_result = TOOL_HANDLERS[name](arguments, backend)
                result = tool_result if isinstance(tool_result, dict) and "content" in tool_result else ok_text(tool_result)
                _safety.record_action()
                _lat = (time.monotonic() - _call_start) * 1000
                _audit.log_action(name, _redact(arguments), "ok", latency_ms=_lat)
            except Exception as exc:
                _lat = (time.monotonic() - _call_start) * 1000
                result = error_result(str(exc))
                _audit.log_action(name, _redact(arguments), "error", error=str(exc), latency_ms=_lat)
                _save_failure_bundle(str(exc), request_id, name, arguments)
        elif method in ("resources/list", "resources/templates/list"):
            result = {"resources": [], "resourceTemplates": []}
        elif method == "prompts/list":
            result = {"prompts": []}
        else:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32603, "message": f"Internal error: {exc}"}}


def serve_stdio() -> None:
    import sys

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            response = handle_request(message)
            if response is not None:
                sys.stdout.write(json_dumps(response) + "\n")
                sys.stdout.flush()
        except Exception:
            sys.stderr.write(traceback.format_exc() + "\n")
            sys.stderr.flush()


def self_test() -> int:
    from .tools import TOOLS

    names = [tool["name"] for tool in TOOLS]
    missing_handlers = [name for name in names if name not in TOOL_HANDLERS]
    schemas = [tool.get("inputSchema", {}).get("type") == "object" for tool in TOOLS]
    result = {
        "server": SERVER_NAME,
        "version": SERVER_VERSION,
        "toolCount": len(TOOLS),
        "tools": names,
        "missingHandlers": missing_handlers,
        "schemasValid": all(schemas),
    }
    print(pretty_json(result))
    return 1 if missing_handlers or not all(schemas) else 0


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Self-hosted Computer Use MCP server")
    parser.add_argument("--self-test", action="store_true", help="Validate server metadata without touching the GUI")
    parser.add_argument("--list-tools", action="store_true", help="Print tool schemas and exit")
    parser.add_argument("--doctor", action="store_true", help="Print permissions, backend and screen geometry")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args()

    if args.self_test:
        return self_test()
    if args.doctor:
        payload = {
            "backend": None,
            "permissions": permissions_report(),
            "screen": screen_info(),
        }
        try:
            payload["backend"] = getattr(get_backend(), "name", None)
        except Exception as exc:
            payload["backend_error"] = str(exc)
        print(pretty_json(payload))
        return 0
    if args.list_tools:
        from .tools import TOOLS

        print(pretty_json({"tools": TOOLS}))
        return 0

    serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
