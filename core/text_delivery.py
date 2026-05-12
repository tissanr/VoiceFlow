"""Zentrale Best-Effort-Pipeline fuer Textausgabe."""

import time
from typing import Optional

from core.text_injector import (
    copy_to_clipboard,
    has_text_after_cursor_context,
    inject_text,
    insert_text_direct,
    set_cursor_position_from_context,
    trigger_paste,
)

_PASTE_ACTIVATION_DELAY_S = 0.12
_RICH_TEXT_RESTORED_TYPE_BUNDLES: frozenset[str] = frozenset(
    {
        "com.openai.codex",
    }
)
_RICH_TEXT_RESTORED_TYPE_APP_NAMES: tuple[str, ...] = ("codex",)

TERMINAL_BUNDLES: frozenset[str] = frozenset(
    {
        "com.apple.Terminal",
        "com.googlecode.iterm2",
        "com.github.wez.wezterm",
        "net.kovidgoyal.kitty",
        "co.zeit.hyper",
        "io.alacritty",
    }
)

BROWSER_ELECTRON_BUNDLES: frozenset[str] = frozenset(
    {
        "com.google.Chrome",
        "com.google.Chrome.canary",
        "org.chromium.Chromium",
        "com.microsoft.edgemac",
        "com.microsoft.teams",
        "com.microsoft.teams2",
        "com.brave.Browser",
        "company.thebrowser.Browser",
        "com.apple.Safari",
        "com.apple.SafariTechnologyPreview",
        "org.mozilla.firefox",
        "com.anthropic.claude",
        "com.microsoft.VSCode",
        "md.obsidian",
        "com.notion.id",
        "com.tinyspeck.slackmacosapp",
        "com.hnc.Discord",
        "com.figma.Desktop",
        "com.linear.linear",
        "ru.keepcoder.Telegram",
        "net.whatsapp.WhatsApp",
    }
)


def deliver_text(
    text: str,
    cursor_context: Optional[str],
    overlay,
    frontmost_bundle: Optional[str] = None,
    frontmost_app_name: Optional[str] = None,
    text_output_mode: str = "typing",
) -> bool:
    """
    Liefert finalen Text aus.

    - paste + cursor_context bekannt: Cursor restaurieren, dann AX/TYPE ohne Clipboard
    - typing + Codex/Rich-Text: AX-Cursor restaurieren, dann TYPE ohne Clipboard
    - typing + cursor_context bekannt: direktes AX-Einfuegen, dann TYPE-Fallback
    - typing ohne Kontext: TYPE-Best-Effort ohne Clipboard
    - paste ohne Kontext: Clipboard setzen + Cmd+V; Text bleibt absichtlich dort
    """
    use_paste_mode = text_output_mode == "paste"
    if use_paste_mode:
        return _deliver_via_paste_mode(
            text,
            cursor_context,
            overlay,
            frontmost_bundle,
            frontmost_app_name,
        )

    if _requires_restored_typing(frontmost_bundle, frontmost_app_name):
        app_label = f" ({frontmost_app_name})" if frontmost_app_name else ""
        print(f"[Delivery] Rich-Text-App{app_label} -> Cursor-Restore + TYPE")
        if _try_restored_typing(text, overlay, frontmost_bundle, cursor_context):
            return True
        print("[Delivery] Cursor-Restore + TYPE fehlgeschlagen -> direct insert")
        if cursor_context is not None and _try_direct_insert(text, cursor_context):
            overlay.hide()
            return True
        overlay.hide()
        return False

    if cursor_context is not None:
        if _context_ends_at_line_boundary(cursor_context):
            print("[Delivery] Kontext endet an Zeilenumbruch -> Cursor-Restore + TYPE")
            if _try_restored_typing(text, overlay, frontmost_bundle, cursor_context):
                return True
            print("[Delivery] Cursor-Restore + TYPE fehlgeschlagen -> direct insert")

        print("[Delivery] cursor_context vorhanden -> direct insert")
        if _try_direct_insert(text, cursor_context):
            overlay.hide()
            return True
        print("[Delivery] direct insert failed -> typing fallback")
        if _try_inject(text):
            print("[Inject] Injektion abgeschlossen")
            overlay.hide()
            return True
        print("[Delivery] injection failed -> kein Clipboard im Tipp-Modus")
        overlay.hide()
        return False

    if frontmost_bundle in TERMINAL_BUNDLES:
        app_label = f" ({frontmost_app_name})" if frontmost_app_name else ""
        safe_text = _strip_trailing_newlines(text)
        print(f"[Delivery] Terminal{app_label} -> TYPE (trailing newlines entfernt)")
        overlay.hide()
        if _try_inject(safe_text):
            print("[Inject] Terminal-TYPE abgeschlossen")
            return True
        print("[Delivery] Terminal-TYPE fehlgeschlagen")
        return False

    if frontmost_bundle in BROWSER_ELECTRON_BUNDLES:
        app_label = f" ({frontmost_app_name})" if frontmost_app_name else ""
        print(
            f"[Delivery] Browser/Electron ohne AX-Cursor{app_label}"
            " -> TYPE ohne Clipboard (Best Effort)"
        )
        overlay.hide()
        if _try_inject(text):
            print("[Inject] Browser/Electron-TYPE abgeschlossen")
            return True
        print("[Delivery] Browser/Electron-TYPE fehlgeschlagen")
        return False

    print("[Delivery] kein Cursor-Kontext -> TYPE ohne Clipboard (Best Effort)")
    overlay.hide()
    if _try_inject(text):
        print("[Inject] Injektion ohne Cursor-Kontext abgeschlossen")
        return True
    print("[Delivery] Injektion ohne Cursor-Kontext fehlgeschlagen")
    return False


