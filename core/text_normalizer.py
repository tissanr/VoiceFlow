"""
Deterministische Text-Normalisierung vor dem LLM-Schritt.

Hält sich bewusst konservativ:
- gesprochene Interpunktionskommandos in Zeichen umwandeln
- Whitespace säubern
- Leerzeichen rund um Satzzeichen korrigieren
"""

from __future__ import annotations

import re

_NEWLINE_PATTERNS = [
    r"\bneue zeile\b",
    r"\bzeilenumbruch\b",
    r"\bnewline\b",
    r"\bnew line\b",
]

_PARAGRAPH_PATTERNS = [
    r"\bneuer absatz\b",
    r"\babsatz\b",
    r"\bnew paragraph\b",
]

_SPOKEN_PUNCTUATION = [
    (r"\bkomma\b", ","),
    (r"\bcomma\b", ","),
    (r"\bpunkt\b", "."),
    (r"\bperiod\b", "."),
    (r"\bfull stop\b", "."),
    (r"\bfragezeichen\b", "?"),
    (r"\bquestion mark\b", "?"),
    (r"\bausrufezeichen\b", "!"),
    (r"\bexclamation mark\b", "!"),
    (r"\bdoppelpunkt\b", ":"),
    (r"\bcolon\b", ":"),
    (r"\bstrichpunkt\b", ";"),
    (r"\bsemicolon\b", ";"),
    (r"\bgedankenstrich\b", " - "),
    (r"\bdash\b", " - "),
    (r"\bopen bracket\b", "("),
    (r"\bclose bracket\b", ")"),
    (r"\bklammer auf\b", "("),
    (r"\bklammer zu\b", ")"),
]

_NOUN_INDICATORS = frozenset(
    {
        # Bestimmte/unbestimmte Artikel (alle Kasus)
        "der",
        "die",
        "das",
        "des",
        "dem",
        "den",
        "ein",
        "eine",
        "einen",
        "einem",
        "einer",
        "eines",
        # Präpositionskontrationen
        "im",
        "zum",
        "zur",
        "am",
        "vom",
        "beim",
        "ans",
        "ins",
        # Demonstrativpronomen
        "dieser",
        "diese",
        "diesen",
        "diesem",
        "dieses",
        "jener",
        "jene",
        "jenen",
        "jenem",
        "jenes",
        # Possessivpronomen
        "mein",
        "meine",
        "meinen",
        "meinem",
        "meiner",
        "dein",
        "deine",
        "deinen",
        "deinem",
        "deiner",
        "sein",
        "seine",
        "seinen",
        "seinem",
        "seiner",
        "ihr",
        "ihre",
        "ihren",
        "ihrem",
        "ihrer",
        "unser",
        "unsere",
        "unseren",
        "unserem",
        "unserer",
        "kein",
        "keine",
        "keinen",
        "keinem",
        "keiner",
        "jeden",
        "jeder",
        "jedem",
        "jede",
        "welchen",
        "welcher",
        "welchem",
        "welche",
        # Häufige flektierte Adjektive vor Nomen (-en Formen, nach Artikel)
        "nächsten",
        "letzten",
        "ersten",
        "zweiten",
        "dritten",
        "neuen",
        "alten",
        "wichtigen",
        "folgenden",
        "gleichen",
        # Nominativ -e Formen (z. B. "der erste Punkt", "die neue Zeile")
        "erste",
        "zweite",
        "dritte",
        "letzte",
        "nächste",
        "neue",
        "alte",
        "wichtige",
        "folgende",
        "gleiche",
    }
)

_LAST_WORD = re.compile(r"\b(\w+)$")

_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?])")
_SPACE_AFTER_PUNCT = re.compile(r"([,;:!?]|(?<!\.)\.(?!\.))(?=[^\s\d)\]}\"'])")
_ISOLATED_EXCLAMATION_AFTER_SENTENCE = re.compile(r"([.!?])\s+!\s+(?=\S)")
_MULTI_SPACE = re.compile(r"[ \t\u00A0]{2,}")
_LEADING_HORIZONTAL_SPACE = re.compile(r"^[ \t\u00A0]+\S")
_SPACE_AROUND_NEWLINE = re.compile(r"[ \t\u00A0]*\n[ \t\u00A0]*")
_MULTI_NEWLINE = re.compile(r"\n{3,}")
_FILLER_WORDS = (
    "äh",
    "ähm",
    "eh",
    "um",
    "quasi",
    "halt",
    "sozusagen",
    "irgendwie",
)
_FILLER_PATTERN = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(word) for word in _FILLER_WORDS) + r")(?!\w)[, ]*",
    re.IGNORECASE,
)


def normalize_transcript_text(
    text: str,
    *,
    enable_spoken_punctuation: bool = True,
) -> str:
    """
    Führt konservative, deterministische Bereinigungen aus.
    """
    if not text.strip():
        return text.strip()

    has_leading_space = bool(_LEADING_HORIZONTAL_SPACE.match(text))
    normalized = text.strip()
    normalized = _SPACE_AROUND_NEWLINE.sub("\n", normalized)

    if enable_spoken_punctuation:
        normalized = _replace_spoken_commands(normalized)

    normalized = _SPACE_AROUND_NEWLINE.sub("\n", normalized)
    normalized = _SPACE_BEFORE_PUNCT.sub(r"\1", normalized)
    normalized = _SPACE_AFTER_PUNCT.sub(r"\1 ", normalized)
    normalized = _ISOLATED_EXCLAMATION_AFTER_SENTENCE.sub(r"\1 ", normalized)
    normalized = _MULTI_SPACE.sub(" ", normalized)
    normalized = _MULTI_NEWLINE.sub("\n\n", normalized)

    lines = [line.strip() for line in normalized.split("\n")]
    result = "\n".join(lines)
    if has_leading_space and result and not result[0].isspace():
        return " " + result
    return result


def remove_filler_words(text: str) -> str:
    """Remove only clearly defined filler words for non-minimal polishing modes."""
    if not text.strip():
        return text.strip()
    cleaned = _FILLER_PATTERN.sub("", text)
    cleaned = _SPACE_BEFORE_PUNCT.sub(r"\1", cleaned)
    cleaned = _SPACE_AFTER_PUNCT.sub(r"\1 ", cleaned)
    cleaned = _MULTI_SPACE.sub(" ", cleaned)
    return cleaned.strip()


def _is_noun_context(text: str, match_start: int) -> bool:
    """True wenn das Wort vor der Match-Position ein Nomen-Indikator ist."""
    before = text[:match_start].rstrip()
    m = _LAST_WORD.search(before)
    return bool(m) and m.group(1).lower() in _NOUN_INDICATORS


def _context_sub(pattern: str, replacement: str, text: str) -> str:
    """re.sub mit Kontext-Prüfung: ersetzt nur wenn kein Nomen-Indikator davor steht."""

    def _repl(m, _r=replacement, _t=text):
        return m.group(0) if _is_noun_context(_t, m.start()) else _r

    return re.sub(pattern, _repl, text, flags=re.IGNORECASE)


def _replace_spoken_commands(text: str) -> str:
    result = text

    for pattern in _PARAGRAPH_PATTERNS:
        result = _context_sub(pattern, "\n\n", result)

    for pattern in _NEWLINE_PATTERNS:
        result = _context_sub(pattern, "\n", result)

    for pattern, replacement in _SPOKEN_PUNCTUATION:
        result = _context_sub(pattern, replacement, result)

    return result
