"""
Liest den Text vor dem Cursor im aktuell fokussierten macOS-Textfeld.
Nutzt die macOS Accessibility API — direkt aus dem aufrufenden Thread.

Kein Clipboard, keine Keyboard-Simulation, kein visueller Effekt.
"""

import re
from typing import Optional

# PIDs für die AXManualAccessibility bereits aktiviert wurde (kein Re-Aktivieren nötig)
_ax_activated_pids: set[int] = set()

_WRITABLE_TEXT_ROLES: frozenset[str] = frozenset(
    {
        "AXTextField",
        "AXTextArea",
        "AXComboBox",
        "AXSearchField",
    }
)


def get_frontmost_bundle_id() -> Optional[str]:
    """Bundle-ID der vordersten App; None wenn nicht ermittelbar."""
    try:
        import AppKit  # type: ignore

        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return app.bundleIdentifier() if app else None
    except Exception:
        return None


def get_frontmost_app_name() -> Optional[str]:
    """Name der vordersten App; None wenn nicht ermittelbar."""
    try:
        import AppKit  # type: ignore

        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return app.localizedName() if app else None
    except Exception:
        return None


def get_context_before_cursor() -> Optional[str]:
    """
    Gibt den Text vor dem Cursor zurück, oder None wenn nicht lesbar.

    Strategie:
    1. AX API direkt (native macOS Apps: TextEdit, Notes, Pages, Safari)
    2. AX mit AXManualAccessibility-Aktivierung (Electron-Apps: Claude Code, VS Code, Notion)
    3. AX Deep-Tree-Traversal (sonstige Fälle)
    """
    context = _read_context_via_ax_direct()
    if context is not None:
        return context

    context = _read_context_via_ax_electron()
    if context is not None:
        return context

    return _read_context_via_ax_tree()


# ─────────────────────────────────────────────────────────────── Strategie 1


def _read_context_via_ax_direct() -> Optional[str]:
    """
    Liest kAXFocusedUIElementAttribute direkt vom App-Element.
    Funktioniert zuverlässig in nativen macOS-Apps (TextEdit, Notes, Pages …).
    """
    try:
        import AppKit  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXValueGetValue,
            kAXFocusedUIElementAttribute,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return None

        pid = frontmost.processIdentifier()
        name = frontmost.localizedName()
        app_el = AXUIElementCreateApplication(pid)

        err, focused = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedUIElementAttribute, None
        )
        if err != 0 or focused is None:
            print(
                f"[CursorContext] {name}: kAXFocusedUIElement err={err} → Electron-Fallback"
            )
            return None

        context = _extract_context(
            focused,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXValueGetValue,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )
        if context is not None:
            print(f"[CursorContext] AX-Direct OK ({name}): {context[-40:]!r}")
        return context

    except Exception as exc:
        print(f"[CursorContext] AX-Direct Fehler: {exc}")
        return None


# ─────────────────────────────────────────────────────────────── Strategie 2


def _read_context_via_ax_electron() -> Optional[str]:
    """
    Aktiviert AXManualAccessibility für Electron/Chromium-Apps und liest dann
    direkt kAXFocusedUIElementAttribute.

    Hintergrund: Chromium initialisiert seinen vollständigen AX-Baum erst wenn
    ein Assistive-Technology-Flag gesetzt wird. AXManualAccessibility=True
    aktiviert diesen Baum — danach funktioniert kAXFocusedUIElementAttribute
    wie bei nativen Apps, inkl. kAXValue und kAXSelectedTextRange.

    Kein Clipboard, keine Keyboard-Simulation, kein visueller Effekt.
    """
    try:
        import AppKit  # type: ignore
        import Foundation  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            AXUIElementSetAttributeValue,
            AXUIElementIsAttributeSettable,
            AXValueGetValue,
            kAXFocusedUIElementAttribute,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )
        import time

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return None

        pid = frontmost.processIdentifier()
        name = frontmost.localizedName()
        app_el = AXUIElementCreateApplication(pid)

        # AXManualAccessibility nur einmal pro App-Instanz setzen
        if pid not in _ax_activated_pids:
            true_val = Foundation.NSNumber.numberWithBool_(True)
            err_set = AXUIElementSetAttributeValue(
                app_el, "AXManualAccessibility", true_val
            )
            if err_set == 0:
                _ax_activated_pids.add(pid)
                print(f"[CursorContext] {name}: AXManualAccessibility aktiviert")
                time.sleep(0.15)  # Chromium Zeit geben den AX-Baum aufzubauen
            else:
                print(
                    f"[CursorContext] {name}: AXManualAccessibility nicht setzbar (err={err_set})"
                )
                return None

        # Jetzt fokussiertes Element direkt lesen (funktioniert nach Aktivierung)
        err, focused = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedUIElementAttribute, None
        )
        if err != 0 or focused is None:
            print(
                f"[CursorContext] {name}: kAXFocusedUIElement nach Aktivierung err={err}"
            )
            return None

        context = _extract_context(
            focused,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXValueGetValue,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )
        if context is not None:
            print(f"[CursorContext] AX-Electron OK ({name}): {context[-40:]!r}")
        return context

    except Exception as exc:
        print(f"[CursorContext] AX-Electron Fehler: {exc}")
        return None


