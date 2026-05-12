"""Tests für should_capitalize() aus core/cursor_context.py"""

import types

from core.cursor_context import _extract_context, should_capitalize


def _copy_attrs(attrs):
    def copy_fn(_element, attr, _unused):
        if attr in attrs:
            return 0, attrs[attr]
        return 1, None

    return copy_fn


def _parse_range(range_val, _range_type, _unused):
    return True, range_val


def _is_settable(value: bool):
    return lambda _element, _attr: (0, value)


def test_extract_context_accepts_writable_role_and_cursor_at_start():
    attrs = {
        "role": "AXTextArea",
        "value": "Hallo Welt",
        "range": types.SimpleNamespace(location=0),
    }

    assert (
        _extract_context(
            object(),
            _copy_attrs(attrs),
            _is_settable(False),
            _parse_range,
            "role",
            "value",
            "range",
            "cf_range",
        )
        == ""
    )


def test_extract_context_accepts_settable_value_without_known_role():
    attrs = {
        "role": "AXGroup",
        "value": "Hallo Welt",
        "range": types.SimpleNamespace(location=5),
    }

    assert (
        _extract_context(
            object(),
            _copy_attrs(attrs),
            _is_settable(True),
            _parse_range,
            "role",
            "value",
            "range",
            "cf_range",
        )
        == "Hallo"
    )


def test_extract_context_rejects_missing_cursor_range():
    attrs = {
        "role": "AXTextArea",
        "value": "Hallo Welt",
    }

    assert (
        _extract_context(
            object(),
            _copy_attrs(attrs),
            _is_settable(False),
            _parse_range,
            "role",
            "value",
            "range",
            "cf_range",
        )
        is None
    )


def test_extract_context_rejects_non_writable_element():
    attrs = {
        "role": "AXStaticText",
        "value": "Hallo Welt",
        "range": types.SimpleNamespace(location=5),
    }

    assert (
        _extract_context(
            object(),
            _copy_attrs(attrs),
            _is_settable(False),
            _parse_range,
            "role",
            "value",
            "range",
            "cf_range",
        )
        is None
    )


def test_extract_context_includes_newline_when_cursor_before_newline():
    # Cursor direkt vor '\n' (AX Off-by-One) → '\n' wird in Kontext eingeschlossen
    attrs = {
        "role": "AXTextArea",
        "value": "Zeile.\nNeue Zeile",
        "range": types.SimpleNamespace(location=6),  # position of '\n'
    }
    result = _extract_context(
        object(),
        _copy_attrs(attrs),
        _is_settable(False),
        _parse_range,
        "role",
        "value",
        "range",
        "cf_range",
    )
    assert result == "Zeile.\n"


def test_extract_context_includes_full_paragraph_break_when_cursor_before_newlines():
    # Codex/Electron kann den AX-Cursor vor "\n\n" melden, obwohl der Cursor
    # visuell im neuen Absatz steht. Der komplette Absatzumbruch zaehlt dann
    # zum Kontext.
    attrs = {
        "role": "AXTextArea",
        "value": "Erster Absatz.\n\nZweiter Absatz",
        "range": types.SimpleNamespace(location=len("Erster Absatz.")),
    }
    result = _extract_context(
        object(),
        _copy_attrs(attrs),
        _is_settable(False),
        _parse_range,
        "role",
        "value",
        "range",
        "cf_range",
    )
    assert result == "Erster Absatz.\n\n"


def test_extract_context_drops_placeholder_value_at_cursor_start():
    attrs = {
        "role": "AXTextArea",
        "value": "Nach Folgeänderungen fragen",
        "AXPlaceholderValue": "Nach Folgeänderungen fragen",
        "range": types.SimpleNamespace(location=0, length=0),
    }
    result = _extract_context(
        object(),
        _copy_attrs(attrs),
        _is_settable(False),
        _parse_range,
        "role",
        "value",
        "range",
        "cf_range",
    )
    assert result == ""


def test_extract_context_no_lookahead_for_non_newline():
    # Cursor vor normalem Zeichen → kein Look-ahead
    attrs = {
        "role": "AXTextArea",
        "value": "Hallo Welt",
        "range": types.SimpleNamespace(location=5),  # position of ' '
    }
    result = _extract_context(
        object(),
        _copy_attrs(attrs),
        _is_settable(False),
        _parse_range,
        "role",
        "value",
        "range",
        "cf_range",
    )
    assert result == "Hallo"


def test_kein_kontext_none():
    assert should_capitalize(None) is None


def test_leerer_string_satzanfang():
    assert should_capitalize("") is True


def test_nach_punkt_großschreiben():
    assert should_capitalize("Das ist ein Satz.") is True


def test_nach_ausrufezeichen():
    assert should_capitalize("Toll!") is True


def test_nach_fragezeichen():
    assert should_capitalize("Wirklich?") is True


def test_mitten_im_satz_kleinschreiben():
    assert should_capitalize("Das ist ein ") is False


def test_nach_komma_kleinschreiben():
    assert should_capitalize("Erstens schnell, ") is False


def test_nach_newline_großschreiben():
    assert should_capitalize("Zeile 1\n") is True


def test_nach_newline_mit_spaces_großschreiben():
    assert should_capitalize("Zeile 1\n   ") is True


def test_trailing_spaces_ignoriert():
    # Leerzeichen am Ende zählen nicht als Satzende
    assert should_capitalize("mitten im Satz   ") is False


def test_nur_leerzeichen_satzanfang():
    assert should_capitalize("   ") is True


def test_unicode_whitespace_wird_ignoriert():
    assert should_capitalize("mitten im Satz\u00a0") is False
