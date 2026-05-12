# VoiceFlow – Bugliste

> **Letzte Aktualisierung:** 2026-04-27
> Hier werden bekannte Bugs dokumentiert, priorisiert und ihr Behebungs-Status verfolgt.

---

## Legende

**Status:**

- 🔴 Offen
- 🟡 In Arbeit
- 🟢 Behoben

**Priorität:**

- `P1` Kritisch – App nicht nutzbar
- `P2` Hoch – wichtige Funktion beeinträchtigt
- `P3` Mittel – störend, aber Workaround vorhanden
- `P4` Niedrig – Kleinigkeit / nice-to-fix

---

## Offene Bugs

### BUG-001 · Cursor-Kontext schlägt fehl in nicht-Chromium Electron-Apps

| Feld                 | Wert                     |
| -------------------- | ------------------------ |
| **Status**           | 🔴 Offen                 |
| **Priorität**        | P3                       |
| **Betroffene Datei** | `core/cursor_context.py` |
| **Entdeckt**         | 2026-04-06               |

**Beschreibung:**
Electron-Apps, die nicht auf Chromium basieren oder `AXManualAccessibility` nicht unterstützen, liefern keinen Cursor-Kontext. Die Großschreibung wird dann ggf. falsch gesetzt.

**Schritte zur Reproduktion:**

1. VoiceFlow starten
2. In eine betroffene App wechseln (z.B. nicht-Chromium Electron-App)
3. Push-to-Talk verwenden
4. Großschreibung des ersten Wortes beobachten

**Workaround:** Strategy 3 (Tree-Traversal) greift als Fallback, deckt aber nicht alle Fälle ab.

---

### BUG-002 · LLM erste Aktivierung sehr langsam

| Feld                   | Wert                                 |
| ---------------------- | ------------------------------------ |
| **Status**             | 🟢 Behoben (2026-04-27)              |
| **Priorität**          | P3                                   |
| **Betroffene Dateien** | `ui/menubar_app.py`, `ui/overlay.py` |
| **Entdeckt**           | 2026-04-06                           |

**Beschreibung:**
Beim ersten Verwenden des LLM-Post-Processings in einer Session muss das Modell (Ollama) erst in den RAM geladen werden. Dies verursachte eine merkliche Verzögerung von mehreren Sekunden nach der ersten Spracheingabe.

**Ursache:** `_warmup_ollama_bg()` wurde nach `show_ready()` in einem separaten Thread gestartet — das Overlay zeigte "Modell bereit" obwohl Ollama noch kalt war. Der User konnte sofort sprechen und traf auf einen kalten LLM-Call.

**Lösung:** `_warmup_ollama_bg()` wird jetzt synchron im Startup-Thread aufgerufen, bevor `show_ready()` erscheint. Das Overlay zeigt währenddessen "LLM lädt …" (via `update_spinner_text`). "Modell bereit" erscheint erst wenn beide Warmups (Whisper + Ollama) abgeschlossen sind.

---

### BUG-003 · Whisper unzuverlässig bei kurzen Aufnahmen unter 1 Sekunde

| Feld                 | Wert                  |
| -------------------- | --------------------- |
| **Status**           | 🔴 Offen              |
| **Priorität**        | P4                    |
| **Betroffene Datei** | `core/transcriber.py` |
| **Entdeckt**         | 2026-04-06            |

**Beschreibung:**
Sehr kurze Aufnahmen (< 1 Sekunde) liefern schlechte oder leere Transkriptions-Ergebnisse. Whisper benötigt ausreichend Audio-Kontext für eine zuverlässige Erkennung.

**Schritte zur Reproduktion:**

1. Hotkey nur kurz drücken (< 1s)
2. Ein einzelnes kurzes Wort sprechen
3. Transkriptions-Ergebnis beobachten

**Workaround:** Mindestens 1–2 Sekunden sprechen.

---

### BUG-005 · Aufzählungsformatierung (erstens/zweitens) funktioniert nicht

