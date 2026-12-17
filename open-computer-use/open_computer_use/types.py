from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CachedElement:
    element: Any
    frame: dict[str, float] | None
    app: str | None
    role: str | None = None
    title: str | None = None
    value: str | None = None
    window: str | None = None
    generation: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


ELEMENT_CACHE: dict[str, CachedElement] = {}
LAST_APP: str | None = None
LAST_SCREENSHOT: bytes = b""
LAST_SCREENSHOT_META: dict[str, Any] = {}
SNAPSHOT_GENERATION = 0

#: Roles whose contents can be revealed/activated through an AX action.
PRESSABLE_ROLES: frozenset[str] = frozenset({
    "button",
    "menu button",
    "menu item",
    "menu bar item",
    "checkbox",
    "radio button",
    "link",
    "tab",
    "cell",
    "pop up button",
    "disclosure triangle",
    "toolbar button",
    "color well",
    "incrementor",
})

INTERACTIVE_ROLES: frozenset[str] = frozenset({
    "button",
    "menu button",
    "toolbar button",
    "toggle button",
    "textfield",
    "text field",
    "textarea",
    "text area",
    "search field",
    "combo box",
    "pop up button",
    "entry",
    "menuitem",
    "menu item",
    "menu bar item",
    "checkbox",
    "check box",
    "radio",
    "radio button",
    "slider",
    "tab",
    "page tab",
    "link",
    "grid",
    "table",
    "listitem",
    "list item",
    "cell",
    "row",
    "scroll area",
    "disclosure triangle",
    "date field",
    "incrementor",
})

_CONTAINER_ROLES = frozenset({
    "application",
    "window",
    "sheet",
    "dialog",
    "group",
    "scroll area",
    "split group",
    "tab group",
    "table",
    "outline",
    "list",
    "browser",
    "web area",
    "menu bar",
    "menu",
    "toolbar",
    "unknown",
})


def clear_cache() -> None:
    """Remove all entries from the element cache."""
    ELEMENT_CACHE.clear()


def begin_snapshot() -> int:
    """Invalidate stale indexes and return the new snapshot generation.

    Every tool that returns element indexes starts a snapshot. Without this the
    cache grows forever and index N from an old tree can silently resolve to a
    different element.
    """
    global SNAPSHOT_GENERATION
    ELEMENT_CACHE.clear()
    SNAPSHOT_GENERATION += 1
    return SNAPSHOT_GENERATION


def add_element(cached: CachedElement) -> str:
    """Store an element in the current snapshot and return its index."""
    index = str(len(ELEMENT_CACHE))
    cached.generation = SNAPSHOT_GENERATION
    ELEMENT_CACHE[index] = cached
    return index


def normalize_role(role: str | None) -> str:
    """Normalize AX/AT-SPI/web roles: ``AXButton`` -> ``button``."""
    if not role:
        return ""
    text = str(role)
    if text.startswith("AX") and len(text) > 2:
        text = text[2:]
    text = text.replace("_", " ")
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def is_interactive_role(role: str | None) -> bool:
    return normalize_role(role) in INTERACTIVE_ROLES


def is_container_role(role: str | None) -> bool:
    return normalize_role(role) in _CONTAINER_ROLES


def is_pressable_role(role: str | None) -> bool:
    return normalize_role(role) in PRESSABLE_ROLES


def flat_elements(app: str | None = None) -> list[dict[str, Any]]:
    """Return flattened cached element metadata, optionally scoped to an app."""
    items = []
    for index, cached in ELEMENT_CACHE.items():
        if app is not None and cached.app and cached.app != app:
            continue
        items.append(
            {
                "element_index": index,
                "role": cached.role,
                "title": cached.title,
                "value": cached.value,
                "frame": cached.frame,
                "app": cached.app,
                "window": cached.window,
            }
        )
    return items


def element_from_index(element_index: str) -> CachedElement:
    """Look up a cached element by its index string."""
    if element_index not in ELEMENT_CACHE:
        raise RuntimeError(
            f"Unknown element_index {element_index!r}. Call get_app_state first and use an index "
            "from the latest tree; indexes expire whenever a new snapshot is returned."
        )
    return ELEMENT_CACHE[element_index]


def frame_center(frame: dict[str, float] | None) -> tuple[int, int]:
    """Extract rounded screen-point center coordinates from a frame dict."""
    if not frame:
        raise RuntimeError("The selected accessibility element does not expose a screen frame.")
    return int(round(frame["center_x"])), int(round(frame["center_y"]))


def generate_role_summary(
    role: str | None,
    title: str | None,
    value: Any = None,
    checked: bool | None = None,
) -> str:
    normalized = normalize_role(role)
    if not normalized:
        return ""
    if normalized in ("button", "push button", "toggle button"):
        return f"Button: {title or ''}"
    if normalized in ("textfield", "text field", "text", "entry", "search field", "textarea"):
        return f"Text Field [{value or ''}]"
    if normalized in ("checkbox", "check box"):
        return f"Checkbox [{'checked' if checked else 'unchecked'}]"
    if normalized in ("menuitem", "menu item"):
        return f"Menu Item: {title or ''}"
    return normalized


def is_visible(frame: dict[str, float] | None, screen_w: int, screen_h: int) -> bool:
    if frame is None:
        return False
    w = frame.get("width", 0)
    h = frame.get("height", 0)
    if w <= 0 or h <= 0:
        return False
    x = frame.get("x", 0)
    y = frame.get("y", 0)
    if x + w <= 0 or y + h <= 0:
        return False
    if x >= screen_w or y >= screen_h:
        return False
    return True


def count_tree_nodes(tree: dict[str, Any]) -> int:
    count = 1
    for child in tree.get("children", []):
        count += count_tree_nodes(child)
    return count


def filter_tree(tree: dict[str, Any], filter_type: str) -> dict[str, Any]:
    if not filter_type:
        return tree

    def _matches(node: dict[str, Any]) -> bool:
        normalized = normalize_role(node.get("role"))
        if filter_type == "interactive":
            return normalized in INTERACTIVE_ROLES
        if filter_type == "text":
            return bool(node.get("title") or node.get("value") or node.get("text"))
        return True

    def _prune(node: dict[str, Any]) -> dict[str, Any] | None:
        filtered_children = []
        for child in node.get("children", []):
            result = _prune(child)
            if result is not None:
                filtered_children.append(result)
        if _matches(node) or filtered_children:
            out = dict(node)
            if filtered_children:
                out["children"] = filtered_children
            elif "children" in out:
                del out["children"]
            return out
        return None

    result = _prune(tree)
    return result if result is not None else tree
