"""
Post-Processor: formatiert transkribierten Fließtext in strukturierten Output.

Läuft nach Whisper, vor der Text-Injektion — keine KI, kein Overhead.

Erkannte Muster:
  DE nummeriert : erstens / zweitens / drittens …
  DE alternativ : zum einen / zum anderen / zum dritten …
  DE punkt      : Punkt eins / Punkt zwei / Punkt drei …
  EN nummeriert : firstly / secondly / thirdly …  (sicherer als first/second)
  EN first…next : first of all / next / finally …
"""

import re

# ── Marker-Definitionen ───────────────────────────────────────────────────────
# Jede Gruppe: (marker_liste, nummeriert)
# nummeriert=True  → "1. Text"
# nummeriert=False → "- Text"

_GROUPS = [
    # Deutsch nummeriert
    (
        [
            "erstens",
            "zweitens",
            "drittens",
            "viertens",
            "fünftens",
            "sechstens",
            "siebtens",
            "achtens",
            "neuntens",
            "zehntens",
        ],
        True,
    ),
    # Deutsch "zum einen / zum anderen"
    (["zum einen", "zum anderen", "zum dritten", "zum vierten", "zum fünften"], False),
    # Deutsch "Punkt eins / Punkt zwei"
    (
        [
            "punkt eins",
            "punkt zwei",
            "punkt drei",
            "punkt vier",
            "punkt fünf",
            "punkt sechs",
        ],
        True,
    ),
    # Englisch -ly Form (sicherer als "first/second")
    (["firstly", "secondly", "thirdly", "fourthly", "fifthly", "sixthly"], True),
    # Englisch "first of all / second / …"
    (
        [
            "first of all",
            "second",
            "third",
            "fourth",
            "fifth",
            "sixth",
            "and finally",
            "finally",
        ],
        True,
    ),
]

# Trennzeichen die direkt nach einem Marker kommen können (Komma, Doppelpunkt …)
_LEADING_PUNCT = re.compile(r"^[,;:\-–—]\s*")
_FORMATTED_LIST_LINE = re.compile(r"^(?:\d+\.|-)\s+")


# ── Öffentliche API ───────────────────────────────────────────────────────────


def post_process(text: str) -> str:
    """
    Versucht Aufzählungsmuster zu erkennen und formatiert den Text als Liste.
    Gibt den Originaltext zurück wenn kein Muster gefunden wurde.
    """
    stripped = text.strip()
    if not stripped:
        return stripped

    for markers, numbered in _GROUPS:
        result = _try_format(stripped, markers, numbered)
        if result:
            return result

    return text


def count_formatted_list_items(text: str) -> int:
    """Zählt formatierte Listenzeilen im Output."""
    return sum(1 for line in text.splitlines() if _FORMATTED_LIST_LINE.match(line.strip()))


# ── Internes ──────────────────────────────────────────────────────────────────


def _try_format(text: str, markers: list[str], numbered: bool) -> str | None:
    """
    Sucht die Marker in Reihenfolge im Text.
    Gibt formatierten String zurück wenn ≥ 2 Marker gefunden, sonst None.
    """
    text_lower = text.lower()
    hits: list[tuple[int, int]] = []  # (start, end) im Originaltext

    for marker in markers:
        # Wortgrenze vor dem Marker, optional nachfolgendes Komma/Leerzeichen
        pat = r"(?<!\w)" + re.escape(marker) + r"(?!\w)"
        m = re.search(pat, text_lower, re.IGNORECASE)
        if m:
            hits.append((m.start(), m.end()))
        # Sobald eine Lücke in der Sequenz auftritt, aufhören
        # (z. B. "erstens … drittens" ohne "zweitens" → kein Match)
        elif hits:
            break

    if len(hits) < 2:
        return None

    # Präfix vor dem ersten Marker
    prefix = text[: hits[0][0]].strip()

    # Segmente zwischen den Markern extrahieren
    segments: list[str] = []
    for i, (_, end) in enumerate(hits):
        seg_end = hits[i + 1][0] if i + 1 < len(hits) else len(text)
        seg = text[end:seg_end].strip()
        seg = _LEADING_PUNCT.sub("", seg).strip()  # führendes "," entfernen
        seg = _capitalize(seg)
        if seg:
            segments.append(seg)

    if not segments:
        return None

    lines: list[str] = []
    if prefix:
        lines.append(prefix)
        lines.append("")  # Leerzeile zwischen Intro und Liste

    for i, seg in enumerate(segments):
        bullet = f"{i + 1}." if numbered else "-"
        lines.append(f"{bullet} {seg}")

    return "\n".join(lines)


def _capitalize(s: str) -> str:
    """Erstes Zeichen großschreiben, Rest unverändert."""
    return s[0].upper() + s[1:] if s else s
