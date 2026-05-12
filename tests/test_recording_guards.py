import threading
import types

import numpy as np
import pytest

from core.audio_recorder import AudioRecorder


def test_trigger_stop_is_idempotent(monkeypatch):
    try:
        from ui.menubar_app import VoiceFlowApp
    except ImportError as exc:
        pytest.skip(f"menubar app import unavailable: {exc}")

    starts = []

    class FakeThread:
        def __init__(self, target=None, daemon=None):
            self.target = target
            self.daemon = daemon

        def start(self):
            starts.append(self.target)

    app = types.SimpleNamespace(
        _lock=threading.Lock(),
        _state="recording",
        _stop_and_transcribe=lambda: None,
    )
    monkeypatch.setattr("ui.menubar_app.threading.Thread", FakeThread)

    VoiceFlowApp._trigger_stop(app)
    VoiceFlowApp._trigger_stop(app)

    assert app._state == "stopping"
    assert len(starts) == 1


def test_begin_recording_starts_audio_before_context_and_sound(monkeypatch):
    try:
        from ui.menubar_app import VoiceFlowApp
    except ImportError as exc:
        pytest.skip(f"menubar app import unavailable: {exc}")

    order = []

    class FakeRecorder:
        backend = "test"
        last_error = None

        def start(self):
            order.append("recorder.start")
            return True

        def get_rms(self):
            return 0.0

    class FakeOverlay:
        def hide(self):
            order.append("overlay.hide")

        def show_recording(self, get_rms=None):
            order.append("overlay.show_recording")

    monkeypatch.setattr(
        "ui.menubar_app.get_frontmost_bundle_id",
        lambda: order.append("bundle") or "com.example.App",
    )
    monkeypatch.setattr(
        "ui.menubar_app.get_frontmost_app_name",
        lambda: order.append("app_name") or "Example",
    )
    monkeypatch.setattr(
        "ui.menubar_app.get_context_before_cursor",
        lambda: order.append("cursor_context") or "hello",
    )

    app = types.SimpleNamespace(
        _lock=threading.Lock(),
        _state="idle",
        recorder=FakeRecorder(),
        overlay=FakeOverlay(),
        _frontmost_bundle=None,
        _frontmost_app_name=None,
        _cursor_context=None,
        _rec_start_time=None,
        _sound=lambda name: order.append(f"sound:{name}"),
    )

    VoiceFlowApp._begin_recording(app)

    assert app._state == "recording"
    assert order == [
        "recorder.start",
        "bundle",
        "app_name",
        "cursor_context",
        "sound:Bottle",
        "overlay.show_recording",
    ]


def test_audio_recorder_falls_back_to_sounddevice_when_socket_is_unavailable(
    monkeypatch,
):
    class FakeInputStream:
        def __init__(self, **kwargs):
            self.callback = kwargs["callback"]
            self.started = False

        def start(self):
            self.started = True
            self.callback(
                np.array([[0.25], [-0.25]], dtype=np.float32),
                2,
                None,
                None,
            )

        def stop(self):
            pass

        def close(self):
            pass

    fake_sd = types.SimpleNamespace(InputStream=FakeInputStream)
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", fake_sd)
    monkeypatch.setattr("core.audio_recorder._SOCKET_PATH", "/tmp/voiceflow-missing.sock")

    recorder = AudioRecorder()

    assert recorder.start() is True
    assert recorder.backend == "sounddevice"
    assert "socket_unavailable" in (recorder.last_error or "")
    assert recorder.stop().tolist() == [0.25, -0.25]


def test_audio_recorder_sends_selected_device_to_socket(monkeypatch):
    sent = []

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def settimeout(self, timeout):
            pass

        def connect(self, path):
            pass

        def sendall(self, data):
            sent.append(data)

        def shutdown(self, mode):
            pass

        def recv(self, size):
            return b"ok"

    import socket as socket_module

    monkeypatch.setattr(socket_module, "socket", lambda *args, **kwargs: FakeSocket())
    monkeypatch.setattr("core.audio_recorder.find_device_index", lambda name: 42)
    monkeypatch.setattr(AudioRecorder, "_start_rms_polling", lambda self: None)

    recorder = AudioRecorder()
    recorder.set_device("MacBook Pro-Mikrofon")

    assert recorder.start() is True
    assert recorder.backend == "socket"
    assert sent == [b"START_RECORDING:MacBook Pro-Mikrofon"]


def test_hotkey_ignores_fn_loss_while_shift_is_held(monkeypatch):
    try:
        from core.hotkey_manager import HotkeyManager
    except Exception as exc:
        pytest.skip(f"hotkey manager import unavailable: {exc}")

    started = []
    stopped = []
    manager = HotkeyManager(
        on_start=lambda: started.append(True),
        on_stop=lambda: stopped.append(True),
    )
    monkeypatch.setattr(
        "core.hotkey_manager.threading.Thread",
        lambda target=None, daemon=None: types.SimpleNamespace(start=target),
    )

    manager._fn_down = True
    manager._shift_down = True
    manager._update_combo(source="flags")
    manager._fn_down = False
    manager._shift_down = True
    manager._update_combo(source="flags")

    assert started == [True]
    assert stopped == []
    assert manager._active is True


def test_hotkey_stops_on_shift_release(monkeypatch):
    try:
        from core.hotkey_manager import HotkeyManager
    except Exception as exc:
        pytest.skip(f"hotkey manager import unavailable: {exc}")

    stopped = []
    manager = HotkeyManager(on_start=lambda: None, on_stop=lambda: stopped.append(True))
    monkeypatch.setattr(
        "core.hotkey_manager.threading.Thread",
        lambda target=None, daemon=None: types.SimpleNamespace(start=target),
    )
    manager._active = True
    manager._fn_down = True
    manager._shift_down = False

    manager._update_combo(source="shift_key")

    assert stopped == [True]
    assert manager._active is False


def test_hotkey_stops_when_shift_flag_disappears(monkeypatch):
    try:
        from core.hotkey_manager import HotkeyManager
    except Exception as exc:
        pytest.skip(f"hotkey manager import unavailable: {exc}")

    stopped = []
    manager = HotkeyManager(on_start=lambda: None, on_stop=lambda: stopped.append(True))
    monkeypatch.setattr(
        "core.hotkey_manager.threading.Thread",
        lambda target=None, daemon=None: types.SimpleNamespace(start=target),
    )
    manager._active = True
    manager._fn_down = False
    manager._shift_down = False

    manager._update_combo(source="flags")

    assert stopped == [True]
    assert manager._active is False
