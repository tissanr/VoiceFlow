"""
Text-Injektion an der aktuellen Cursor-Position.

Strategie:
  1. Unix-Socket → C-Launcher (VoiceFlow.app) sendet Unicode-Keyboard-Events
     → Primär wenn über VoiceFlow.app gestartet
  2. Keyboard-Typing via CGEvent (kein Clipboard-Zugriff)
     → Fallback für Terminal-Start (python erbt Accessibility von Terminal)

Wichtig: Dieser Pfad berührt die Zwischenablage nicht. Wenn kein zuverlässiger
Cursor vorhanden ist, muss der Aufrufer copy_to_clipboard() verwenden.
"""

import time
import socket as _socket
import threading
from typing import Optional


SOCKET_PATH = "/tmp/.voiceflow_inject.sock"
_BASE_FOCUS_DELAY_S = 0.04
_LONG_TEXT_FOCUS_DELAY_S = 0.06
_SOCKET_TIMEOUT_S = 0.8
_CLIPBOARD_TIMEOUT_S = 1.0
_PASTE_RESTORE_DELAY_S = 0.35


def _initial_focus_delay(text: str) -> float:
    """Kurze adaptive Pause nach Hotkey-Loslassen, bevor Events gesendet werden."""
    if "\n" in text or len(text) > 180:
        return _LONG_TEXT_FOCUS_DELAY_S
    return _BASE_FOCUS_DELAY_S


def copy_to_clipboard(text: str) -> bool:
    """Kopiert Text in die Zwischenablage ohne Injektion."""
    if not text:
        return False
    if _set_clipboard_text(text):
        print(f"[Clipboard] Text kopiert ({len(text)} Zeichen)")
        return True
    return False


def _run_clipboard_on_main(operation, *, label: str):
    try:
        import Foundation  # type: ignore

        if Foundation.NSThread.isMainThread():
            return operation()

        done = threading.Event()
        result = {"value": None}

        def _run_on_main():
            try:
                result["value"] = operation()
            finally:
                done.set()

        Foundation.NSOperationQueue.mainQueue().addOperationWithBlock_(_run_on_main)
        if done.wait(_CLIPBOARD_TIMEOUT_S):
            return result["value"]

        print(f"[Clipboard] Timeout bei {label} auf dem Main Thread")
        return None
    except Exception as exc:
        print(f"[Clipboard] Fehler bei {label}: {exc}")
        return None


def _get_clipboard_snapshot():
    """Sichert alle Pasteboard-Items mit ihren Datentypen."""
    try:
        import AppKit  # type: ignore

        def _read():
            pb = AppKit.NSPasteboard.generalPasteboard()
            snapshot = []
            for item in pb.pasteboardItems() or []:
                item_data = []
                for type_name in item.types() or []:
                    data = item.dataForType_(type_name)
                    if data is not None:
                        item_data.append((type_name, data))
                snapshot.append(item_data)
            return snapshot

        snapshot = _run_clipboard_on_main(_read, label="Lesen")
        if snapshot is None:
            return False, None
        return True, snapshot
    except Exception as exc:
        print(f"[Clipboard] Lesen fehlgeschlagen: {exc}")
        return False, None


def _restore_clipboard_snapshot(snapshot) -> bool:
    """Stellt vorherige Pasteboard-Items wieder her oder leert das Clipboard."""
    try:
        import AppKit  # type: ignore

        def _restore() -> bool:
            pb = AppKit.NSPasteboard.generalPasteboard()
            pb.clearContents()
            if not snapshot:
                return True

            restored_items = []
            for item_data in snapshot:
                item = AppKit.NSPasteboardItem.alloc().init()
                for type_name, data in item_data:
                    item.setData_forType_(data, type_name)
                restored_items.append(item)
            return bool(pb.writeObjects_(restored_items))

        ok = _run_clipboard_on_main(_restore, label="Wiederherstellen")
        if ok is None:
            return False
        return bool(ok)
    except Exception as exc:
        print(f"[Clipboard] Wiederherstellen fehlgeschlagen: {exc}")
        return False


def _get_clipboard_text() -> Optional[str]:
    try:
        import AppKit  # type: ignore

        def _read():
            pb = AppKit.NSPasteboard.generalPasteboard()
            return pb.stringForType_(AppKit.NSPasteboardTypeString)

        return _run_clipboard_on_main(_read, label="Text-Lesen")
    except Exception as exc:
        print(f"[Clipboard] Text-Lesen fehlgeschlagen: {exc}")
        return None


