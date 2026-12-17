from __future__ import annotations

from typing import Any

DEFAULT_MAX_DEPTH = 7
DEFAULT_MAX_ELEMENTS = 200

COORD_SPACE = {
    "type": "string",
    "enum": ["screenshot", "screen"],
    "default": "screenshot",
    "description": (
        "'screenshot' = pixels of the image returned by get_app_state (default). "
        "'screen' = macOS screen points, the space used by accessibility frames."
    ),
}

APP_PARAM = {
    "type": "string",
    "description": "App name, bundle identifier, or path (e.g. 'Safari', 'com.apple.finder').",
}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_app_state",
        "description": (
            "Activate or launch an app and return its windows, indexed accessibility tree "
            "(all windows + menu bar), screenshot, screen geometry and permission status. "
            "Call this first. Every call starts a new element snapshot: older indexes expire."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app": APP_PARAM,
                "max_depth": {"type": "integer", "minimum": 1, "maximum": 20, "default": DEFAULT_MAX_DEPTH},
                "max_elements": {"type": "integer", "minimum": 10, "maximum": 3000, "default": DEFAULT_MAX_ELEMENTS},
                "window_index": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Only walk this window (index from the 'windows' array).",
                },
                "include_menubar": {"type": "boolean", "default": True},
                "include_screenshot": {"type": "boolean", "default": True},
                "annotate_screenshot": {
                    "type": "boolean",
                    "default": False,
                    "description": "Draw numbered boxes over the screenshot using the accessibility frames.",
                },
                "filter": {
                    "type": "string",
                    "enum": ["interactive", "text"],
                    "description": "'interactive' keeps actionable controls; 'text' keeps labeled nodes.",
                },
            },
            "required": ["app"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_apps",
        "description": (
            "List user-facing running apps (plus optional recent/installed apps). "
            "Background daemons and helper processes are excluded unless include_background is true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_recent": {"type": "boolean", "default": True},
                "recent_days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 14},
                "include_installed": {"type": "boolean", "default": False},
                "include_background": {"type": "boolean", "default": False},
                "query": {"type": "string", "description": "Filter by name, bundle id, or path."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_status",
        "description": (
            "Diagnose the server: backend, Accessibility + Screen Recording permission, display "
            "geometry/coordinate spaces, safety limits and tool latency. Call this when any tool "
            "returns an error or screenshots look black."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_windows",
        "description": "List an app's windows with index, title, frame, and main/focused state.",
        "inputSchema": {
            "type": "object",
            "properties": {"app": APP_PARAM},
            "required": ["app"],
            "additionalProperties": False,
        },
    },
    {
        "name": "focus_window",
        "description": "Raise and focus one window of an app by index or exact title.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "app": APP_PARAM,
                "window_index": {"type": "integer", "minimum": 0, "default": 0},
                "title": {"type": "string", "description": "Exact window title; overrides window_index when matched."},
            },
            "required": ["app"],
            "additionalProperties": False,
        },
    },
    {
        "name": "click",
        "description": (
            "Click an accessibility element (preferred) or a coordinate. Element clicks use AXPress "
            "for real controls and fall back to a mouse click at the frame center."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_index": {"type": "string", "description": "Index from the latest get_app_state tree."},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "coordinate_space": COORD_SPACE,
                "click_count": {"type": "integer", "minimum": 1, "maximum": 4, "default": 1},
                "mouse_button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "drag",
        "description": "Drag from one coordinate to another.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from_x": {"type": "number"},
                "from_y": {"type": "number"},
                "to_x": {"type": "number"},
                "to_y": {"type": "number"},
                "coordinate_space": COORD_SPACE,
                "duration": {"type": "number", "minimum": 0, "default": 0.35},
            },
            "required": ["from_x", "from_y", "to_x", "to_y"],
            "additionalProperties": False,
        },
    },
    {
        "name": "press_key",
        "description": (
            "Press a key or chord. Accepts 'cmd+shift+t', 'cmd shift t', 'Return', 'Escape', "
            "'Page_Down', 'F5', or 'KP_1'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
    },
    {
        "name": "type_text",
        "description": (
            "Type literal text into the focused control. Short ASCII uses key events; unicode, "
            "newlines and long text use clipboard paste with clipboard restoration."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "scroll",
        "description": "Scroll at an element or coordinate. pages=1 is about one screenful.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_index": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "coordinate_space": COORD_SPACE,
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "pages": {"type": "number", "minimum": 0, "default": 1},
            },
            "required": ["direction"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_value",
        "description": (
            "Set the value of a text field. Tries AXValue first, then click + select-all + paste, "
            "and reports whether the new value was read back."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_index": {"type": "string"},
                "value": {"type": "string"},
            },
            "required": ["element_index", "value"],
            "additionalProperties": False,
        },
    },
    {
        "name": "perform_secondary_action",
        "description": (
            "Invoke an accessibility action such as AXPress, AXShowMenu, AXIncrement, AXDecrement, "
            "AXConfirm, AXRaise. Case and AX prefix are optional."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_index": {"type": "string"},
                "action": {"type": "string"},
            },
            "required": ["element_index", "action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "analyze_screenshot",
        "description": (
            "Capture the screen, OCR it with the macOS Vision framework (Tesseract fallback), and "
            "return text boxes plus an annotated image. Use when the accessibility tree is thin."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ocr": {"type": "boolean", "default": True},
                "annotate": {"type": "boolean", "default": True},
                "app": {"type": "string", "description": "Optional app to activate and include its tree."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "screenshot_diff",
        "description": (
            "Compare two screenshots with per-pixel tolerance and return merged changed regions. "
            "Use before='last' to compare against the previous capture."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "before": {"type": "string", "description": "Base64 PNG or 'last'."},
                "after": {"type": "string", "description": "Base64 PNG; omit to capture now."},
                "threshold": {"type": "number", "minimum": 0, "maximum": 100, "default": 0.5},
                "tolerance": {"type": "integer", "minimum": 0, "maximum": 255, "default": 12},
            },
            "required": ["before"],
            "additionalProperties": False,
        },
    },
    {
        "name": "visual_click",
        "description": (
            "Find a control described in natural language and click it. Matches accessibility "
            "titles first, then OCR text, and refuses to click when nothing really matches."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "app": {"type": "string"},
                "click_count": {"type": "integer", "minimum": 1, "maximum": 4, "default": 1},
                "mouse_button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "match_strategy": {
                    "type": "string",
                    "enum": ["auto", "accessibility", "ocr", "combined"],
                    "default": "combined",
                },
            },
            "required": ["description"],
            "additionalProperties": False,
        },
    },
    {
        "name": "visual_locate",
        "description": (
            "Locate controls matching a description without clicking. Returns scores, source and "
            "a click_point_screen in macOS screen points for every match."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "app": {"type": "string"},
                "match_strategy": {
                    "type": "string",
                    "enum": ["auto", "accessibility", "ocr", "combined"],
                    "default": "combined",
                },
                "max_results": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            "required": ["description"],
            "additionalProperties": False,
        },
    },
    {
        "name": "wait_for",
        "description": (
            "Poll until text/element appears (condition='text' or 'element'), the screen changes "
            "('change'), or rendering settles ('stable'). Prefer this over fixed sleeps."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "condition": {"type": "string", "enum": ["text", "element", "change", "stable"], "default": "text"},
                "text": {"type": "string", "description": "Text or quoted label to wait for."},
                "app": {"type": "string"},
                "timeout_ms": {"type": "integer", "minimum": 100, "maximum": 120000, "default": 8000},
                "interval_ms": {"type": "integer", "minimum": 50, "maximum": 5000, "default": 250},
                "match_strategy": {
                    "type": "string",
                    "enum": ["auto", "accessibility", "ocr", "combined"],
                    "default": "combined",
                },
                "threshold": {"type": "number", "minimum": 0, "maximum": 100, "default": 0.5},
            },
            "additionalProperties": False,
        },
    },
]
