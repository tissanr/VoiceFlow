# homebrew-voiceflow

Homebrew Tap für [VoiceFlow](https://github.com/tissanr/VoiceFlow) – lokale macOS Push-to-Talk Sprache-zu-Text App.

**Voraussetzungen:** Apple Silicon Mac (M1/M2/M3), macOS Ventura oder neuer.

---

## Installation (Cask – empfohlen)

Lädt ein fertiges `.app`-Bundle herunter und richtet die Python-Umgebung automatisch ein:

```bash
brew tap tissanr/voiceflow
brew install --cask voiceflow
```

> Die Python-Abhängigkeiten (~1 GB: mlx, mlx-whisper, pyobjc, …) werden beim Install automatisch eingerichtet. Das dauert einige Minuten.

---

## Installation (Formula – Build from Source)

Kompiliert alles lokal aus dem Quellcode:

```bash
brew tap tissanr/voiceflow
brew install tissanr/voiceflow/voiceflow
```

Oder direkt vom `main`-Branch:

```bash
brew install --HEAD tissanr/voiceflow/voiceflow
```

---

## Erster Start

Beim ersten Start fragt macOS nach drei Berechtigungen – alle erlauben:

1. **Mikrofon** – für lokale Spracherkennung
2. **Accessibility (Eingabehilfen)** – für Cursor-Kontext und Text-Injektion
3. **Input Monitoring** – für den `Fn + Shift` Hotkey

**Hotkey:** `Fn + Shift` gedrückt halten → sprechen → loslassen

---

## Deinstallation

```bash
# Cask:
brew uninstall --cask voiceflow

# Formula:
brew uninstall voiceflow

# Benutzerdaten entfernen (optional):
rm -rf ~/.voiceflow
```