def _restore_clipboard_text(text: Optional[str]) -> bool:
    if text is None:
        return _clear_clipboard()
    return _set_clipboard_text(text)


def _clear_clipboard() -> bool:
    try:
        import AppKit  # type: ignore

        def _clear() -> bool:
            AppKit.NSPasteboard.generalPasteboard().clearContents()
            return True

        ok = _run_clipboard_on_main(_clear, label="Leeren")
        if ok is None:
            return False
        return bool(ok)
    except Exception as exc:
        print(f"[Clipboard] Leeren fehlgeschlagen: {exc}")
        return False


def _set_clipboard_text(text: str) -> bool:
    """Setzt und verifiziert den Text im NSPasteboard auf dem Main Thread."""
    try:
        import AppKit  # type: ignore

        def _write() -> bool:
            pb = AppKit.NSPasteboard.generalPasteboard()
            pb.clearContents()
            ok = bool(pb.setString_forType_(text, AppKit.NSPasteboardTypeString))
            if not ok:
                return False
            return pb.stringForType_(AppKit.NSPasteboardTypeString) == text

        ok = _run_clipboard_on_main(_write, label="Setzen")
        if ok is None:
            return False
        return bool(ok)
    except Exception as exc:
        print(f"[Clipboard] Fehler: {exc}")
        return False


def paste_text(text: str) -> bool:
    """Fügt Text per temporärem Clipboard + Cmd+V ein und restauriert danach."""
    if not text:
        return False

    snapshot_ok, snapshot = _get_clipboard_snapshot()
    if not snapshot_ok:
        print("[Clipboard] Paste abgebrochen: Clipboard konnte nicht gelesen werden")
        return False
    previous_text = _get_clipboard_text()

    try:
        if not _set_clipboard_text(text):
            print("[Clipboard] Paste abgebrochen: temporäres Setzen fehlgeschlagen")
            return False
        pasted = trigger_paste()
        if not pasted:
            print("[Inject] Paste fehlgeschlagen; Clipboard wird restauriert")
        return pasted
    finally:
        time.sleep(_PASTE_RESTORE_DELAY_S)
        restore_ok = _restore_clipboard_snapshot(snapshot)
        if restore_ok:
            print("[Clipboard] Ursprünglicher Inhalt wiederhergestellt")
        else:
            print("[Clipboard] Wiederherstellung fehlgeschlagen")
        _clear_generated_text_if_left(text, previous_text)


def _clear_generated_text_if_left(text: str, previous_text: Optional[str]) -> None:
    """Best-effort Guard: generierten Text nach Paste nie im Clipboard lassen."""
    current_text = _get_clipboard_text()
    if current_text != text or previous_text == text:
        return
    if previous_text is not None:
        if _set_clipboard_text(previous_text):
            print("[Clipboard] Vorheriger Text nach Restore erneut gesetzt")
        else:
            print(
                "[Clipboard] Vorheriger Text konnte nach Restore nicht gesetzt werden"
            )
        return
    if _clear_clipboard():
        print("[Clipboard] Generierter Text nach Restore entfernt")
    else:
        print("[Clipboard] Generierter Text konnte nicht entfernt werden")


