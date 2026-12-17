from __future__ import annotations

from unittest.mock import patch

from open_computer_use.backends import macos


class FakeNumber(int):
    """Simulates PyObjC's __NSCFNumber, an int subclass with no str helpers."""

    def lower(self):  # pragma: no cover - would raise on the real object
        raise AttributeError("'__NSCFNumber' object has no attribute 'lower'")


def test_scalarize_normalizes_int_subclasses():
    value = macos.scalarize(FakeNumber(7))
    assert type(value) is int
    assert value == 7


def test_scalarize_keeps_strings():
    assert macos.scalarize("Submit") == "Submit"
    assert macos.scalarize("x" * 500).endswith("...")


def test_element_key_uses_description_as_title():
    element = object()
    values = {
        macos.AX_ROLE: "AXButton",
        macos.AX_TITLE: None,
        macos.AX_DESCRIPTION: "All Clear",
    }

    def fake_copy(_element, attribute):
        return values.get(attribute)

    with patch.object(macos, "ax_copy", side_effect=fake_copy), \
            patch.object(macos, "ax_frame", return_value={"x": 1, "y": 2, "width": 3, "height": 4}):
        key = macos._element_key(element)
    assert key[:2] == ("AXButton", "All Clear")


def test_dedupe_elements_collapses_identical_wrappers():
    element = object()

    def fake_copy(_element, attribute):
        return {"AXRole": "AXWindow", "AXTitle": "Calculator", "AXDescription": None}.get(attribute)

    with patch.object(macos, "ax_copy", side_effect=fake_copy), \
            patch.object(macos, "ax_frame", return_value={"x": 0, "y": 0, "width": 10, "height": 10}):
        unique = macos._dedupe_elements([element, object(), object()])
    assert len(unique) == 1


def test_matcher_coerces_non_string_titles():
    from open_computer_use.matcher import find_elements

    matches = find_elements("1", elements=[{"element_index": "0", "role": "AXButton", "title": 1}])
    assert matches
    assert matches[0].element_index == "0"