# ─────────────────────────────────────────────────────────────── Strategie 3


def _read_context_via_ax_tree() -> Optional[str]:
    """
    Traversiert den AX-Baum vom fokussierten Fenster aus.
    Letzter Fallback für Apps die weder Strategie 1 noch 2 unterstützen.
    """
    try:
        import AppKit  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXValueGetValue,
            kAXFocusedWindowAttribute,
            kAXChildrenAttribute,
            kAXFocusedAttribute,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return None

        pid = frontmost.processIdentifier()
        name = frontmost.localizedName()
        app_el = AXUIElementCreateApplication(pid)

        err, window = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedWindowAttribute, None
        )
        if err != 0 or window is None:
            print(f"[CursorContext] {name}: kein Fenster (err={err})")
            return None

        def copy_attr(el, attr):
            return AXUIElementCopyAttributeValue(el, attr, None)

        def parse_range(rv):
            return AXValueGetValue(rv, kAXValueTypeCFRange, None)

        def is_settable(el, attr):
            return AXUIElementIsAttributeSettable(el, attr, None)

        context = _traverse(
            window,
            copy_attr,
            is_settable,
            parse_range,
            kAXChildrenAttribute,
            kAXFocusedAttribute,
            kAXRoleAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            depth=0,
            max_depth=10,
            max_children=40,
        )

        if context is not None:
            print(f"[CursorContext] AX-Tree OK ({name}): {context[-40:]!r}")
        else:
            print(f"[CursorContext] {name}: kein Textelement gefunden → None")
        return context

    except Exception as exc:
        print(f"[CursorContext] AX-Tree Fehler: {exc}")
        return None


def _traverse(
    element,
    copy_attr,
    is_settable,
    parse_range,
    ax_children,
    ax_focused,
    ax_role,
    ax_value,
    ax_range,
    depth,
    max_depth,
    max_children,
) -> Optional[str]:
    if depth > max_depth:
        return None

    err_f, focused_val = copy_attr(element, ax_focused)
    if err_f == 0 and focused_val:
        ctx = _extract_context_raw(
            element,
            copy_attr,
            is_settable,
            parse_range,
            ax_role,
            ax_value,
            ax_range,
        )
        if ctx is not None:
            return ctx

    err_c, children = copy_attr(element, ax_children)
    if err_c != 0 or children is None:
        return None

    for child in list(children)[:max_children]:
        result = _traverse(
            child,
            copy_attr,
            is_settable,
            parse_range,
            ax_children,
            ax_focused,
            ax_role,
            ax_value,
            ax_range,
            depth + 1,
            max_depth,
            max_children,
        )
        if result is not None:
            return result

    return None


# ─────────────────────────────────────────────────────────────── Hilfsfunktionen