def insert_text_direct(text: str, cursor_context: Optional[str] = None) -> bool:
    """Fügt Text direkt per Accessibility-Value ein, ohne Clipboard."""
    if not text:
        return False
    try:
        import AppKit  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXUIElementSetAttributeValue,
            AXValueCreate,
            AXValueGetValue,
            kAXFocusedUIElementAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return False

        app_el = AXUIElementCreateApplication(frontmost.processIdentifier())
        err, focused = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedUIElementAttribute, None
        )
        if err != 0 or focused is None:
            return False

        err, value = AXUIElementCopyAttributeValue(focused, kAXValueAttribute, None)
        if err != 0 or value is None:
            return False

        err_placeholder, placeholder = AXUIElementCopyAttributeValue(
            focused, "AXPlaceholderValue", None
        )
        placeholder_text = (
            str(placeholder) if err_placeholder == 0 and placeholder else None
        )

        err, range_value = AXUIElementCopyAttributeValue(
            focused, kAXSelectedTextRangeAttribute, None
        )
        if err != 0 or range_value is None:
            return False

        err_settable, range_settable = AXUIElementIsAttributeSettable(
            focused, kAXSelectedTextRangeAttribute, None
        )
        if err_settable != 0 or not range_settable:
            print(
                "[Inject] Direktes AX-Einfügen abgebrochen: Cursor-Range nicht setzbar"
            )
            return False

        ok, cf_range = AXValueGetValue(range_value, kAXValueTypeCFRange, None)
        if not ok or cf_range is None:
            return False

        try:
            start = int(cf_range.location)
            length = int(cf_range.length)
        except AttributeError:
            start = int(cf_range[0])
            length = int(cf_range[1])

        current = str(value)
        _startswith = cursor_context is None or current.startswith(cursor_context)
        print(
            f"[Inject] Direct-Insert: start={start} length={length}"
            f" cur_len={len(current)} ctx_len={len(cursor_context) if cursor_context is not None else 0}"
            f" startswith={_startswith}"
            f" ctx_tail={(cursor_context[-60:] if cursor_context else None)!r}"
            f" cur_head={current[:60]!r}"
        )

        # Sicherheits-Abbruch: Wenn cursor_context vorhanden aber current nicht damit
        # beginnt, ist entweder das falsche AX-Element aktiv oder der Text hat sich
        # geändert. Direct-Insert kann keine sichere Position berechnen → TYPE-Fallback.
        if cursor_context is not None and len(cursor_context) > 10 and not _startswith:
            print(
                "[Inject] Direct-Insert abgebrochen: cursor_context/current Mismatch"
                " → TYPE-Fallback"
            )
            return False

        updated, new_cursor = _compose_direct_insert(
            current,
            text,
            start,
            length,
            placeholder_text=placeholder_text,
            cursor_context=cursor_context,
        )
        start = new_cursor - len(text)
        new_cursor = start + len(text)

        if AXUIElementSetAttributeValue(focused, kAXValueAttribute, updated) != 0:
            return False

        if not _set_ax_cursor_range(
            focused,
            new_cursor,
            AXUIElementCopyAttributeValue,
            AXUIElementSetAttributeValue,
            AXValueCreate,
            AXValueGetValue,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        ):
            print("[Inject] Direktes AX-Einfügen: Cursor konnte nicht gesetzt werden")
            print(
                "[Inject] Direktes AX-Einfügen beibehalten; "
                "kein TYPE-Fallback nach erfolgreichem AXValue-Set"
            )
            return True

        print("[Inject] Direktes AX-Einfügen abgeschlossen")
        return True
    except Exception as exc:
        print(f"[Inject] Direktes AX-Einfügen Fehler: {exc}")
        return False


def set_cursor_position_from_context(cursor_context: Optional[str]) -> bool:
    """Setzt nur die AX-Cursor-Range auf das Ende des bekannten Kontexts."""
    if cursor_context is None:
        return False
    try:
        import AppKit  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            AXUIElementIsAttributeSettable,
            AXUIElementSetAttributeValue,
            AXValueCreate,
            AXValueGetValue,
            kAXFocusedUIElementAttribute,
            kAXValueAttribute,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        )

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return False

        app_el = AXUIElementCreateApplication(frontmost.processIdentifier())
        err, focused = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedUIElementAttribute, None
        )
        if err != 0 or focused is None:
            return False

        err, value = AXUIElementCopyAttributeValue(focused, kAXValueAttribute, None)
        if err != 0 or value is None:
            return False
        current = str(value)
        cursor = _cursor_index_from_context(current, cursor_context)
        if cursor is None:
            print(
                "[Inject] Cursor-Restore abgebrochen: "
                f"ctx_len={len(cursor_context)} cur_len={len(current)} "
                f"ctx_tail={cursor_context[-60:]!r} cur_head={current[:60]!r}"
            )
            return False

        err_settable, range_settable = AXUIElementIsAttributeSettable(
            focused, kAXSelectedTextRangeAttribute, None
        )
        if err_settable != 0 or not range_settable:
            print("[Inject] Cursor-Restore abgebrochen: Cursor-Range nicht setzbar")
            return False

        if _set_ax_cursor_range(
            focused,
            cursor,
            AXUIElementCopyAttributeValue,
            AXUIElementSetAttributeValue,
            AXValueCreate,
            AXValueGetValue,
            kAXSelectedTextRangeAttribute,
            kAXValueTypeCFRange,
        ):
            print(f"[Inject] Cursor-Restore abgeschlossen: cursor={cursor}")
            return True
        print(f"[Inject] Cursor-Restore fehlgeschlagen: cursor={cursor}")
        return False
    except Exception as exc:
        print(f"[Inject] Cursor-Restore Fehler: {exc}")
        return False


