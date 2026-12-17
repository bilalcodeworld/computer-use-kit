"""Display geometry and coordinate conversion.

macOS has three coordinate spaces that matter to a UI automation tool:

* **Screen points** - what accessibility frames and ``pyautogui`` use. The
  origin is the top-left of the main display; secondary displays may have
  negative coordinates.
* **Screenshot pixels** - what screen capture returns. With Retina or scaled
  displays one point maps to ``scale`` pixels, and captures are the union of
  every display, so the origin is the top-left of the leftmost display.
* **Window frames** - accessibility frames, always in screen points.

Mixing these up silently clicks the wrong place, so every tool that accepts or
returns coordinates goes through this module.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Display:
    id: int
    x: float          # screen points
    y: float
    width: float
    height: float
    pixel_width: int
    pixel_height: int
    scale: float
    main: bool

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def pixel_x(self) -> float:
        return self.x * self.scale

    @property
    def pixel_y(self) -> float:
        return self.y * self.scale

    @property
    def pixel_right(self) -> float:
        return self.pixel_x + self.pixel_width

    @property
    def pixel_bottom(self) -> float:
        return self.pixel_y + self.pixel_height

    def contains_point(self, x: float, y: float) -> bool:
        return self.x <= x < self.right and self.y <= y < self.bottom

    def contains_pixel(self, x: float, y: float) -> bool:
        return self.pixel_x <= x < self.pixel_right and self.pixel_y <= y < self.pixel_bottom


def _quartz_displays() -> list[Display] | None:
    try:
        import Quartz  # type: ignore
    except Exception:
        return None

    try:
        err, ids, count = Quartz.CGGetActiveDisplayList(32, None, None)
        if err != 0 or not ids:
            return None
        main_id = Quartz.CGMainDisplayID()
        displays: list[Display] = []
        for display_id in ids[:count]:
            bounds = Quartz.CGDisplayBounds(display_id)
            width = float(bounds.size.width)
            height = float(bounds.size.height)
            if width <= 0 or height <= 0:
                continue
            pixel_width = int(Quartz.CGDisplayPixelsWide(display_id))
            pixel_height = int(Quartz.CGDisplayPixelsHigh(display_id))
            scale = round(pixel_width / width, 4) if width else 1.0
            displays.append(
                Display(
                    id=int(display_id),
                    x=float(bounds.origin.x),
                    y=float(bounds.origin.y),
                    width=width,
                    height=height,
                    pixel_width=pixel_width,
                    pixel_height=pixel_height,
                    scale=scale if scale > 0 else 1.0,
                    main=bool(Quartz.CGDisplayIsMain(display_id)),
                )
            )
        return displays or None
    except Exception:
        return None


def _appkit_displays() -> list[Display] | None:
    try:
        import AppKit  # type: ignore
    except Exception:
        return None
    try:
        screens = AppKit.NSScreen.screens()
        main = AppKit.NSScreen.mainScreen()
        displays: list[Display] = []
        for index, screen in enumerate(screens):
            frame = screen.frame()
            scale = float(screen.backingScaleFactor())
            # AppKit's origin is bottom-left of the main screen; Quartz's is
            # top-left. Convert so the result matches accessibility frames.
            main_height = float(main.frame().size.height) if main is not None else float(frame.size.height)
            x = float(frame.origin.x)
            y = main_height - float(frame.origin.y) - float(frame.size.height)
            width = float(frame.size.width)
            height = float(frame.size.height)
            displays.append(
                Display(
                    id=index + 1,
                    x=x,
                    y=y,
                    width=width,
                    height=height,
                    pixel_width=int(round(width * scale)),
                    pixel_height=int(round(height * scale)),
                    scale=scale,
                    main=screen == main,
                )
            )
        return displays or None
    except Exception:
        return None


def get_displays() -> list[Display]:
    """Return active displays sorted left-to-right, top-to-bottom."""
    displays = _quartz_displays() or _appkit_displays()
    if not displays:
        # Last-resort single display so the tool still works.
        try:
            import pyautogui  # type: ignore

            size = pyautogui.size()
            width, height = float(size[0]), float(size[1])
        except Exception:
            width, height = 1440.0, 900.0
        displays = [
            Display(
                id=1, x=0.0, y=0.0, width=width, height=height,
                pixel_width=int(width), pixel_height=int(height), scale=1.0, main=True,
            )
        ]
    return sorted(displays, key=lambda d: (d.y, d.x))


def virtual_bounds_points(displays: list[Display] | None = None) -> dict[str, float]:
    displays = displays or get_displays()
    left = min(d.x for d in displays)
    top = min(d.y for d in displays)
    right = max(d.right for d in displays)
    bottom = max(d.bottom for d in displays)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def virtual_bounds_pixels(displays: list[Display] | None = None) -> dict[str, float]:
    displays = displays or get_displays()
    left = min(d.pixel_x for d in displays)
    top = min(d.pixel_y for d in displays)
    right = max(d.pixel_right for d in displays)
    bottom = max(d.pixel_bottom for d in displays)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def _display_for_point(x: float, y: float, displays: list[Display]) -> Display:
    for display in displays:
        if display.contains_point(x, y):
            return display
    # Outside every display: clamp to the nearest one.
    return min(displays, key=lambda d: abs(d.x - x) + abs(d.y - y))


def _display_for_pixel(x: float, y: float, displays: list[Display]) -> Display:
    for display in displays:
        if display.contains_pixel(x, y):
            return display
    return min(displays, key=lambda d: abs(d.pixel_x - x) + abs(d.pixel_y - y))


def point_to_pixel(x: float, y: float, displays: list[Display] | None = None) -> tuple[float, float]:
    """Convert screen points to screenshot pixels (virtual union space)."""
    displays = displays or get_displays()
    display = _display_for_point(float(x), float(y), displays)
    return (float(x) * display.scale, float(y) * display.scale)


def pixel_to_point(x: float, y: float, displays: list[Display] | None = None) -> tuple[float, float]:
    """Convert screenshot pixels to screen points."""
    displays = displays or get_displays()
    display = _display_for_pixel(float(x), float(y), displays)
    return (
        display.x + (float(x) - display.pixel_x) / display.scale,
        display.y + (float(y) - display.pixel_y) / display.scale,
    )


def point_rect_to_pixel(rect: dict[str, Any], displays: list[Display] | None = None) -> dict[str, float] | None:
    """Convert a point-space frame (x, y, width, height) to a pixel-space frame."""
    if not rect:
        return None
    x = float(rect.get("x", 0))
    y = float(rect.get("y", 0))
    width = float(rect.get("width", 0))
    height = float(rect.get("height", 0))
    if width <= 0 or height <= 0:
        return None
    displays = displays or get_displays()
    px, py = point_to_pixel(x, y, displays)
    pr, pb = point_to_pixel(x + width, y + height, displays)
    return {
        "x": round(px, 2),
        "y": round(py, 2),
        "width": round(pr - px, 2),
        "height": round(pb - py, 2),
        "center_x": round((px + pr) / 2, 2),
        "center_y": round((py + pb) / 2, 2),
    }


def pixel_rect_to_point(rect: dict[str, Any], displays: list[Display] | None = None) -> dict[str, float] | None:
    """Convert a pixel-space frame to a point-space frame."""
    if not rect:
        return None
    x = float(rect.get("x", 0))
    y = float(rect.get("y", 0))
    width = float(rect.get("width", 0))
    height = float(rect.get("height", 0))
    if width <= 0 or height <= 0:
        return None
    displays = displays or get_displays()
    px, py = pixel_to_point(x, y, displays)
    pr, pb = pixel_to_point(x + width, y + height, displays)
    return {
        "x": round(px, 2),
        "y": round(py, 2),
        "width": round(pr - px, 2),
        "height": round(pb - py, 2),
        "center_x": round((px + pr) / 2, 2),
        "center_y": round((py + pb) / 2, 2),
    }


_display_cache: tuple[float, list[Display]] | None = None


def displays_cached(ttl: float = 5.0) -> list[Display]:
    """Cache display geometry briefly; hot-plugging is rare and calls are common."""
    global _display_cache
    now = time.monotonic()
    if _display_cache and now - _display_cache[0] < ttl:
        return _display_cache[1]
    displays = get_displays()
    _display_cache = (now, displays)
    return displays


def screen_info() -> dict[str, Any]:
    displays = displays_cached()
    return {
        "coordinate_space": "screen_points",
        "screenshot_space": "screenshot_pixels",
        "virtual_points": virtual_bounds_points(displays),
        "virtual_pixels": virtual_bounds_pixels(displays),
        "displays": [asdict(d) | {"pixel_x": d.pixel_x, "pixel_y": d.pixel_y} for d in displays],
    }
