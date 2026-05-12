import sys
import types

from core import text_injector


# ── _initial_focus_delay ───────────────────────────────────────────────────────


def test_initial_focus_delay_short_text():
    assert (
        text_injector._initial_focus_delay("Hallo.")
        == text_injector._BASE_FOCUS_DELAY_S
    )


def test_initial_focus_delay_long_text():
    text = "x" * 200
    assert (
        text_injector._initial_focus_delay(text)
        == text_injector._LONG_TEXT_FOCUS_DELAY_S
    )


# ── inject_text: direkte, clipboard-freie Fallback-Kette ───────────────────────


def test_inject_text_uses_primary_path_without_fallback(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_via_keyboard_typing",
        lambda text: calls.append("keyboard") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "_via_launcher_socket",
        lambda text: calls.append("socket") or True,
    )

    assert text_injector.inject_text("Hallo") is True
    assert calls == ["socket"]


def test_inject_text_uses_keyboard_typing_when_socket_fails(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_via_keyboard_typing",
        lambda text: calls.append("keyboard") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_via_launcher_socket",
        lambda text: calls.append("socket") or False,
    )

    assert text_injector.inject_text("Hallo") is True
    assert calls == ["socket", "keyboard"]


def test_inject_text_does_not_use_clipboard_paste_fallback(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_via_launcher_socket",
        lambda text: calls.append("socket") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "_via_keyboard_typing",
        lambda text: calls.append("keyboard") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append("set_clipboard") or True,
    )

    assert text_injector.inject_text("Hallo") is False
    assert calls == ["socket", "keyboard"]


# ── _via_launcher_socket: TYPE ohne Clipboard-Fallback ─────────────────────────


def _socket_test_setup(monkeypatch, *, type_ok: bool = False):
    """Hilfsroutine: patcht alle Abhängigkeiten für _via_launcher_socket-Tests.

    type_ok=False (Standard): TYPE schlägt fehl → False ohne Clipboard-Zugriff.
    type_ok=True: TYPE erfolgreich → Clipboard wird nie berührt.
    """
    set_calls: list[str] = []

    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda t: set_calls.append(t) or True,
    )
    monkeypatch.setattr(text_injector, "_send_type_via_launcher", lambda t: type_ok)
    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)

    return set_calls


def test_via_launcher_socket_type_succeeds_without_touching_clipboard(monkeypatch):
    """TYPE erfolgreich → Clipboard wird weder gelesen noch geschrieben."""
    set_calls = _socket_test_setup(monkeypatch, type_ok=True)

    result = text_injector._via_launcher_socket("neuer Text")

    assert result is True
    assert set_calls == [], "Clipboard darf beim TYPE-Pfad nicht gesetzt werden"


def test_via_launcher_socket_type_failure_does_not_fall_back_to_paste(monkeypatch):
    """TYPE fehlgeschlagen → kein PASTE-Fallback, kein Clipboard-Zugriff."""
    set_calls = _socket_test_setup(monkeypatch, type_ok=False)

    result = text_injector._via_launcher_socket("neuer Text")

    assert result is False
    assert set_calls == []


# ── Integrationstest: kein Clipboard-Zugriff im direkten Injektionspfad ────────


def test_inject_text_never_sets_clipboard_when_socket_fails(monkeypatch):
    """Socket-Fehler und Keyboard-Erfolg → Clipboard bleibt unberührt."""
    clipboard: dict[str, str] = {"value": "ursprünglicher Inhalt"}
    set_calls: list[str] = []

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda t: set_calls.append(t) or clipboard.update({"value": t}) or True,
    )
    monkeypatch.setattr(text_injector, "_via_keyboard_typing", lambda t: True)
    monkeypatch.setattr(text_injector, "_send_type_via_launcher", lambda t: False)

    result = text_injector.inject_text("injizierter Text")

    assert result is True
    assert clipboard["value"] == "ursprünglicher Inhalt"
    assert set_calls == []


# ── paste_text: temporäres Clipboard mit Restore ──────────────────────────────


def test_paste_text_restores_clipboard_after_success(monkeypatch):
    calls: list[str] = []
    snapshot = [[("public.utf8-plain-text", b"alter Inhalt")]]

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_snapshot",
        lambda: calls.append("snapshot") or (True, snapshot),
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_restore_clipboard_snapshot",
        lambda value: calls.append(f"restore:{value is snapshot}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_text",
        lambda: calls.append("read_text") or "alter Inhalt",
    )
    monkeypatch.setattr(
        text_injector,
        "_clear_clipboard",
        lambda: calls.append("clear") or True,
    )

    assert text_injector.paste_text("neuer Text") is True
    assert calls == [
        "snapshot",
        "read_text",
        "set:neuer Text",
        "paste",
        "restore:True",
        "read_text",
    ]


