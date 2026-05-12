#!/usr/bin/env python3
"""
VoiceFlow – lokale Sprache-zu-Text Menubar-App für macOS
=========================================================
Starten:  python main.py
Hotkey:   ⌥Space  (Option + Leertaste)  →  Aufnahme starten / stoppen
"""

import sys
import os
import fcntl
from pathlib import Path

# Sicherstellen, dass das Projektverzeichnis im Python-Pfad ist
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Logging in Datei umleiten (damit auch .app-Starts nachvollziehbar sind)
_log = Path.home() / ".voiceflow" / "voiceflow.log"
_log.parent.mkdir(parents=True, exist_ok=True)
_f = open(_log, "a", buffering=1)
sys.stdout = _f
sys.stderr = _f

_lock_f = None


def acquire_single_instance_lock() -> bool:
    """Verhindert mehrere parallele Python-Instanzen mit doppelten Hotkeys."""
    global _lock_f
    lock_path = Path.home() / ".voiceflow" / "voiceflow.lock"
    _lock_f = open(lock_path, "w")
    try:
        fcntl.flock(_lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    _lock_f.seek(0)
    _lock_f.truncate()
    _lock_f.write(str(os.getpid()))
    _lock_f.flush()
    return True


def check_accessibility() -> bool:
    """Prüft ob die Bedienungshilfen-Berechtigung erteilt wurde."""
    try:
        from ApplicationServices import AXIsProcessTrusted  # type: ignore

        return bool(AXIsProcessTrusted())
    except Exception:
        return False


def request_accessibility() -> bool:
    """
    Fordert Accessibility-Berechtigung an (öffnet System-Dialog falls nötig).
    Gibt True zurück wenn bereits erteilt.
    """
    try:
        from ApplicationServices import (  # type: ignore
            AXIsProcessTrustedWithOptions,
            kAXTrustedCheckOptionPrompt,
        )

        options = {kAXTrustedCheckOptionPrompt: True}
        return bool(AXIsProcessTrustedWithOptions(options))
    except Exception:
        return check_accessibility()


def main() -> None:
    print("=" * 50)
    print("  VoiceFlow startet …")
    print("  Hotkey: ⌥Space (Option + Leertaste)")
    print("=" * 50)

    print(f"[VoiceFlow] Python-Pfad: {sys.executable}")
    if os.environ.get("VOICEFLOW_LOCK_HELD_BY_LAUNCHER") == "1":
        print("[VoiceFlow] Single-Instance-Lock vom App-Launcher übernommen")
    elif not acquire_single_instance_lock():
        print("[VoiceFlow] Bereits laufende Instanz gefunden → Start abgebrochen")
        return

    # Accessibility anfordern — öffnet macOS-Dialog wenn nicht erteilt
    if not request_accessibility():
        print(
            "[VoiceFlow] ⚠️  Accessibility NICHT erteilt → Text-Injektion funktioniert nicht"
        )
        print(
            "[VoiceFlow] → Öffne Systemeinstellungen > Datenschutz & Sicherheit > Bedienungshilfen"
        )
        print(f"[VoiceFlow] → Füge diesen Prozess hinzu: {sys.executable}")
    else:
        print("[VoiceFlow] ✅ Accessibility-Berechtigung vorhanden → CGEventPost aktiv")

    from ui.menubar_app import VoiceFlowApp
    import AppKit  # type: ignore

    NSApp = AppKit.NSApplication.sharedApplication()
    NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

    app = VoiceFlowApp()

    print("[VoiceFlow] ✅ Läuft. Icon erscheint in der Menüleiste.")
    app.run()


if __name__ == "__main__":
    main()