def has_text_after_cursor_context(cursor_context: Optional[str]) -> bool:
    """True wenn im fokussierten AXValue hinter dem bekannten Kontext Text steht."""
    if cursor_context is None:
        return False
    try:
        import AppKit  # type: ignore
        from ApplicationServices import (  # type: ignore
            AXUIElementCreateApplication,
            AXUIElementCopyAttributeValue,
            kAXFocusedUIElementAttribute,
            kAXValueAttribute,
        )

        frontmost = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if frontmost is None:
            return False

        app_el = AXUIElementCreateApplication(frontmost.processIdentifier())
        err, focused = AXUIElementCopyAttributeValue(
            app_el, kAXFocusedUIElementAttribute, None
        )
        if err != 0 or focused is None:
            return False

        err, value = AXUIElementCopyAttributeValue(focused, kAXValueAttribute, None)
        if err != 0 or value is None:
            return False

        current = str(value)
        return current.startswith(cursor_context) and len(current) > len(cursor_context)
    except Exception as exc:
        print(f"[Inject] Text-nach-Cursor-Prüfung Fehler: {exc}")
        return False


def _cursor_index_from_context(current: str, cursor_context: str) -> Optional[int]:
    if not current.startswith(cursor_context):
        return None
    return len(cursor_context)


def _compose_direct_insert(
    current: str,
    inserted: str,
    start: int,
    length: int,
    *,
    placeholder_text: Optional[str] = None,
    cursor_context: Optional[str] = None,
) -> tuple[str, int]:
    """Baut den neuen AXValue-Text, ohne Placeholder als Inhalt zu übernehmen."""
    looks_like_placeholder = (
        placeholder_text is not None and current == placeholder_text
    )
    if (
        not looks_like_placeholder
        and cursor_context is not None
        and not cursor_context.strip()
        and current.strip()
        and current != cursor_context
        and start == 0
        and length == 0
    ):
        looks_like_placeholder = True
    if (
        not looks_like_placeholder
        and cursor_context is not None
        and current == cursor_context
        and current.strip()
        and start == 0
        and length == 0
    ):
        # AX meldet start=0, obwohl der Cursor am Textende steht (Electron-Bug).
        # Nicht den gesamten Inhalt löschen — stattdessen Cursor ans Ende setzen.
        start = len(current)
        length = 0

    if looks_like_placeholder:
        current = ""
        start = 0
        length = 0

    start = max(0, min(start, len(current)))
    end = max(start, min(start + length, len(current)))
    if (
        cursor_context is not None
        and length == 0
        and current.startswith(cursor_context)
        and start < len(cursor_context)
    ):
        start = len(cursor_context)
        end = start
    updated = current[:start] + inserted + current[end:]
    return updated, start + len(inserted)


def _set_ax_cursor_range(
    element,
    cursor: int,
    copy_attr,
    set_attr,
    value_create,
    value_get,
    ax_range,
    ax_value_type,
) -> bool:
    for delay in (0.0, 0.02, 0.06):
        if delay:
            time.sleep(delay)
        new_range = value_create(ax_value_type, (cursor, 0))
        if new_range is None:
            continue
        err = set_attr(element, ax_range, new_range)
        if err != 0:
            continue
        err_read, read_range = copy_attr(element, ax_range, None)
        if err_read != 0 or read_range is None:
            continue
        ok, cf_range = value_get(read_range, ax_value_type, None)
        if not ok or cf_range is None:
            continue
        try:
            location = int(cf_range.location)
            length = int(cf_range.length)
        except AttributeError:
            location = int(cf_range[0])
            length = int(cf_range[1])
        if location == cursor and length == 0:
            return True
    return False


def trigger_paste() -> bool:
    """Sendet Cmd+V an die aktive App (Clipboard muss bereits gesetzt sein).

    Zuverlässiger als Unicode-Keyboard-Events für Chrome-Web-Inputs, weil
    Cmd+V durch Chrome's nativen Paste-Handler läuft.
    """
    time.sleep(_BASE_FOCUS_DELAY_S)
    if _send_paste_via_launcher():
        return True
    return _paste_via_cgevent()


