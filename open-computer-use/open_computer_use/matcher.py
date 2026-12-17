"""Element matching engine — finds UI elements from natural language descriptions."""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

ROLE_KEYWORDS: dict[str, set[str]] = {
    "button": {"button", "btn"},
    "menu button": {"menu button", "dropdown", "popup button", "pop up button"},
    "menu": {"menu", "menubar"},
    "menu item": {"menu item", "menuitem"},
    "menu bar item": {"menu bar item", "menubar item"},
    "text field": {"field", "textfield", "text field", "input", "textbox", "text box", "entry", "search field"},
    "tab": {"tab", "tabpanel", "tab panel"},
    "link": {"link", "hyperlink", "anchor"},
    "checkbox": {"checkbox", "check box", "toggle"},
    "radio button": {"radio", "radio button"},
    "slider": {"slider", "range"},
    "scroll area": {"scroll", "scrollbar", "scroll bar", "scroll area"},
    "table": {"table", "grid"},
    "list": {"list", "outline"},
    "dialog": {"dialog", "modal", "popup", "alert", "sheet"},
    "window": {"window", "pane", "panel"},
    "image": {"image", "img", "picture", "icon"},
    "static text": {"label", "heading", "caption", "text"},
}

ROLE_ALIASES: dict[str, str] = {}
for _canonical, _aliases in ROLE_KEYWORDS.items():
    for _alias in _aliases:
        ROLE_ALIASES[_alias] = _canonical


@dataclass
class ParsedDescription:
    tokens: list[str]
    quoted_phrases: list[str]
    role_hint: str | None


def parse_description(description: str) -> ParsedDescription:
    description = description.strip()
    if not description:
        return ParsedDescription(tokens=[], quoted_phrases=[], role_hint=None)

    quoted_phrases: list[str] = re.findall(r'"([^"]+)"|\'([^\']+)\'', description)
    quoted_phrases = [q[0] or q[1] for q in quoted_phrases]

    cleaned = re.sub(r'"[^"]*"|\'[^\']*\'', " ", description)
    raw_tokens = re.split(r"[\s,;|]+", cleaned)
    tokens: list[str] = []
    for token in raw_tokens:
        token_lower = token.lower().strip()
        if token_lower:
            tokens.append(token_lower)

    # Match multi-word role aliases first so "text field" beats the bare "text"
    # alias for static text, and "File menu" resolves to the menu role.
    lowered = " ".join(tokens)
    candidates: list[tuple[int, int, str]] = []
    for canonical, aliases in ROLE_KEYWORDS.items():
        for alias in aliases:
            if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", lowered):
                candidates.append((len(alias.split()), len(alias), canonical))
    role_hint: str | None = None
    if candidates:
        candidates.sort(reverse=True)
        role_hint = candidates[0][2]
    return ParsedDescription(tokens=tokens, quoted_phrases=quoted_phrases, role_hint=role_hint)


@dataclass
class ElementMatch:
    element_index: str
    role: str | None
    title: str | None
    frame: dict[str, float] | None
    score: float
    source: str
    app: str | None = None
    ocr_text: str | None = None
    coordinate_space: str = "screen"


def _normalize_role(role: str | None) -> str:
    if not role:
        return ""
    text = str(role)
    if text.startswith("AX") and len(text) > 2:
        text = text[2:]
    text = text.replace("_", " ")
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _text_score(parsed: ParsedDescription, title: str) -> float:
    """Score textual similarity. Zero means no real signal."""
    title_lower = str(title).lower().strip()
    if not title_lower:
        return 0.0
    score = 0.0
    signal = False

    for phrase in parsed.quoted_phrases:
        phrase_lower = phrase.lower().strip()
        if not phrase_lower:
            continue
        if phrase_lower == title_lower:
            score += 120
            signal = True
        elif phrase_lower in title_lower or title_lower in phrase_lower:
            score += 70
            signal = True

    non_role_tokens = [token for token in parsed.tokens if token not in ROLE_ALIASES]
    if non_role_tokens:
        matched = [token for token in non_role_tokens if token in title_lower]
        if len(matched) == len(non_role_tokens):
            score += 50
            signal = True
        elif matched:
            score += 18 * len(matched)
            signal = True
        else:
            # Fuzzy fallback for typos and truncation ("Setings", "Save as...").
            ratio = SequenceMatcher(None, " ".join(non_role_tokens), title_lower).ratio()
            if ratio >= 0.82:
                score += 35
                signal = True
            else:
                for token in non_role_tokens:
                    token_ratio = SequenceMatcher(None, token, title_lower).ratio()
                    if token_ratio >= 0.85:
                        score += 20
                        signal = True
                        break

    if parsed.tokens and parsed.tokens == non_role_tokens:
        # Whole description equals the title.
        if title_lower == " ".join(non_role_tokens):
            score += 40
    return score if signal else 0.0


