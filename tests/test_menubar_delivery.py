import core.text_delivery as text_delivery


class FakeOverlay:
    def __init__(self):
        self.calls: list[str] = []

    def hide(self):
        self.calls.append("hide")

    def show_copied(self):
        self.calls.append("show_copied")

    def show_sent_with_clipboard_notice(self):
        self.calls.append("show_sent_with_clipboard_notice")

    def show_clipboard_flash(self):
        self.calls.append("show_clipboard_flash")


def test_deliver_text_uses_direct_insert_when_cursor_context_is_empty(monkeypatch):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )

    assert text_delivery.deliver_text("Hallo", "", overlay) is True

    assert calls == ["direct:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_typing_mode_fails_without_clipboard_when_injection_fails(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or False,
    )

    assert text_delivery.deliver_text("Hallo", "Kontext", overlay) is False

    assert calls == ["direct:Hallo", "inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_typing_mode_falls_back_to_inject_when_direct_insert_fails(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )

    assert text_delivery.deliver_text("Hallo", "Kontext", overlay) is True

    assert calls == ["direct:Hallo", "inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_line_boundary_uses_restored_typing_before_direct_insert(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert text_delivery.deliver_text("Hallo", "Kontext\n\n", overlay) is True

    assert calls == [
        "activate:None",
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "inject:Hallo",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_line_boundary_falls_back_to_direct_insert_when_typing_fails(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert text_delivery.deliver_text("Hallo", "Kontext\n\n", overlay) is True

    assert calls == [
        "activate:None",
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "inject:Hallo",
        "direct:Hallo",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_line_boundary_with_following_text_uses_ax_insert_not_return(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert text_delivery.deliver_text("Hallo", "Kontext\n\n", overlay) is True

    assert calls == [
        "activate:None",
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "direct:'Hallo\\n\\n'",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_newline_only_context_does_not_use_ax_middle_insert(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert text_delivery.deliver_text("Hallo", "\n", overlay) is True

    assert calls == [
        "activate:None",
        "restore:'\\n'",
        "inject:'Hallo'",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_codex_uses_restored_typing_instead_of_ax_value(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            "Kontext\n\n",
            overlay,
            frontmost_bundle="com.example.UnknownCodexBundle",
            frontmost_app_name="Codex",
        )
        is True
    )

    assert calls == [
        "activate:com.example.UnknownCodexBundle",
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "inject:Hallo",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_codex_typing_failure_falls_back_to_direct_without_clipboard(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            "Kontext\n\n",
            overlay,
            frontmost_bundle="com.openai.codex",
            frontmost_app_name="Codex",
        )
        is True
    )

    assert calls == [
        "activate:com.openai.codex",
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "inject:Hallo",
        "direct:Hallo",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_typing_mode_without_cursor_context_uses_inject(monkeypatch):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )

    assert text_delivery.deliver_text("Hallo", None, overlay) is True

    assert calls == ["inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_typing_mode_browser_without_cursor_uses_inject(monkeypatch):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            None,
            overlay,
            frontmost_bundle="com.google.Chrome",
            frontmost_app_name="Google Chrome",
        )
        is True
    )

    assert calls == ["inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_typing_mode_browser_without_cursor_fails_without_clipboard(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or False,
    )

    assert (
        text_delivery.deliver_text(
            "Hallo", None, overlay, frontmost_bundle="com.google.Chrome"
        )
        is False
    )

    assert calls == ["inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_safari_without_cursor_uses_inject(monkeypatch):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )

    assert (
        text_delivery.deliver_text(
            "Hallo", None, overlay, frontmost_bundle="com.apple.Safari"
        )
        is True
    )

    assert calls == ["inject:Hallo"]
    assert overlay.calls == ["hide"]


def test_deliver_text_paste_mode_uses_direct_insert_when_cursor_context_exists(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    assert (
        text_delivery.deliver_text(
            "Hallo", "Kontext", overlay, text_output_mode="paste"
        )
        is True
    )

    assert calls == ["restore:'Kontext'", "direct:Hallo"]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_paste_mode_never_uses_clipboard_when_cursor_context_exists(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    assert (
        text_delivery.deliver_text(
            "Hallo", "Kontext", overlay, text_output_mode="paste"
        )
        is True
    )

    assert calls == ["restore:'Kontext'", "direct:Hallo"]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_paste_mode_middle_paragraph_uses_ax_separator_no_clipboard(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "has_text_after_cursor_context",
        lambda ctx: calls.append(f"has_after:{ctx!r}") or True,
    )

    assert (
        text_delivery.deliver_text(
            "Hallo", "Kontext\n\n", overlay, text_output_mode="paste"
        )
        is True
    )

    assert calls == [
        "restore:'Kontext\\n\\n'",
        "has_after:'Kontext\\n\\n'",
        "direct:'Hallo\\n\\n'",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_paste_mode_falls_back_to_typing_after_direct_fail(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "insert_text_direct",
        lambda text, **_: calls.append(f"direct:{text}") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "inject_text",
        lambda text: calls.append(f"inject:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "set_cursor_position_from_context",
        lambda ctx: calls.append(f"restore:{ctx!r}") or True,
    )

    assert (
        text_delivery.deliver_text(
            "Hallo", "Kontext", overlay, text_output_mode="paste"
        )
        is True
    )

    assert calls == [
        "restore:'Kontext'",
        "direct:Hallo",
        "inject:Hallo",
    ]
    assert overlay.calls == ["hide", "hide"]


def test_deliver_text_paste_mode_uses_clipboard_paste_without_context(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            None,
            overlay,
            frontmost_bundle="com.google.Chrome",
            text_output_mode="paste",
        )
        is True
    )

    assert calls == ["copy:Hallo", "activate:com.google.Chrome", "paste"]
    assert overlay.calls == ["hide", "show_clipboard_flash"]


def test_deliver_text_paste_mode_without_context_keeps_clipboard_when_paste_fails(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "trigger_paste",
        lambda: calls.append("paste") or False,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            None,
            overlay,
            frontmost_bundle="com.google.Chrome",
            text_output_mode="paste",
        )
        is True
    )

    assert calls == ["copy:Hallo", "activate:com.google.Chrome", "paste"]
    assert overlay.calls == ["hide", "show_clipboard_flash"]


def test_deliver_text_paste_mode_teams_without_context_uses_clipboard_paste(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            None,
            overlay,
            frontmost_bundle="com.microsoft.teams2",
            text_output_mode="paste",
        )
        is True
    )

    assert calls == ["copy:Hallo", "activate:com.microsoft.teams2", "paste"]
    assert overlay.calls == ["hide", "show_clipboard_flash"]


def test_deliver_text_paste_mode_without_context_unknown_app_uses_clipboard_paste(
    monkeypatch,
):
    calls: list[str] = []
    overlay = FakeOverlay()
    monkeypatch.setattr(
        text_delivery,
        "copy_to_clipboard",
        lambda text: calls.append(f"copy:{text}") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "trigger_paste",
        lambda: calls.append("paste") or True,
    )
    monkeypatch.setattr(
        text_delivery,
        "_activate_bundle",
        lambda bundle, **_: calls.append(f"activate:{bundle}"),
    )

    assert (
        text_delivery.deliver_text(
            "Hallo",
            None,
            overlay,
            frontmost_bundle="com.example.NativeApp",
            text_output_mode="paste",
        )
        is True
    )

    assert calls == ["copy:Hallo", "activate:com.example.NativeApp", "paste"]
    assert overlay.calls == ["hide", "show_clipboard_flash"]
