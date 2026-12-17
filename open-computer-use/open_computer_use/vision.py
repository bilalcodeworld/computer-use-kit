from __future__ import annotations

import io
from typing import Any

ROLE_COLORS: dict[str, tuple[int, int, int]] = {
    "button": (66, 133, 244),
    "text": (52, 168, 83),
    "static text": (52, 168, 83),
    "textfield": (251, 188, 4),
    "text field": (251, 188, 4),
    "link": (255, 109, 1),
    "image": (171, 71, 188),
    "menu": (0, 172, 193),
    "menu bar": (0, 172, 193),
    "window": (120, 144, 156),
    "dialog": (255, 167, 38),
    "tab": (141, 110, 99),
    "checkbox": (0, 150, 136),
    "radio button": (233, 30, 99),
    "slider": (63, 81, 181),
    "scroll": (158, 158, 158),
    "table": (121, 85, 72),
    "list": (96, 125, 139),
}

DEFAULT_COLOR = (33, 33, 33)


def _normalize_role(role: str | None) -> str:
    if not role:
        return ""
    text = str(role)
    if text.startswith("AX") and len(text) > 2:
        text = text[2:]
    text = text.replace("_", " ")
    import re

    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _role_color(role: str | None) -> tuple[int, int, int]:
    return ROLE_COLORS.get(_normalize_role(role), DEFAULT_COLOR)


def _vision_ocr(image_bytes: bytes) -> list[dict[str, Any]] | None:
    """Native macOS OCR. Much faster and more accurate than Tesseract."""
    try:
        import Quartz  # type: ignore
        import Vision  # type: ignore
    except Exception:
        return None
    try:
        source = Quartz.CGImageSourceCreateWithData(image_bytes, None)
        if source is None:
            return None
        cg_image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
        if cg_image is None:
            return None
        width = float(Quartz.CGImageGetWidth(cg_image))
        height = float(Quartz.CGImageGetHeight(cg_image))
        if width <= 0 or height <= 0:
            return None

        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(getattr(Vision, "VNRequestTextRecognitionLevelAccurate", 0))
        request.setUsesLanguageCorrection_(True)
        if hasattr(request, "setAutomaticallyDetectsLanguage_"):
            request.setAutomaticallyDetectsLanguage_(True)
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, {})
        ok, error = handler.performRequests_error_([request], None)
        if not ok:
            return None

        results: list[dict[str, Any]] = []
        for observation in request.results() or []:
            candidates = observation.topCandidates_(1)
            if not candidates:
                continue
            text = str(candidates[0].string())
            if not text.strip():
                continue
            box = observation.boundingBox()
            x = float(box.origin.x) * width
            y = (1.0 - float(box.origin.y) - float(box.size.height)) * height
            w = float(box.size.width) * width
            h = float(box.size.height) * height
            results.append(
                {
                    "text": text,
                    "x": int(round(x)),
                    "y": int(round(y)),
                    "width": int(round(w)),
                    "height": int(round(h)),
                    "confidence": round(float(candidates[0].confidence()), 3),
                    "source": "vision",
                }
            )
        results.sort(key=lambda item: (item["y"], item["x"]))
        return results
    except Exception:
        return None


def _tesseract_ocr(image_bytes: bytes) -> list[dict[str, Any]]:
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return []

    try:
        image = Image.open(io.BytesIO(image_bytes))
        # Upscale small captures: Tesseract struggles below ~12px cap height.
        if image.width < 1200:
            image = image.resize((image.width * 2, image.height * 2), Image.LANCZOS)
            scale = 2
        else:
            scale = 1
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        results = []
        for i in range(len(data["text"])):
            text = data["text"][i].strip()
            if not text:
                continue
            conf = float(data["conf"][i])
            if conf < 0:
                continue
            results.append(
                {
                    "text": text,
                    "x": int(data["left"][i] / scale),
                    "y": int(data["top"][i] / scale),
                    "width": int(data["width"][i] / scale),
                    "height": int(data["height"][i] / scale),
                    "confidence": round(conf / 100.0, 3),
                    "source": "tesseract",
                }
            )
        return results
    except Exception:
        return []