def test_paste_text_restores_clipboard_when_paste_fails(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_snapshot",
        lambda: calls.append("snapshot") or (True, []),
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "trigger_paste",
        lambda: calls.append("paste") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "_restore_clipboard_snapshot",
        lambda value: calls.append(f"restore:{value}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_text",
        lambda: calls.append("read_text") or None,
    )
    monkeypatch.setattr(
        text_injector,
        "_clear_clipboard",
        lambda: calls.append("clear") or True,
    )

    assert text_injector.paste_text("neuer Text") is False
    assert calls == [
        "snapshot",
        "read_text",
        "set:neuer Text",
        "paste",
        "restore:[]",
        "read_text",
    ]


def test_paste_text_does_not_paste_when_clipboard_set_fails(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_snapshot",
        lambda: calls.append("snapshot") or (True, []),
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_restore_clipboard_snapshot",
        lambda value: calls.append(f"restore:{value}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_text",
        lambda: calls.append("read_text") or None,
    )

    assert text_injector.paste_text("neuer Text") is False
    assert calls == [
        "snapshot",
        "read_text",
        "set:neuer Text",
        "restore:[]",
        "read_text",
    ]


def test_paste_text_clears_generated_text_when_restore_does_not_replace_it_and_no_previous_text(
    monkeypatch,
):
    calls: list[str] = []
    reads = iter([None, "neuer Text"])

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_snapshot",
        lambda: calls.append("snapshot") or (True, []),
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_restore_clipboard_snapshot",
        lambda value: calls.append(f"restore:{value}") or False,
    )
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_text",
        lambda: calls.append("read_text") or next(reads),
    )
    monkeypatch.setattr(
        text_injector,
        "_clear_clipboard",
        lambda: calls.append("clear") or True,
    )

    assert text_injector.paste_text("neuer Text") is True
    assert calls == [
        "snapshot",
        "read_text",
        "set:neuer Text",
        "paste",
        "restore:[]",
        "read_text",
        "clear",
    ]


def test_paste_text_rewrites_previous_text_when_generated_text_is_still_current(
    monkeypatch,
):
    calls: list[str] = []
    reads = iter(["alter Inhalt", "neuer Text"])

    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_snapshot",
        lambda: calls.append("snapshot") or (True, []),
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_restore_clipboard_snapshot",
        lambda value: calls.append(f"restore:{value}") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_get_clipboard_text",
        lambda: calls.append("read_text") or next(reads),
    )
    monkeypatch.setattr(
        text_injector,
        "_clear_clipboard",
        lambda: calls.append("clear") or True,
    )

    assert text_injector.paste_text("neuer Text") is True
    assert calls == [
        "snapshot",
        "read_text",
        "set:neuer Text",
        "paste",
        "restore:[]",
        "read_text",
        "set:alter Inhalt",
    ]


def test_compose_direct_insert_drops_placeholder_value():
    updated, cursor = text_injector._compose_direct_insert(
        "Nach Folgeänderungen fragen",
        "Das ist noch ein Twist. ",
        0,
        0,
        placeholder_text="Nach Folgeänderungen fragen",
    )

    assert updated == "Das ist noch ein Twist. "
    assert cursor == len("Das ist noch ein Twist. ")


def test_compose_direct_insert_drops_placeholder_when_context_is_emptyish():
    updated, cursor = text_injector._compose_direct_insert(
        "Nach Folgeänderungen fragen",
        "Ich wurde genug getötet. ",
        0,
        0,
        cursor_context="\n",
    )

    assert updated == "Ich wurde genug getötet. "
    assert cursor == len("Ich wurde genug getötet. ")


def test_compose_direct_insert_appends_at_end_when_ax_cursor_zero_and_context_matches():
    # AX meldet start=0, obwohl Cursor am Textende steht.
    # Inhalt darf NICHT gelöscht werden — Text wird am Ende angehängt.
    current = "Nach Folgeänderungen fragen"
    inserted = "Das ist ein Test. "
    updated, cursor = text_injector._compose_direct_insert(
        current,
        inserted,
        0,
        0,
        cursor_context="Nach Folgeänderungen fragen",
    )

    assert updated == current + inserted
    assert cursor == len(current) + len(inserted)


def test_compose_direct_insert_preserves_real_existing_value():
    updated, cursor = text_injector._compose_direct_insert(
        "Hallo Welt",
        "neue ",
        6,
        0,
        placeholder_text="Nach Folgeänderungen fragen",
    )

    assert updated == "Hallo neue Welt"
    assert cursor == len("Hallo neue ")


def test_compose_direct_insert_uses_context_when_ax_cursor_is_before_newline():
    updated, cursor = text_injector._compose_direct_insert(
        "Erster Satz.\n\nZweiter Satz.",
        "Neuer Absatz. ",
        len("Erster Satz."),
        0,
        cursor_context="Erster Satz.\n\n",
    )

    assert updated == "Erster Satz.\n\nNeuer Absatz. Zweiter Satz."
    assert cursor == len("Erster Satz.\n\nNeuer Absatz. ")


def test_compose_direct_insert_keeps_paragraph_break_when_ax_cursor_is_before_newlines():
    updated, cursor = text_injector._compose_direct_insert(
        "Erster Satz.\n\n",
        "Neuer Absatz. ",
        len("Erster Satz."),
        0,
        cursor_context="Erster Satz.\n\n",
    )

    assert updated == "Erster Satz.\n\nNeuer Absatz. "
    assert cursor == len("Erster Satz.\n\nNeuer Absatz. ")