| Feld                   | Wert                                                                        |
| ---------------------- | --------------------------------------------------------------------------- |
| **Status**             | 🔴 Offen                                                                    |
| **Priorität**          | P2                                                                          |
| **Betroffene Dateien** | `core/post_processor.py`, `core/llm_post_processor.py`, `ui/menubar_app.py` |
| **Entdeckt**           | 2026-04-08                                                                  |

**Beschreibung:**
Wenn der Benutzer „erstens … zweitens …" spricht, erscheint der Output einzeilig statt als mehrzeilige nummerierte Liste. Beobachteter Output in Notion: `1. Auto,` (nur erstes Element, kein Zeilenumbruch).

**Schritte zur Reproduktion:**

1. VoiceFlow starten, LLM-Post-Processing aktiv
2. In Notion Push-to-Talk halten
3. Sprechen: „Erstens Auto, zweitens Laptop"
4. Erwarteter Output: `1. Auto\n2. Laptop` — tatsächlicher Output: `1. Auto,` (einzeilig)

**Bisherige Fix-Versuche (beide ohne Erfolg):**

- `post_process()` außerhalb des LLM-Branch verschoben → läuft jetzt immer nach LLM (`ui/menubar_app.py`, 2026-04-08)
- `\n` in `_via_keyboard_typing()` → Return-Keycode 36 statt Unicode-Zeichen (`core/text_injector.py`, 2026-04-08)

**Wahrscheinliche Ursachen (noch nicht verifiziert):**

- (a) LLM wandelt „erstens/zweitens" in andere Formulierung um → `post_process()` erkennt kein Muster
- (b) `_validate_output()` verwirft LLM-Output wegen Wortanzahl-Abweichung → unformatiertes Original landet beim Inject
- (c) Notion ignoriert Return-Keycode in bestimmten Kontexten

**Nächster Schritt:** Log-Output nach Spracheingabe auswerten (`[Whisper]`, `[LLM]`, `[Inject]`-Zeilen in `~/.voiceflow/voiceflow.log`) um Ursache einzugrenzen.

**Workaround:** Keiner.

---

## Behobene Bugs

### BUG-004 · Halluzinations-Filter greift nicht bei Nur-Satzzeichen-Output

| Feld                 | Wert                    |
| -------------------- | ----------------------- |
| **Status**           | 🟢 Behoben (2026-04-06) |
| **Priorität**        | P2                      |
| **Betroffene Datei** | `core/transcriber.py`   |

**Beschreibung:** Whisper halluzinierte `"!"` oder `"..."` bei 3–4 Sekunden Stille, da `no_speech_prob` knapp unter dem 0.5-Schwellwert lag.

**Lösung:** Regex-Filter: wenn Text nach Entfernen aller Nicht-Wort-Zeichen leer ist → `""` zurückgeben.

---

### BUG-006 · Tests: `overlay.show_copied()` wird nie aufgerufen — stattdessen `hide()`

| Feld                   | Wert                                                      |
| ---------------------- | --------------------------------------------------------- |
| **Status**             | 🟢 Behoben (2026-04-26)                                   |
| **Priorität**          | P4                                                        |
| **Betroffene Dateien** | `core/text_delivery.py`, `tests/test_menubar_delivery.py` |
| **Entdeckt**           | 2026-04-26                                                |

**Beschreibung:**
`FakeOverlay` in den Tests hatte `show_clipboard_flash` nicht implementiert — der else-Zweig rief `hide()` auf. Alle betroffenen Tests waren nach der Best-Effort-Delivery-Umstrukturierung (2026-04-26) bereits grün, da die Delivery-Logik und die Test-Stubs zusammen überarbeitet wurden.

**Behobene Tests:**

- `test_deliver_text_copies_when_cursor_injection_fails`
- `test_deliver_text_copies_when_cursor_context_is_none`

---

### BUG-007 · Tests: Browser-Fallback ruft `inject_text()` nicht mehr auf