def _score_element(
    parsed: ParsedDescription,
    role: str | None,
    title: str | None,
    frame: dict[str, float] | None,
    enabled: bool = True,
    *,
    screen_area: float | None = None,
) -> float:
    text_score = _text_score(parsed, title or "")
    role_normalized = _normalize_role(role)
    if not text_score:
        return 0.0

    score = text_score
    if parsed.role_hint and role_normalized == parsed.role_hint:
        score += 30
    elif parsed.role_hint and parsed.role_hint in role_normalized:
        score += 15

    # Prefer actual controls over giant containers that happen to contain the
    # text somewhere in their label.
    if role_normalized in {"button", "menu item", "menu bar item", "checkbox", "radio button",
                          "link", "tab", "text field", "search field", "combo box", "pop up button",
                          "cell", "disclosure triangle", "incrementor"}:
        score += 12
    if role_normalized in {"window", "application", "group", "scroll area", "split group", "toolbar"}:
        score -= 12
    if enabled is False:
        score -= 8

    if frame and screen_area:
        area = float(frame.get("width", 0)) * float(frame.get("height", 0))
        if area > screen_area * 0.5:
            score -= 25
    return score


def _score_ocr(parsed: ParsedDescription, text: str, confidence: float) -> float:
    text_score = _text_score(parsed, text)
    if not text_score:
        return 0.0
    return text_score + max(0.0, min(1.0, confidence)) * 5


def find_elements(
    description: str,
    elements: list[dict[str, Any]] | None = None,
    ocr_results: list[dict[str, Any]] | None = None,
    match_strategy: str = "combined",
    max_results: int = 5,
    min_score: float = 25.0,
    screen_area: float | None = None,
) -> list[ElementMatch]:
    parsed = parse_description(description)
    if not parsed.tokens and not parsed.quoted_phrases:
        return []

    use_a11y = match_strategy in ("accessibility", "combined", "auto")
    use_ocr = match_strategy in ("ocr", "combined", "auto")
    matches: list[ElementMatch] = []

    if use_a11y and elements:
        for elem in elements:
            idx = str(elem.get("element_index", elem.get("index", "")))
            role = elem.get("role")
            title = elem.get("title") or elem.get("label")
            if title is not None:
                title = str(title)
            frame = elem.get("frame")
            enabled = elem.get("enabled", True)
            score = _score_element(parsed, role, title, frame, enabled=enabled, screen_area=screen_area)
            if score >= min_score:
                matches.append(ElementMatch(
                    element_index=idx,
                    role=role,
                    title=title,
                    frame=frame,
                    score=round(score, 1),
                    source="accessibility",
                    app=elem.get("app"),
                    coordinate_space="screen",
                ))

    if use_ocr and ocr_results:
        for ocr_item in ocr_results:
            text = str(ocr_item.get("text", ""))
            confidence = float(ocr_item.get("confidence", 0.5))
            x = float(ocr_item.get("x", 0))
            y = float(ocr_item.get("y", 0))
            w = float(ocr_item.get("width", 0))
            h = float(ocr_item.get("height", 0))
            score = _score_ocr(parsed, text, confidence)
            if score >= min_score:
                matches.append(ElementMatch(
                    element_index="",
                    role=None,
                    title=text,
                    frame={
                        "x": x, "y": y, "width": w, "height": h,
                        "center_x": x + w / 2, "center_y": y + h / 2,
                    },
                    score=round(score, 1),
                    source="ocr",
                    ocr_text=text,
                    coordinate_space="screenshot",
                ))

    matches.sort(key=lambda item: item.score, reverse=True)

    # Collapse duplicates: the same control often exists in both the tree and
    # OCR. Accessibility wins because it is actionable.
    deduped: list[ElementMatch] = []
    for match in matches:
        duplicate = False
        for kept in deduped:
            if kept.source == match.source == "accessibility":
                if kept.element_index and kept.element_index == match.element_index:
                    duplicate = True
                    break
            if match.frame and kept.frame:
                if kept.coordinate_space == match.coordinate_space:
                    dist = abs(kept.frame.get("center_x", 0) - match.frame.get("center_x", 0)) + \
                           abs(kept.frame.get("center_y", 0) - match.frame.get("center_y", 0))
                    if dist < 8:
                        duplicate = True
                        break
                else:
                    # One point-space AX match and one pixel-space OCR match at
                    # the same visual location: compare titles to decide.
                    if (kept.title or "").strip().lower() == (match.title or "").strip().lower():
                        duplicate = True
                        break
            if match.source == "ocr" and kept.source == "accessibility":
                if (kept.title or "").strip().lower() == (match.title or "").strip().lower():
                    duplicate = True
                    break
        if not duplicate:
            deduped.append(match)
        if len(deduped) >= max_results:
            break

    return deduped[:max_results]


def match_center(match: ElementMatch) -> tuple[int, int]:
    if not match.frame:
        raise RuntimeError("Matched element has no frame/coordinates.")
    return int(round(match.frame["center_x"])), int(round(match.frame["center_y"]))