def ocr_extract(image_bytes: bytes, prefer: str = "auto") -> list[dict[str, Any]]:
    """Extract text blocks with pixel-space bounding boxes.

    Uses the macOS Vision framework when available and falls back to Tesseract.
    """
    if prefer in ("auto", "vision"):
        results = _vision_ocr(image_bytes)
        if results is not None:
            return results
        if prefer == "vision":
            return []
    return _tesseract_ocr(image_bytes)


def _image_rect(frame: dict[str, Any], image_size: tuple[int, int], displays: Any = None) -> tuple[int, int, int, int] | None:
    """Convert a point-space frame to image pixel coordinates."""
    from .display import point_to_pixel, virtual_bounds_pixels

    if not frame:
        return None
    x = float(frame.get("x", 0))
    y = float(frame.get("y", 0))
    width = float(frame.get("width", 0))
    height = float(frame.get("height", 0))
    if width <= 0 or height <= 0:
        return None
    bounds = virtual_bounds_pixels(displays)
    left, top = point_to_pixel(x, y, displays)
    right, bottom = point_to_pixel(x + width, y + height, displays)
    left_px = left - bounds["x"]
    top_px = top - bounds["y"]
    right_px = right - bounds["x"]
    bottom_px = bottom - bounds["y"]
    image_w, image_h = image_size
    left_px = max(0, min(image_w, left_px))
    top_px = max(0, min(image_h, top_px))
    right_px = max(0, min(image_w, right_px))
    bottom_px = max(0, min(image_h, bottom_px))
    if right_px - left_px < 1 or bottom_px - top_px < 1:
        return None
    return int(left_px), int(top_px), int(right_px), int(bottom_px)


