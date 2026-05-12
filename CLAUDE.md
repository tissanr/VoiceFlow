# VoiceFlow – Claude Code Instruktionen

Diese Datei wird von Claude Code automatisch bei jedem Session-Start gelesen.

## Pflichtschritte zu Beginn jeder Session

1. **ROADMAP.md lesen** – enthält den vollständigen Entwicklungsstand, Architektur und offene Punkte
2. **Kontext verstehen** bevor du Änderungen vorschlägst
3. **Nach jeder abgeschlossenen Änderung**: ROADMAP.md aktualisieren (Datum, was geändert wurde, warum)

## Pflichtschritte nach Änderungen

- Abgeschlossene Features in ROADMAP.md unter "Abgeschlossen" eintragen
- Neue offene Punkte unter "Geplant / Offen" ergänzen
- "Aktueller Stand" Abschnitt aktuell halten
- `.pyc`-Cache löschen nach Änderungen an Python-Dateien:
  ```bash
  rm -f core/__pycache__/*.pyc ui/__pycache__/*.pyc
  ```

## Installation auf diesem Mac

**Projekt-Pfad:** `~/dev/VoiceFlow/` (nicht `~/VoiceFlow/`)

Die `build_app.py` wurde auf diesen Pfad angepasst (`VOICEFLOW_DIR` und C-Launcher-Pfade).

**Schritte zum Bauen:**

```bash
# Falls venv-Symlink gebrochen ist (python3.12 von brew statt /Library/Frameworks):
ln -sf /opt/homebrew/bin/python3.12 venv/bin/python3.12

# App bauen:
venv/bin/python3.12 build_app.py
# → ~/Applications/VoiceFlow.app

# Gatekeeper-Quarantäne entfernen:
xattr -dr com.apple.quarantine ~/Applications/VoiceFlow.app
xattr -dr com.apple.quarantine ~/dev/VoiceFlow/venv/
```

**Beim ersten Start** fragt macOS nach Mikrofon, Accessibility und Input Monitoring – alle drei erlauben.

## Projekt-Konventionen

- **Python-Umgebung**: `venv/bin/python` (nicht `python` oder `python3`)
- **Logs**: `~/.voiceflow/voiceflow.log`
- **Vocab-Cache**: `~/.voiceflow/vocab_cache.json`
- **Settings**: `~/.voiceflow/settings.json`
- **Sprache**: Kommentare und Ausgaben auf Deutsch
- **Typen**: `Optional[X]` statt `X | None` (pyobjc-Kompatibilität)
- **Keine neuen Berechtigungen** ohne explizite Zustimmung des Users
