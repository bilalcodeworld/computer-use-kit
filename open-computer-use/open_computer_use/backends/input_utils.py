from __future__ import annotations

import base64
import io
import os
import time
from typing import Any

KEY_ALIASES: dict[str, str] = {
    "return": "enter",
    "enter": "enter",
    "escape": "esc",
    "esc": "esc",
    "space": "space",
    "tab": "tab",
    "backspace": "backspace",
    "delete": "delete",
    "del": "delete",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "page_up": "pageup",
    "pageup": "pageup",
    "page_down": "pagedown",
    "pagedown": "pagedown",
}


def normalize_button(button: str) -> str:
    """Validate and normalize a mouse button name to left, right, or middle."""
    button = (button or "left").lower()
    if button not in {"left", "right", "middle"}:
        raise RuntimeError("mouse_button must be one of: left, right, middle")
    return button


def require_pyautogui() -> Any:
    """Import pyautogui with failsafe configured or raise a helpful error."""
    try:
        import pyautogui
    except Exception as exc:
        raise RuntimeError(
            "pyautogui is required for desktop input. Run `pip install -r requirements.txt`."
        ) from exc

    # A corner click is a legitimate automation target on a multi-display setup,
    # and pyautogui's failsafe would abort the whole call. Safety is provided by
    # the action budget, rate limit and emergency-stop file instead.
    pyautogui.FAILSAFE = os.environ.get("OPEN_CU_FAILSAFE", "0") == "1"
    pyautogui.PAUSE = float(os.environ.get("OPEN_CU_PYPAUTOGUI_PAUSE", "0.02"))
    return pyautogui


def _screen_capture_trusted() -> bool | None:
    try:
        import Quartz  # type: ignore

        if hasattr(Quartz, "CGPreflightScreenCaptureAccess"):
            return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        pass
    return None


def _grab_displays() -> tuple[bytes, int, int, str]:
    """Capture every display and compose a pixel-space PNG.

    mss reports monitor geometry in *points* but returns *pixel* images, so a
    Retina display produces a 2x image for a 1x rectangle. We resize per display
    and paste into a canvas indexed by the pixel-space model in
    :mod:`open_computer_use.display`, which is the only sane way to keep
    screenshot coordinates and accessibility frames aligned.
    """
    import mss
    from PIL import Image

    from ..display import displays_cached, virtual_bounds_pixels

    displays = displays_cached()
    bounds = virtual_bounds_pixels(displays)
    canvas = Image.new("RGB", (max(1, int(bounds["width"])), max(1, int(bounds["height"]))), (0, 0, 0))

    with mss.mss() as sct:
        for display in displays:
            monitor = {
                "left": int(display.x),
                "top": int(display.y),
                "width": max(1, int(display.width)),
                "height": max(1, int(display.height)),
            }
            grab = sct.grab(monitor)
            image = Image.frombytes("RGB", grab.size, grab.rgb)
            target_size = (int(display.pixel_width), int(display.pixel_height))
            if image.size != target_size:
                image = image.resize(target_size, Image.LANCZOS)
            offset_x = int(round(display.pixel_x - bounds["x"]))
            offset_y = int(round(display.pixel_y - bounds["y"]))
            canvas.paste(image, (offset_x, offset_y))

    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue(), canvas.width, canvas.height, "mss-composited"


def capture_screenshot_bytes(region: dict[str, Any] | None = None) -> tuple[bytes, int, int, str]:
    """Capture a PNG of the whole virtual screen or a point-space region."""
    data, width, height, method = _grab_displays()
    if region:
        data, width, height = crop_png_bytes(data, region)
        method = method + "+crop"
    return data, width, height, method


def capture_screenshot_png(region: dict[str, Any] | None = None) -> tuple[str, int, int, str]:
    """Capture the screen and return base64 PNG, width, height, and method used."""
    data, width, height, method = capture_screenshot_bytes(region)
    return base64.b64encode(data).decode("ascii"), width, height, method


