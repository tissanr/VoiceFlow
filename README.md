# VoiceFlow

Lokale Push-to-Talk Sprache-zu-Text App für macOS (Apple Silicon).
Hotkey gedrückt halten → sprechen → loslassen → Text erscheint an der Cursor-Position.

Alles läuft **lokal** auf dem Gerät — kein Cloud-Dienst, kein API-Key, keine Internetverbindung nötig.

---

## Voraussetzungen

- macOS 13+ auf Apple Silicon (M1/M2/M3/M4)
- Python 3.12
- Xcode Command Line Tools (`xcode-select --install`)

---

## Installation

```bash
# 1. Repo klonen und ins Projektverzeichnis wechseln
git clone <repo-url> VoiceFlow
cd VoiceFlow

# 2. Virtuelle Umgebung erstellen
python3.12 -m venv venv

# 3. Abhängigkeiten installieren
venv/bin/pip install -r requirements.txt
```

---

## App bauen & starten

### Als .app Bundle (empfohlen)

```bash
venv/bin/python3.12 build_app.py
```

Danach: **Finder → Home → Applications → VoiceFlow.app** starten.

Beim ersten Start blockiert macOS die App als „nicht verifiziert". Quarantäne entfernen:

```bash
xattr -dr com.apple.quarantine ~/Applications/VoiceFlow.app
xattr -dr com.apple.quarantine venv/
```

> **Wichtig nach jedem Rebuild:** macOS vergisst die Accessibility-Berechtigung bei jeder Neukompilierung.
> Systemeinstellungen → Datenschutz & Sicherheit → Bedienungshilfen → VoiceFlow.app neu hinzufügen.

### Direkt aus dem Terminal (Entwicklung)

```bash
venv/bin/python3.12 main.py
```

---

## Berechtigungen

Beim ersten Start öffnet sich automatisch ein macOS-Dialog.

| Berechtigung         | Wozu                                                 |
| -------------------- | ---------------------------------------------------- |
| **Bedienungshilfen** | Text per Tastatur-Simulation in andere Apps einfügen |
| **Mikrofon**         | Sprache aufnehmen                                    |
| **Input Monitoring** | Fn+Shift Hotkey global erkennen                      |

---

## Bedienung

| Aktion              | Beschreibung                                     |
| ------------------- | ------------------------------------------------ |
| `Fn + Shift` halten | Aufnahme starten                                 |
| Loslassen           | Aufnahme stoppen → Transkription → Text einfügen |

Der Hotkey ist nicht konfigurierbar (fest im Code).

---

## Menü

Klick auf das Mikrofon-Icon in der Menüleiste:

- **Verlauf** — letzte Transkriptionen mit Datum/Uhrzeit, kopierbar
- **Modell** — Whisper-Modellgröße wählen (tiny → large)
- **Sprache** — Automatisch / Deutsch / English
- **Mikrofon** — Eingabegerät auswählen
- **Töne** — Aufnahme-Sounds an/aus
- **Bei Login starten** — Autostart ein/aus
- **Statistik** — Wörter heute / 7 Tage / Gesamt

---

## Whisper-Modelle

Modelle werden beim ersten Aufruf automatisch von HuggingFace geladen.
Eine Fortschrittsanzeige erscheint während des Downloads.

| Modell     | Größe   | Geschwindigkeit | Genauigkeit |
| ---------- | ------- | --------------- | ----------- |
| tiny       | ~75 MB  | sehr schnell    | gering      |
| base       | ~145 MB | schnell         | mittel      |
| small      | ~466 MB | schnell         | gut         |
| **medium** | ~1,5 GB | mittel          | sehr gut    |
| large      | ~3 GB   | langsam         | exzellent   |

Cache-Speicherort: `~/.cache/huggingface/hub/`

---

## Projektstruktur

```
VoiceFlow/
├── main.py                   # Einstiegspunkt, Accessibility-Check
├── build_app.py              # Baut VoiceFlow.app (C-Launcher + Info.plist)
│
├── core/
│   ├── audio_recorder.py     # Mikrofon-Aufnahme (sounddevice)
│   ├── hotkey_manager.py     # Globaler Hotkey (pynput)
│   ├── model_downloader.py   # HuggingFace-Download mit Fortschritt
│   ├── model_manager.py      # Lokalen Cache prüfen
│   ├── text_injector.py      # Text in aktive App einfügen (Socket → C-Launcher)
│   ├── transcriber.py        # Whisper-Transkription (mlx-whisper)
│   └── word_logger.py        # Wort-Statistik (JSONL)
│
├── ui/
│   ├── menubar_app.py        # Menüleisten-App (rumps)
│   ├── overlay.py            # Aufnahme/Verarbeitungs-Overlay (NSPanel)
│   └── history_window.py     # Verlauf-Fenster (NSWindow)
│
├── settings/
│   └── app_settings.py       # Einstellungen (JSON, dataclass)
│
└── resources/
    └── icon.png              # Menüleisten-Icon
```

---

## Datenspeicherung

Alle Daten bleiben lokal auf dem Gerät:

| Datei                         | Inhalt                                         |
| ----------------------------- | ---------------------------------------------- |
| `~/.voiceflow/settings.json`  | App-Einstellungen                              |
| `~/.voiceflow/word_log.jsonl` | Transkriptions-Log (Text, Wörter, Zeitstempel) |
| `~/.voiceflow/voiceflow.log`  | App-Log (Fehler, Statusmeldungen)              |

---

## Technische Architektur

### Text-Injektion

```
Python (text_injector.py)
  → NSPasteboard (Clipboard setzen, Unicode-korrekt)
  → Unix Socket /tmp/.voiceflow_inject.sock
  → C-Launcher (VoiceFlow.app)
  → CGEventPost Cmd+V
```

Der C-Launcher in `VoiceFlow.app` ist der einzige Prozess der Accessibility-Berechtigung benötigt. Python selbst braucht keine.

### Audio-Pipeline

```
Mikrofon → sounddevice → numpy float32
  → Normalisierung (RMS-basiert, max 6×)
  → Stille-Trimming (energie-basiert, 20ms Frames)
  → Pre-emphasis Filter (Konsonantenklarheit)
  → mlx-whisper (Apple Neural Engine)
  → Halluzinations-Filter (no_speech_prob + Blacklist)
  → Text
```

### Whisper-Parameter

```python
temperature               = 0.0    # deterministisch, kein Sampling
condition_on_previous_text = False  # keine Wiederholungsschleifen
compression_ratio_threshold = 2.0  # filtert repetitive Outputs
initial_prompt            = "Transkription auf Deutsch oder Englisch."
```

---

## Bekannte Einschränkungen

- Nur Apple Silicon (mlx-whisper läuft nicht auf Intel)
- Nach jedem `build_app.py` muss die Accessibility-Berechtigung neu erteilt werden
- Der Hotkey `Ctrl+Shift+Space` ist aktuell fest im Code definiert