def annotate_screenshot(
    image_bytes: bytes,
    elements: list[dict[str, Any]],
    *,
    displays: Any = None,
    frames_are_pixels: bool = False,
) -> bytes:
    """Draw labeled bounding boxes for each element onto a screenshot."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font = None
    for font_path in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            font = ImageFont.truetype(font_path, 16)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    for elem in elements:
        frame = elem.get("frame")
        if not frame:
            continue
        if frames_are_pixels:
            box = (
                int(frame.get("x", 0)),
                int(frame.get("y", 0)),
                int(frame.get("x", 0) + frame.get("width", 0)),
                int(frame.get("y", 0) + frame.get("height", 0)),
            )
        else:
            converted = _image_rect(frame, image.size, displays)
            if converted is None:
                continue
            box = converted
        x1, y1, x2, y2 = box

        color = _role_color(elem.get("role"))
        index = str(elem.get("index", elem.get("element_index", "")))
        label = index

        draw.rectangle([x1, y1, x2, y2], fill=color + (40,), outline=color + (210,), width=2)
        text_bbox = font.getbbox(label) if hasattr(font, "getbbox") else (0, 0, len(label) * 9, 14)
        tw = text_bbox[2] - text_bbox[0] + 8
        th = text_bbox[3] - text_bbox[1] + 6
        label_y = y1 - th
        if label_y < 0:
            label_y = y1
        draw.rectangle([x1, label_y, x1 + tw, label_y + th], fill=color + (230,))
        draw.text((x1 + 4, label_y + 1), label, fill=(255, 255, 255, 255), font=font)

    composite = Image.alpha_composite(image, overlay).convert("RGB")
    buf = io.BytesIO()
    composite.save(buf, format="PNG")
    return buf.getvalue()


def _merge_blocks(blocks: list[dict[str, Any]], gap: int = 8) -> list[dict[str, Any]]:
    """Merge adjacent changed blocks into bounding boxes."""
    merged: list[dict[str, Any]] = []
    for block in blocks:
        x1, y1 = block["x"], block["y"]
        x2, y2 = x1 + block["width"], y1 + block["height"]
        candidates = [
            item for item in merged
            if not (x2 + gap < item["x"] or item["x"] + item["width"] + gap < x1
                    or y2 + gap < item["y"] or item["y"] + item["height"] + gap < y1)
        ]
        if not candidates:
            merged.append(dict(block))
            continue
        target = candidates[0]
        target["x"] = min(target["x"], x1)
        target["y"] = min(target["y"], y1)
        target["width"] = max(target["x"] + target["width"], x2) - target["x"]
        target["height"] = max(target["y"] + target["height"], y2) - target["y"]
        target["percentage"] = max(target.get("percentage", 0), block.get("percentage", 0))
        for extra in candidates[1:]:
            target["x"] = min(target["x"], extra["x"])
            target["y"] = min(target["y"], extra["y"])
            target["width"] = max(target["x"] + target["width"], extra["x"] + extra["width"]) - target["x"]
            target["height"] = max(target["y"] + target["height"], extra["y"] + extra["height"]) - target["y"]
            merged.remove(extra)
    return merged


def diff_screenshots(
    before_bytes: bytes,
    after_bytes: bytes,
    threshold: float = 0.5,
    tolerance: int = 12,
) -> dict[str, Any]:
    """Compare two screenshots and report changed regions above the threshold.

    ``tolerance`` is the per-channel difference that still counts as unchanged
    (antialiasing, shadows and text rendering all produce small noise).
    ``threshold`` is the minimum percentage of changed pixels in a block.
    Regions are merged into bounding boxes rather than returned as tiles.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return {"changed": False, "regions": [], "diff_image": b"", "change_percent": 0.0}

    before_img = Image.open(io.BytesIO(before_bytes)).convert("RGB")
    after_img = Image.open(io.BytesIO(after_bytes)).convert("RGB")
    if before_img.size != after_img.size:
        after_img = after_img.resize(before_img.size)

    before_arr = np.array(before_img, dtype=np.int16)
    after_arr = np.array(after_img, dtype=np.int16)
    diff = np.abs(before_arr - after_arr)
    changed_mask = np.max(diff, axis=2) > int(tolerance)

    total_pixels = changed_mask.size
    changed_pixels = int(np.sum(changed_mask))
    overall_pct = (changed_pixels / total_pixels * 100) if total_pixels > 0 else 0.0

    if overall_pct < threshold:
        return {"changed": False, "regions": [], "diff_image": b"", "change_percent": round(overall_pct, 2)}

    block_size = 32
    blocks = []
    h, w = changed_mask.shape
    for by in range(0, h, block_size):
        for bx in range(0, w, block_size):
            block = changed_mask[by:by + block_size, bx:bx + block_size]
            block_changed = int(np.sum(block))
            if block_changed == 0:
                continue
            pct = block_changed / block.size * 100
            if pct >= min(threshold, 2.0):
                blocks.append({
                    "x": int(bx),
                    "y": int(by),
                    "width": min(block_size, w - bx),
                    "height": min(block_size, h - by),
                    "percentage": round(pct, 1),
                })
    regions = _merge_blocks(blocks)

    diff_visual = np.zeros_like(after_arr, dtype=np.uint8)
    diff_visual[changed_mask] = [235, 64, 52]
    diff_img = Image.fromarray(diff_visual)
    buf = io.BytesIO()
    diff_img.save(buf, format="PNG")

    return {
        "changed": True,
        "regions": regions,
        "diff_image": buf.getvalue(),
        "change_percent": round(overall_pct, 2),
        "changed_pixels": changed_pixels,
        "tolerance": tolerance,
    }


def describe_elements(elements: list[dict[str, Any]]) -> str:
    """Generate a human-readable summary of detected UI elements."""
    if not elements:
        return "No UI elements detected."

    role_counts: dict[str, int] = {}
    labels: list[str] = []
    for elem in elements:
        role = _normalize_role(elem.get("role")) or "unknown"
        role_counts[role] = role_counts.get(role, 0) + 1
        label = elem.get("label") or elem.get("title") or ""
        if label and len(labels) < 20:
            labels.append(f"{role} '{label}'")

    parts = [f"{count} {role}{'s' if count > 1 else ''}" for role, count in sorted(role_counts.items())]
    summary = f"Visible elements: {', '.join(parts)}."

    if labels:
        summary += " Including: " + ", ".join(labels)
        if len(labels) >= 20:
            summary += ", ..."

    return summary