| Feld                   | Wert                                                      |
| ---------------------- | --------------------------------------------------------- |
| **Status**             | 🟢 Behoben (2026-04-26)                                   |
| **Priorität**          | P4                                                        |
| **Betroffene Dateien** | `core/text_delivery.py`, `tests/test_menubar_delivery.py` |
| **Entdeckt**           | 2026-04-26                                                |

**Beschreibung:**
Tests mockten `inject_text`, die Implementierung rief aber `trigger_paste()` direkt auf. Mit der Best-Effort-Delivery-Umstrukturierung (2026-04-26) wurden Tests und Implementierung auf `trigger_paste` vereinheitlicht.

**Behobene Tests:**

- `test_deliver_text_browser_fallback_copies_and_pastes`
- `test_deliver_text_browser_fallback_copies_even_when_paste_fails`
- `test_deliver_text_safari_without_cursor_uses_browser_fallback`

---

### BUG-008 · Test: `MIN_INPUT_RMS`-Schwelle im Transcriber unter Test-Wert gesenkt

| Feld                   | Wert                                               |
| ---------------------- | -------------------------------------------------- |
| **Status**             | 🟢 Behoben (2026-04-26)                            |
| **Priorität**          | P4                                                 |
| **Betroffene Dateien** | `core/transcriber.py`, `tests/test_transcriber.py` |
| **Entdeckt**           | 2026-04-26                                         |

**Beschreibung:**
`MIN_INPUT_RMS` wurde gesenkt, der Test-Wert war hardcodiert und lag oberhalb der neuen Schwelle — Filter griff nicht mehr.

**Lösung:** Test formuliert `input_rms` relativ zur importierten `MIN_INPUT_RMS`-Konstante (`MIN_INPUT_RMS * 0.5`).

---

### BUG-009 · Test: `word_logger`-Zeitstempel hardcodiert, veraltet nach Datum-Rollover

| Feld                 | Wert                        |
| -------------------- | --------------------------- |
| **Status**           | 🟢 Behoben (2026-04-26)     |
| **Priorität**        | P4                          |
| **Betroffene Datei** | `tests/test_word_logger.py` |
| **Entdeckt**         | 2026-04-26                  |

**Beschreibung:**
Hardcodierte Datumsstempel `2026-04-12` / `2026-04-10` wurden nach Ablauf zu alt — Statistiken für `today` und `week` gaben 0 zurück.

**Lösung:** Zeitstempel relativ zu `date.today()` erzeugt (`timedelta`).

---

### BUG-010 · Tests: `_period_change_badge`-Strings veraltet nach Analytics-Dashboard-Umbenennung

| Feld                 | Wert                           |
| -------------------- | ------------------------------ |
| **Status**           | 🟢 Behoben (2026-04-27)        |
| **Priorität**        | P4                             |
| **Betroffene Datei** | `tests/test_history_window.py` |
| **Entdeckt**         | 2026-04-27                     |

**Beschreibung:**
`_period_change_badge()` wurde beim Analytics-Dashboard-Feature (2026-04-26) auf kürzere Badge-Texte umgestellt (`"Erste 30T"`, `"↑ +368% 30T"`). Die Tests enthielten noch die alten Strings (`"Keine Vorperiode"`, `"↑ +368% vs. davor"`).

**Fehlschlagende Tests:**

- `test_period_change_badge_uses_neutral_copy_without_previous_period`
- `test_period_change_badge_formats_positive_negative_and_zero_changes`

**Lösung:** Test-Assertions auf aktuelle Implementierungs-Strings aktualisiert.

---

## Neuen Bug hinzufügen

Vorlage kopieren und unter "Offene Bugs" einfügen:

```markdown
### BUG-XXX · Kurzbeschreibung

| Feld                 | Wert                |
| -------------------- | ------------------- |
| **Status**           | 🔴 Offen            |
| **Priorität**        | P?                  |
| **Betroffene Datei** | `pfad/zur/datei.py` |
| **Entdeckt**         | YYYY-MM-DD          |

**Beschreibung:**
...

**Schritte zur Reproduktion:**

1. ...

**Workaround:** Keiner / ...
```
