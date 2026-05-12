"""
Push-to-Talk Hotkey via CGEventTap (Quartz).

Verwendet CGEventTap statt CGEventSourceKeyState — löst macOS Input Monitoring
Permission-Dialog aus und funktioniert korrekt in .app-Bundle-Kontext.

Verhalten:
  Fn + Shift halten  →  on_start()
  Shift loslassen    →  on_stop()
"""

import threading
import time
from typing import Callable, Optional

from Quartz import (  # type: ignore
    CGEventTapCreate,
    CGEventTapEnable,
    CGEventGetIntegerValueField,
    CFMachPortCreateRunLoopSource,
    CFRunLoopAddSource,
    CFRunLoopGetCurrent,
    CFRunLoopRun,
    CFRunLoopStop,
    kCGEventKeyDown,
    kCGEventKeyUp,
    kCGEventFlagsChanged,
    kCGHIDEventTap,
    kCGHeadInsertEventTap,
    kCGEventTapOptionListenOnly,
    kCGKeyboardEventKeycode,
    kCFRunLoopCommonModes,
    NSEvent,
)

# macOS Virtual Key Codes
_SHIFT_KEYCODE = {56, 60}  # Left Shift, Right Shift
_FN_KEYCODE = 63

# NSEvent modifier flags
_NSShiftKeyMask = 1 << 17
_NSFnKeyMask = 1 << 23

POLL_INTERVAL = 0.04  # 40ms (für Fallback-Polling)


def _check_input_monitoring() -> bool:
    """Prüft ob Input Monitoring Berechtigung vorhanden ist."""
    try:
        tap = CGEventTapCreate(
            kCGHIDEventTap,
            kCGHeadInsertEventTap,
            kCGEventTapOptionListenOnly,
            (1 << kCGEventFlagsChanged),
            lambda *_: None,
            None,
        )
        if tap is None:
            return False
        CGEventTapEnable(tap, False)
        return True
    except Exception:
        return False


class HotkeyManager:
    def __init__(
        self,
        on_start: Callable[[], None],
        on_stop: Callable[[], None],
    ) -> None:
        self._on_start = on_start
        self._on_stop = on_stop
        self._active = False
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._run_loop = None

        # Tastenzustand
        self._fn_down = False
        self._shift_down = False
        self._shift_keys_down: set[int] = set()

    # ---------------------------------------------------------------- public
    def start(self) -> None:
        self._running = True
        if _check_input_monitoring():
            self._thread = threading.Thread(target=self._run_event_tap, daemon=True)
            print("[Hotkey] CGEventTap-Modus (Fn+Shift)")
        else:
            print(
                "[Hotkey] ⚠️  Input Monitoring Berechtigung fehlt!\n"
                "[Hotkey] → Systemeinstellungen > Datenschutz & Sicherheit > Eingabeüberwachung\n"
                "[Hotkey] → VoiceFlow.app hinzufügen und Neustart\n"
                "[Hotkey] Fallback: CGEventSourceKeyState-Polling"
            )
            self._thread = threading.Thread(
                target=self._run_polling_fallback, daemon=True
            )
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._run_loop:
            try:
                CFRunLoopStop(self._run_loop)
            except Exception:
                pass

    # --------------------------------------------------------------- CGEventTap

    def _run_event_tap(self) -> None:
        print("[Hotkey] Poll-Thread gestartet (Fn+Shift) – CGEventTap")

        event_mask = (
            (1 << kCGEventKeyDown) | (1 << kCGEventKeyUp) | (1 << kCGEventFlagsChanged)
        )

        def _callback(proxy, event_type, event, refcon):
            try:
                if event_type == kCGEventFlagsChanged:
                    try:
                        flags = (
                            NSEvent.eventWithCGEvent_(event).modifierFlags()
                            if event
                            else 0
                        )
                        self._fn_down = bool(flags & _NSFnKeyMask)
                        flag_shift_down = bool(flags & _NSShiftKeyMask)
                        if not self._active or not flag_shift_down:
                            self._shift_down = flag_shift_down
                        self._update_combo(source="flags")
                    except Exception:
                        pass  # ungültiges Fn-Event ignorieren, Zustand nicht zurücksetzen
                elif event_type in (kCGEventKeyDown, kCGEventKeyUp):
                    keycode = CGEventGetIntegerValueField(
                        event, kCGKeyboardEventKeycode
                    )
                    if keycode in _SHIFT_KEYCODE:
                        if event_type == kCGEventKeyDown:
                            self._shift_keys_down.add(keycode)
                        else:
                            self._shift_keys_down.discard(keycode)
                        self._shift_down = bool(self._shift_keys_down)
                        self._update_combo(source="shift_key")
            except Exception as e:
                print(f"[Hotkey] Callback-Fehler: {e}")
            return event

        tap = CGEventTapCreate(
            kCGHIDEventTap,
            kCGHeadInsertEventTap,
            kCGEventTapOptionListenOnly,
            event_mask,
            _callback,
            None,
        )

        if tap is None:
            print("[Hotkey] CGEventTap konnte nicht erstellt werden → Fallback")
            self._run_polling_fallback()
            return

        source = CFMachPortCreateRunLoopSource(None, tap, 0)
        self._run_loop = CFRunLoopGetCurrent()
        CFRunLoopAddSource(self._run_loop, source, kCFRunLoopCommonModes)
        CGEventTapEnable(tap, True)
        print("[Hotkey] CGEventTap aktiv")

        while self._running:
            CFRunLoopRun()

    def _update_combo(self, source: str = "state") -> None:
        combo = self._fn_down and self._shift_down

        if combo and not self._active:
            self._active = True
            print("[Hotkey] Fn+Shift GEDRÜCKT")
            threading.Thread(target=self._on_start, daemon=True).start()
        elif self._active and not self._shift_down:
            self._active = False
            print("[Hotkey] Fn+Shift LOSGELASSEN")
            threading.Thread(target=self._on_stop, daemon=True).start()
        elif self._active and not self._fn_down and source == "flags":
            print("[Hotkey] Fn-Flag verloren während Shift gehalten wird → Aufnahme läuft weiter")

    # ----------------------------------------------------------- Polling-Fallback

    def _run_polling_fallback(self) -> None:
        from Quartz import CGEventSourceKeyState, kCGEventSourceStateHIDSystemState  # type: ignore

        print("[Hotkey] Poll-Thread gestartet (Fn+Shift) – Polling-Fallback")
        _counter = 0
        while self._running:
            try:
                fn = bool(
                    CGEventSourceKeyState(
                        kCGEventSourceStateHIDSystemState, _FN_KEYCODE
                    )
                )
                sh = any(
                    bool(CGEventSourceKeyState(kCGEventSourceStateHIDSystemState, k))
                    for k in _SHIFT_KEYCODE
                )
                combo = fn and sh

                if combo and not self._active:
                    self._active = True
                    print("[Hotkey] Fn+Shift GEDRÜCKT")
                    threading.Thread(target=self._on_start, daemon=True).start()
                elif self._active and not sh:
                    self._active = False
                    print("[Hotkey] Fn+Shift LOSGELASSEN")
                    threading.Thread(target=self._on_stop, daemon=True).start()

                _counter += 1
                if _counter >= 250:
                    _counter = 0
                    print(f"[Hotkey] alive – Fn={fn} Shift={sh}")

            except Exception as e:
                print(f"[Hotkey] FEHLER im Poll-Thread: {e}")

            time.sleep(POLL_INTERVAL)