def _extract_context(
    element,
    copy_fn,
    is_settable_fn,
    value_fn,
    ax_role,
    ax_value,
    ax_range,
    ax_value_type,
) -> Optional[str]:
    """Text + Cursor-Position aus AX-Element lesen (direkt-API-Variante)."""
    if not _is_writable_text_element(
        element, copy_fn, is_settable_fn, ax_role, ax_value
    ):
        return None

    err, value = copy_fn(element, ax_value, None)
    if err != 0 or value is None:
        return None

    err, range_val = copy_fn(element, ax_range, None)
    if err != 0 or range_val is None:
        return None

    ok, cf_range = value_fn(range_val, ax_value_type, None)
    if not ok or cf_range is None:
        return None

    try:
        cursor_pos = cf_range.location
        selection_len = getattr(cf_range, "length", 0)
    except AttributeError:
        cursor_pos = cf_range[0]
        selection_len = cf_range[1] if len(cf_range) > 1 else 0

    text_val = str(value)
    placeholder = _read_placeholder_text(element, copy_fn)
    if _is_placeholder_context(text_val, cursor_pos, selection_len, placeholder):
        return ""

    cursor_pos = _include_visual_newline_run(text_val, cursor_pos)
    return text_val[:cursor_pos]


def _extract_context_raw(
    element,
    copy_attr,
    is_settable,
    parse_range,
    ax_role,
    ax_value,
    ax_range,
) -> Optional[str]:
    """Text + Cursor-Position aus AX-Element lesen (Closure-Variante)."""

    def copy_fn(el, attr, _unused):
        return copy_attr(el, attr)

    if not _is_writable_text_element(element, copy_fn, is_settable, ax_role, ax_value):
        return None

    err_v, value = copy_attr(element, ax_value)
    if err_v != 0 or value is None:
        return None

    err_r, range_val = copy_attr(element, ax_range)
    if err_r != 0 or range_val is None:
        return None

    ok, cf_range = parse_range(range_val)
    if not ok or cf_range is None:
        return None

    try:
        cursor_pos = cf_range.location
        selection_len = getattr(cf_range, "length", 0)
    except AttributeError:
        cursor_pos = cf_range[0]
        selection_len = cf_range[1] if len(cf_range) > 1 else 0

    text_val = str(value)
    placeholder = _read_placeholder_text(element, copy_fn)
    if _is_placeholder_context(text_val, cursor_pos, selection_len, placeholder):
        return ""

    cursor_pos = _include_visual_newline_run(text_val, cursor_pos)
    return text_val[:cursor_pos]


def _include_visual_newline_run(text_val: str, cursor_pos: int) -> int:
    """
    Manche Editoren (u.a. VS Code/Cursor/Codex) melden cursor_pos vor dem
    Zeilenumbruch, obwohl der Cursor visuell auf der naechsten Zeile steht.
    Bei Absatzumbruechen muss die komplette Newline-Sequenz eingeschlossen
    werden, sonst wird spaeter vor dem zweiten '\n' eingefuegt.
    """
    while cursor_pos < len(text_val) and text_val[cursor_pos] == "\n":
        cursor_pos += 1
    return cursor_pos


def _read_placeholder_text(element, copy_fn) -> Optional[str]:
    try:
        err, placeholder = copy_fn(element, "AXPlaceholderValue", None)
    except Exception:
        return None
    if err != 0 or placeholder is None:
        return None
    return str(placeholder)


def _is_placeholder_context(
    text_val: str,
    cursor_pos: int,
    selection_len: int,
    placeholder: Optional[str],
) -> bool:
    return (
        bool(placeholder)
        and text_val == placeholder
        and cursor_pos == 0
        and selection_len == 0
    )


def _is_writable_text_element(
    element,
    copy_fn,
    is_settable_fn,
    ax_role,
    ax_value,
) -> bool:
    """True wenn das AX-Element ein plausibel beschreibbares Textelement ist."""
    err_role, role = copy_fn(element, ax_role, None)
    if err_role == 0 and str(role) in _WRITABLE_TEXT_ROLES:
        return True

    try:
        err_settable, settable = is_settable_fn(element, ax_value)
    except Exception:
        return False
    return err_settable == 0 and bool(settable)


# ─────────────────────────────────────────────────────────────── Kapitalisierung


def should_capitalize(context: Optional[str]) -> Optional[bool]:
    """
    True  → Satzanfang erkannt → großschreiben
    False → mitten im Satz     → kleinschreiben
    None  → Kontext unbekannt  → Whisper-Output unverändert lassen
    """
    if context is None:
        return None
    if not context.strip():
        return True

    # Satzende per Zeilenumbruch erkennen, auch wenn danach nur horizontales Whitespace kommt.
    if re.search(r"\n[^\S\n]*$", context):
        return True

    stripped = re.sub(r"[^\S\n]+$", "", context)
    if not stripped:
        return True
    return stripped[-1] in ".!?\n"