def _send_paste_via_launcher() -> bool:
    try:
        with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
            s.settimeout(_SOCKET_TIMEOUT_S)
            s.connect(SOCKET_PATH)
            s.sendall(b"PASTE")
            s.shutdown(_socket.SHUT_WR)
            response = s.recv(16)
        return response == b"ok"
    except FileNotFoundError:
        return False
    except Exception as exc:
        print(f"[Inject] PASTE Socket Fehler: {exc}")
        return False


def _paste_via_cgevent() -> bool:
    try:
        from Quartz import (  # type: ignore
            CGEventCreateKeyboardEvent,
            CGEventPost,
            CGEventSetFlags,
            kCGSessionEventTap,
            kCGEventFlagMaskCommand,
        )

        # kVK_ANSI_V = 9
        ev_down = CGEventCreateKeyboardEvent(None, 9, True)
        CGEventSetFlags(ev_down, kCGEventFlagMaskCommand)
        CGEventPost(kCGSessionEventTap, ev_down)
        ev_up = CGEventCreateKeyboardEvent(None, 9, False)
        CGEventSetFlags(ev_up, 0)
        CGEventPost(kCGSessionEventTap, ev_up)
        print("[Inject] Paste via CGEvent abgeschlossen")
        return True
    except Exception as exc:
        print(f"[Inject] Paste CGEvent Fehler: {exc}")
        return False


def _send_type_via_launcher(text: str) -> bool:
    """Sendet TYPE-Befehl an den C-Launcher: Unicode-Events ohne Clipboard."""
    try:
        with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
            s.settimeout(_SOCKET_TIMEOUT_S)
            s.connect(SOCKET_PATH)
            s.sendall(b"TYPE" + text.encode("utf-8"))
            s.shutdown(_socket.SHUT_WR)
            response = s.recv(16)
        return response == b"ok"
    except FileNotFoundError:
        return False
    except Exception as exc:
        print(f"[Inject] TYPE Socket Fehler: {exc}")
        return False


def inject_text(text: str) -> bool:
    """Versucht direkte Texteingabe ohne Clipboard-Zugriff."""
    if not text:
        return False

    # Kurze Pause damit das Ziel-App nach Loslassen der Hotkey-Tasten
    # wieder den Fokus auf das Textfeld gesetzt hat
    time.sleep(_initial_focus_delay(text))

    # Primär: Socket → C-Launcher → TYPE (Unicode-Keyboard-Events, kein Clipboard)
    if _via_launcher_socket(text):
        return True

    # Fallback: Keyboard-Typing direkt aus Python (kein Clipboard, für Terminal-Start)
    print("[Inject] Socket nicht verfügbar, versuche Keyboard-Typing …")
    if _via_keyboard_typing(text):
        return True

    print("[Inject] Direkte Injektion fehlgeschlagen; Clipboard bleibt unverändert")
    return False


def _via_keyboard_typing(text: str) -> bool:
    """
    Tippt Text zeichenweise via CGEvent Unicode-Keyboard-Events.
    Berührt die Zwischenablage nicht.
    """
    try:
        from Quartz import (  # type: ignore
            CGEventCreateKeyboardEvent,
            CGEventPost,
            CGEventKeyboardSetUnicodeString,
            kCGSessionEventTap,
        )

        for char in text:
            if char == "\n":
                # Return-Taste senden — Unicode \n wird von Electron/Notion ignoriert
                ev_down = CGEventCreateKeyboardEvent(None, 36, True)
                CGEventPost(kCGSessionEventTap, ev_down)
                ev_up = CGEventCreateKeyboardEvent(None, 36, False)
                CGEventPost(kCGSessionEventTap, ev_up)
            else:
                ev_down = CGEventCreateKeyboardEvent(None, 0, True)
                CGEventKeyboardSetUnicodeString(ev_down, 1, char)
                CGEventPost(kCGSessionEventTap, ev_down)

                ev_up = CGEventCreateKeyboardEvent(None, 0, False)
                CGEventKeyboardSetUnicodeString(ev_up, 1, char)
                CGEventPost(kCGSessionEventTap, ev_up)

        print("[Inject] Keyboard-Typing abgeschlossen")
        return True

    except Exception as exc:
        print(f"[Inject] Keyboard-Typing Fehler: {exc}")
        return False


def _via_launcher_socket(text: str) -> bool:
    """
    TYPE-Befehl an den C-Launcher.

    Kein PASTE-Fallback: Cursor-Injektion darf das Clipboard nicht verändern.
    """
    if _send_type_via_launcher(text):
        print("[Inject] Socket → Launcher: TYPE gesendet")
        return True
    return False