def test_restore_clipboard_text_clears_when_previous_text_was_empty(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(
        text_injector,
        "_clear_clipboard",
        lambda: calls.append("clear") or True,
    )
    monkeypatch.setattr(
        text_injector,
        "_set_clipboard_text",
        lambda text: calls.append(f"set:{text}") or True,
    )

    assert text_injector._restore_clipboard_text(None) is True
    assert calls == ["clear"]


# ── Link-Cursor Bug: Text vor dem Link eingefügt ──────────────────────────────


def test_compose_direct_insert_link_cursor_ax_zero_with_text_after():
    # Szenario: "[link](url)\n\nparagraph\n\nsome text", Cursor nach den Newlines.
    # AX meldet start=0. Safety-Check muss greifen und start auf len(ctx) setzen.
    current = "[link](url)\n\nparagraph\n\nsome text"
    ctx = "[link](url)\n\n"
    inserted = "neuer Text "
    updated, cursor = text_injector._compose_direct_insert(
        current, inserted, 0, 0, cursor_context=ctx
    )

    assert updated == "[link](url)\n\n" + inserted + "paragraph\n\nsome text"
    assert cursor == len(ctx) + len(inserted)


def test_compose_direct_insert_link_cursor_ax_zero_cursor_at_end():
    # Szenario: Cursor AM ENDE des Texts (cursor_context == current).
    # AX meldet start=0. Text wird hinten angehängt, Inhalt NICHT gelöscht.
    current = "[Claude](https://claude.ai)\n\nzwei Absätze darunter"
    inserted = "gesprochener Text "
    updated, cursor = text_injector._compose_direct_insert(
        current, inserted, 0, 0, cursor_context=current
    )

    assert updated == current + inserted
    assert cursor == len(current) + len(inserted)


def test_compose_direct_insert_link_cursor_correct_ax_position():
    # Cursor korrekt nach dem Link, AX-Position stimmt. Kein Fehler erwartet.
    current = "[link](url)\n\nsome text"
    ctx = "[link](url)\n\n"
    inserted = "diktierter Text "
    updated, cursor = text_injector._compose_direct_insert(
        current, inserted, len(ctx), 0, cursor_context=ctx
    )

    assert updated == "[link](url)\n\n" + inserted + "some text"
    assert cursor == len(ctx) + len(inserted)


def test_cursor_index_from_context_uses_prefix_length():
    current = "Erster Absatz.\n\nZweiter Absatz.\n\nEnde"
    ctx = "Erster Absatz.\n\n"

    assert text_injector._cursor_index_from_context(current, ctx) == len(ctx)


def test_cursor_index_from_context_rejects_mismatch():
    current = "Erster Absatz.\n\nZweiter Absatz."
    ctx = "Anderer Absatz.\n\n"

    assert text_injector._cursor_index_from_context(current, ctx) is None


def test_insert_text_direct_keeps_successful_value_when_cursor_set_fails(
    monkeypatch,
):
    calls: list[tuple[str, object]] = []
    focused = object()
    app_element = object()
    current = "Vistas here\n\n"
    inserted = "This is here."

    class FakeFrontmost:
        def processIdentifier(self):
            return 123

    class FakeWorkspace:
        def frontmostApplication(self):
            return FakeFrontmost()

    appkit = types.ModuleType("AppKit")
    appkit.NSWorkspace = types.SimpleNamespace(
        sharedWorkspace=lambda: FakeWorkspace()
    )

    services = types.ModuleType("ApplicationServices")
    services.kAXFocusedUIElementAttribute = "focused"
    services.kAXValueAttribute = "value"
    services.kAXSelectedTextRangeAttribute = "range"
    services.kAXValueTypeCFRange = "cf_range"
    services.AXUIElementCreateApplication = lambda _pid: app_element

    def copy_attr(element, attr, _unused):
        if element is app_element and attr == "focused":
            return 0, focused
        if element is focused and attr == "value":
            return 0, current
        if element is focused and attr == "AXPlaceholderValue":
            return 1, None
        if element is focused and attr == "range":
            return 0, types.SimpleNamespace(location=len(current) - 1, length=0)
        return 1, None

    def is_settable(_element, attr, _unused):
        return (0, attr == "range")

    def value_get(range_value, _range_type, _unused):
        return True, range_value

    def value_create(_range_type, value):
        return types.SimpleNamespace(location=value[0], length=value[1])

    def set_attr(_element, attr, value):
        calls.append((attr, value))
        if attr == "range":
            return 1
        return 0

    services.AXUIElementCopyAttributeValue = copy_attr
    services.AXUIElementIsAttributeSettable = is_settable
    services.AXValueGetValue = value_get
    services.AXValueCreate = value_create
    services.AXUIElementSetAttributeValue = set_attr

    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    monkeypatch.setattr(text_injector.time, "sleep", lambda _: None)

    assert (
        text_injector.insert_text_direct(inserted, cursor_context=current)
        is True
    )
    value_sets = [value for attr, value in calls if attr == "value"]
    assert value_sets == [current + inserted]