def crop_png_bytes(data: bytes, region: dict[str, Any]) -> tuple[bytes, int, int]:
    """Crop a pixel-space PNG using a point-space region."""
    from PIL import Image

    from ..display import displays_cached, point_to_pixel, virtual_bounds_pixels

    displays = displays_cached()
    bounds = virtual_bounds_pixels(displays)
    x, y = point_to_pixel(float(region.get("x", 0)), float(region.get("y", 0)), displays)
    right, bottom = point_to_pixel(
        float(region.get("x", 0)) + float(region.get("width", 0)),
        float(region.get("y", 0)) + float(region.get("height", 0)),
        displays,
    )
    image = Image.open(io.BytesIO(data))
    left_px = max(0, int(round(x - bounds["x"])))
    top_px = max(0, int(round(y - bounds["y"])))
    right_px = min(image.width, int(round(right - bounds["x"])))
    bottom_px = min(image.height, int(round(bottom - bounds["y"])))
    if right_px <= left_px or bottom_px <= top_px:
        return data, image.width, image.height
    cropped = image.crop((left_px, top_px, right_px, bottom_px))
    buffer = io.BytesIO()
    cropped.save(buffer, format="PNG")
    return buffer.getvalue(), cropped.width, cropped.height


def perform_scroll(x: int, y: int, direction: str, pages: float = 1.0, *, amount: int | None = None) -> None:
    """Move to (x, y) and scroll the given direction by a fractional page count."""
    pyautogui = require_pyautogui()
    pyautogui.moveTo(x, y)

    units = int(amount) if amount is not None else max(1, int(round(10 * pages)))
    if direction == "up":
        pyautogui.scroll(units, x=x, y=y)
    elif direction == "down":
        pyautogui.scroll(-units, x=x, y=y)
    elif direction == "left":
        if hasattr(pyautogui, "hscroll"):
            pyautogui.hscroll(-units, x=x, y=y)
        else:
            pyautogui.keyDown("shift")
            pyautogui.scroll(units, x=x, y=y)
            pyautogui.keyUp("shift")
    elif direction == "right":
        if hasattr(pyautogui, "hscroll"):
            pyautogui.hscroll(units, x=x, y=y)
        else:
            pyautogui.keyDown("shift")
            pyautogui.scroll(-units, x=x, y=y)
            pyautogui.keyUp("shift")
    else:
        raise RuntimeError("direction must be one of: up, down, left, right")


def perform_drag(
    from_x: int, from_y: int, to_x: int, to_y: int, duration: float = 0.35,
) -> None:
    """Drag the mouse from one coordinate to another."""
    pyautogui = require_pyautogui()
    pyautogui.moveTo(from_x, from_y)
    pyautogui.dragTo(to_x, to_y, duration=duration, button="left")


def read_clipboard() -> str | None:
    try:
        import pyperclip

        return pyperclip.paste()
    except Exception:
        return None


def write_clipboard(text: str) -> bool:
    try:
        import pyperclip

        pyperclip.copy(text)
        return True
    except Exception:
        try:
            import subprocess

            subprocess.run(["pbcopy"], input=text, text=True, timeout=2, check=True)
            return True
        except Exception:
            return False


def run_clipboard_paste(text: str, settle: float = 0.15) -> None:
    """Paste text through the clipboard and restore the previous clipboard.

    ``type_text`` on macOS cannot emit unicode or multi-line strings reliably,
    so paste is the dependable path. The previous clipboard text is restored
    after the paste has been delivered.
    """
    pyautogui = require_pyautogui()
    saved = read_clipboard()
    if not write_clipboard(text):
        # Clipboard unavailable: fall back to synthetic typing.
        pyautogui.write(text, interval=0.01)
        return
    try:
        pyautogui.hotkey("command", "v")
        time.sleep(settle)
    finally:
        if saved is not None:
            write_clipboard(saved)


def preserve_clipboard() -> str | None:
    """Save current clipboard content. Returns saved text or None."""
    return read_clipboard()


def restore_clipboard(saved: str | None) -> None:
    """Restore clipboard to saved content."""
    if saved is None:
        return
    write_clipboard(saved)


def screen_capture_available() -> bool | None:
    """Whether the process can capture real pixels (macOS Screen Recording)."""
    return _screen_capture_trusted()