def _deliver_via_paste_mode(
    text: str,
    cursor_context: Optional[str],
    overlay,
    frontmost_bundle: Optional[str],
    frontmost_app_name: Optional[str],
) -> bool:
    app_label = f" ({frontmost_app_name})" if frontmost_app_name else ""
    if cursor_context is not None:
        print(
            "[Delivery] Einfuege-Modus mit Cursor-Kontext"
            f"{app_label} -> Cursor-Restore + AX/TYPE ohne Clipboard"
        )
        overlay.hide()
        _activate_bundle(frontmost_bundle, delay_s=_PASTE_ACTIVATION_DELAY_S)
        _try_restore_cursor(cursor_context)
        direct_text = _direct_middle_insert_text(text, cursor_context) or text
        if _try_direct_insert(direct_text, cursor_context):
            overlay.hide()
            return True
        print("[Delivery] direct insert failed -> typing fallback ohne Clipboard")
        if _try_inject(text):
            overlay.hide()
            return True
        overlay.hide()
        return False

    print(
        "[Delivery] Einfuege-Modus ohne AX-Cursor"
        f"{app_label} -> Clipboard + Cmd+V; Text bleibt in Zwischenablage"
    )
    if not copy_to_clipboard(text):
        print("[Delivery] Clipboard-Fehler; kein Paste möglich")
        overlay.hide()
        return False
    overlay.hide()
    _activate_bundle(frontmost_bundle, delay_s=_PASTE_ACTIVATION_DELAY_S)
    if trigger_paste():
        print("[Inject] Paste abgeschlossen; Text bleibt in Zwischenablage")
    else:
        print("[Inject] Paste fehlgeschlagen; Text bleibt in Zwischenablage")
    _show_sent_overlay(overlay)
    return True


def _try_inject(text: str) -> bool:
    try:
        return inject_text(text)
    except Exception as exc:
        print(f"[Delivery] inject_text Fehler: {exc}")
        return False


def _try_restored_typing(
    text: str,
    overlay,
    bundle_id: Optional[str],
    cursor_context: Optional[str],
) -> bool:
    overlay.hide()
    _activate_bundle(bundle_id, delay_s=_PASTE_ACTIVATION_DELAY_S)
    _try_restore_cursor(cursor_context)
    direct_text = _direct_middle_insert_text(text, cursor_context)
    if direct_text is not None:
        print("[Delivery] Folgetext erkannt -> AX-Insert mit Trenner ohne Return")
        if _try_direct_insert(direct_text, cursor_context):
            overlay.hide()
            return True
    if _try_inject(text):
        overlay.hide()
        return True
    return False


def _try_direct_insert(text: str, cursor_context: Optional[str] = None) -> bool:
    try:
        return insert_text_direct(text, cursor_context=cursor_context)
    except Exception as exc:
        print(f"[Delivery] insert_text_direct Fehler: {exc}")
        return False


def _try_restore_cursor(cursor_context: Optional[str]) -> bool:
    try:
        return set_cursor_position_from_context(cursor_context)
    except Exception as exc:
        print(f"[Delivery] Cursor-Restore Fehler: {exc}")
        return False


def _requires_restored_typing(
    bundle_id: Optional[str],
    app_name: Optional[str],
) -> bool:
    if bundle_id in _RICH_TEXT_RESTORED_TYPE_BUNDLES:
        return True
    normalized_name = (app_name or "").casefold()
    return any(token in normalized_name for token in _RICH_TEXT_RESTORED_TYPE_APP_NAMES)


def _context_ends_at_line_boundary(cursor_context: str) -> bool:
    return cursor_context.endswith("\n")


def _direct_middle_insert_text(
    text: str,
    cursor_context: Optional[str],
) -> Optional[str]:
    if not text or cursor_context is None:
        return None
    if not cursor_context.strip():
        return None
    newline_run = _trailing_newline_run(cursor_context)
    if not newline_run or text.endswith("\n"):
        return None
    if not _has_text_after_cursor(cursor_context):
        return None
    return text + newline_run


def _strip_trailing_newlines(text: str) -> str:
    return text.rstrip("\n")


def _trailing_newline_run(text: str) -> str:
    idx = len(text)
    while idx > 0 and text[idx - 1] == "\n":
        idx -= 1
    return text[idx:]


def _has_text_after_cursor(cursor_context: str) -> bool:
    try:
        return has_text_after_cursor_context(cursor_context)
    except Exception as exc:
        print(f"[Delivery] Text-nach-Cursor-Pruefung Fehler: {exc}")
        return False


def _activate_bundle(
    bundle_id: Optional[str],
    *,
    delay_s: float = 0.06,
) -> None:
    if not bundle_id:
        return
    try:
        import AppKit  # type: ignore

        apps = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(
            bundle_id
        )
        if not apps:
            return
        options = AppKit.NSApplicationActivateIgnoringOtherApps
        if apps[0].activateWithOptions_(options):
            time.sleep(delay_s)
    except Exception as exc:
        print(f"[Delivery] App-Aktivierung vor Paste fehlgeschlagen: {exc}")


def _show_sent_overlay(overlay) -> None:
    if hasattr(overlay, "show_clipboard_flash"):
        overlay.show_clipboard_flash()
    else:
        overlay.hide()
