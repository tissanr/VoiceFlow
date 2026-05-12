"""
VocabLearner: Lernt automatisch Korrekturen aus LLM-Post-Processing.

Vergleicht Original-Whisper-Text mit LLM-korrigiertem Text und speichert
erkannte Korrekturen in ~/.voiceflow/vocab_cache.json.

Diese Daten werden für zwei Zwecke genutzt:
1. Whisper initial_prompt anreichern → bessere Erstkennnung
2. Schnelle Wort-Ersetzung ohne LLM (apply_learned_corrections)
"""

import json
import re
import threading
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

VOCAB_FILE = Path.home() / ".voiceflow" / "vocab_cache.json"
MAX_ENTRIES = 100  # maximale Einträge (LRU – älteste werden verdrängt)
MAX_PHRASE_WORDS = 4  # maximale Wortlänge einer erlernten Phrase
MIN_OBSERVATIONS = 2  # erst ab dann werden Korrekturen aktiv angewendet
MIN_PROMPT_OBSERVATIONS = 3  # Whisper-Prompt erst nach mehr Evidenz anreichern


def _tokenize(text: str) -> list[str]:
    """Teilt Text in Wörter (lowercase, Satzzeichen entfernt)."""
    return re.findall(r"[a-zA-ZäöüÄÖÜß0-9\-]+", text.lower())


def _tokenize_preserve_case(text: str) -> list[str]:
    """Teilt Text in Wörter ohne Groß-/Kleinschreibung zu verändern."""
    return re.findall(r"[a-zA-ZäöüÄÖÜß0-9\-]+", text)


def extract_corrections(original: str, corrected: str) -> dict[str, str]:
    """
    Findet Unterschiede zwischen Original und Korrektur und gibt
    ein Dict {original_phrase_lower: corrected_phrase_original_case} zurück.

    Nur Korrekturen mit 1–MAX_PHRASE_WORDS Wörtern werden extrahiert.
    """
    orig_words_lower = _tokenize(original)
    corr_words_lower = _tokenize(corrected)
    corr_words_cased = _tokenize_preserve_case(corrected)

    if not orig_words_lower or not corr_words_lower:
        return {}

    matcher = SequenceMatcher(None, orig_words_lower, corr_words_lower, autojunk=False)
    corrections: dict[str, str] = {}

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue

        orig_phrase = " ".join(orig_words_lower[i1:i2])
        corr_phrase = " ".join(corr_words_lower[j1:j2])

        # Phrasen zu lang → überspringen
        if (i2 - i1) > MAX_PHRASE_WORDS or (j2 - j1) > MAX_PHRASE_WORDS:
            continue

        # Leere Phrasen überspringen
        if not orig_phrase or not corr_phrase:
            continue

        # Reine Groß-/Kleinschreibung überspringen
        if orig_phrase == corr_phrase:
            continue

        # Originalschreibweise des korrigierten Begriffs verwenden
        corr_phrase_cased = " ".join(corr_words_cased[j1:j2])

        # Nur lernen wenn die Korrektur wie ein Eigenname / Tech-Begriff aussieht:
        # muss mind. einen Großbuchstaben enthalten (CamelCase, Abkürzung, etc.)
        # → verhindert dass normale Wörter ("besser" → "Danke") gelernt werden
        if not _looks_like_proper_term(corr_phrase_cased):
            continue

        corrections[orig_phrase] = corr_phrase_cased

    return corrections


def _looks_like_proper_term(phrase: str) -> bool:
    """
    Gibt True zurück wenn die Phrase wie ein Eigenname oder Tech-Begriff aussieht.
    Kriterium: enthält Großbuchstaben (außer nur am Satzanfang) ODER
               enthält Ziffern gemischt mit Buchstaben (z.B. "Phi-4", "GPT-4").

    Verhindert dass normale Wörter in den Vocab-Cache aufgenommen werden.
    Beispiele:
      "OpenAI"  → True  (Großbuchstaben innen)
      "MLX"     → True  (alles Groß)
      "ChatGPT" → True  (CamelCase)
      "GitHub"  → True
      "Phi-4"   → True  (Ziffer + Buchstabe)
      "besser"  → False (nur Kleinbuchstaben, kein Sonderzeichen)
      "korrekt" → False
      "Danke"   → False (nur erster Buchstabe groß)
    """
    words = phrase.split()
    for word in words:
        # Enthält Ziffer + Buchstabe gemischt → Tech-Begriff
        if re.search(r"[0-9]", word) and re.search(r"[a-zA-Z]", word):
            return True
        # Mehr als ein Großbuchstabe → Abkürzung oder CamelCase
        if sum(1 for c in word if c.isupper()) >= 2:
            return True
        # Großbuchstabe nicht am Anfang → CamelCase (z.B. "iPhone")
        if len(word) > 1 and any(c.isupper() for c in word[1:]):
            return True
    return False


def apply_learned_corrections(text: str, corrections: dict[str, str]) -> str:
    """
    Wendet gelernte Korrekturen auf den Text an (case-insensitiv, wortgrenzen-sicher).
    Längere Phrasen werden zuerst angewendet um Konflikte zu vermeiden.
    """
    if not corrections:
        return text

    # Längere Phrasen zuerst (verhindert Teilersetzungen)
    sorted_corrections = sorted(corrections.items(), key=lambda x: -len(x[0]))

    for wrong, right in sorted_corrections:
        pattern = (
            r"(?<![a-zA-ZäöüÄÖÜß0-9])" + re.escape(wrong) + r"(?![a-zA-ZäöüÄÖÜß0-9])"
        )
        text = re.sub(pattern, right, text, flags=re.IGNORECASE)

    return text


class VocabLearner:
    """
    Persistentes Vokabular-Lernsystem.

    Lädt ~/.voiceflow/vocab_cache.json beim Start und speichert neue
    Korrekturen asynchron im Hintergrund.

    Thread-safe: alle Schreibzugriffe auf self._data laufen unter self._lock.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = self._load()
        self._order: list[str] = list(self._data.keys())  # LRU-Reihenfolge

    # ----------------------------------------------------------------- public

    def learn(self, original: str, corrected: str) -> None:
        """
        Vergleicht original (Whisper) mit corrected (LLM) und speichert
        neue Korrekturen. Wird im Hintergrund-Thread aufgerufen.
        """
        new_pairs = extract_corrections(original, corrected)
        if not new_pairs:
            return

        changed = False
        with self._lock:
            for wrong, right in new_pairs.items():
                if wrong not in self._data:
                    # LRU: ältesten Eintrag verdrängen wenn voll
                    if len(self._data) >= MAX_ENTRIES:
                        oldest = self._order.pop(0)
                        del self._data[oldest]
                    self._data[wrong] = {"correct": right, "count": 1}
                    self._order.append(wrong)
                    changed = True
                    print(f"[VocabLearner] Beobachtet: '{wrong}' → '{right}' (1x)")
                    continue

                entry = self._data[wrong]
                if entry.get("correct") != right:
                    entry["correct"] = right
                entry["count"] = int(entry.get("count", 0)) + 1
                changed = True
                print(
                    f"[VocabLearner] Bestätigt: '{wrong}' → '{entry['correct']}' "
                    f"({entry['count']}x)"
                )

        if changed:
            self._save()

    def get_vocabulary(self) -> list[str]:
        """Gibt Liste der korrekten Begriffe zurück (für Whisper initial_prompt)."""
        with self._lock:
            return [
                str(entry["correct"])
                for entry in self._data.values()
                if int(entry.get("count", 0)) >= MIN_PROMPT_OBSERVATIONS
            ]

    def get_corrections(self) -> dict[str, str]:
        """Gibt Korrekturen-Dict zurück (für apply_learned_corrections)."""
        with self._lock:
            return {
                wrong: str(entry["correct"])
                for wrong, entry in self._data.items()
                if int(entry.get("count", 0)) >= MIN_OBSERVATIONS
            }

    def size(self) -> int:
        with self._lock:
            return sum(
                1
                for entry in self._data.values()
                if int(entry.get("count", 0)) >= MIN_OBSERVATIONS
            )

    # ---------------------------------------------------------------- private

    def _load(self) -> dict[str, dict[str, Any]]:
        if not VOCAB_FILE.exists():
            return {}
        try:
            with open(VOCAB_FILE, encoding="utf-8") as f:
                data = json.load(f)
            loaded: dict[str, dict[str, Any]] = {}
            for key, value in data.items():
                if not isinstance(key, str):
                    continue
                if isinstance(value, str):
                    loaded[key] = {"correct": value, "count": 1}
                elif isinstance(value, dict) and "correct" in value:
                    loaded[key] = {
                        "correct": str(value["correct"]),
                        "count": int(value.get("count", 1)),
                    }
            return loaded
        except Exception as exc:
            print(f"[VocabLearner] Konnte vocab_cache.json nicht laden: {exc}")
            return {}

    def _save(self) -> None:
        try:
            VOCAB_FILE.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                snapshot = dict(self._data)
            with open(VOCAB_FILE, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            print(f"[VocabLearner] Konnte vocab_cache.json nicht speichern: {exc}")
