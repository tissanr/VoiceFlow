"""Abstandsregeln fuer Textinjektion am Cursor."""

import re
from typing import Optional

_SPACE_AROUND_NEWLINE = re.compile(r"[ \t\u00A0]*\n[ \t\u00A0]*")
_HSPACE = frozenset({" ", "\t", "\u00A0"})


def needs_leading_space(cursor_context: Optional[str], text: str) -> bool:
    """True wenn neues Diktat direkt an ein bestehendes Wort anschliesst."""
    return bool(
        cursor_context
        and text
        and not cursor_context[-1].isspace()
        and not text[0].isspace()
    )


def apply_leading_space(cursor_context: Optional[str], text: str) -> str:
    """Fuegt am Wortanschluss genau ein Trenn-Leerzeichen ein.
    Entfernt fuehrendes Whisper-Leerzeichen wenn Cursor nach Whitespace steht oder kein Kontext vorliegt."""
    if not text:
        return text

    if not cursor_context or cursor_context[-1].isspace():
        # Kein Kontext oder Cursor nach Whitespace: kein Leerzeichen einfuegen,
        # aber fuehrendes horizontales Leerzeichen aus Text entfernen (Whisper-Artefakt)
        if text[0] in _HSPACE:
            stripped = text.lstrip(" \t\u00A0")
            return stripped if stripped else text
        return text

    # Cursor nach Nicht-Whitespace: ein Trenn-Leerzeichen voranstellen
    if text[0] in _HSPACE:
        return " " + text.lstrip(" \t\u00A0")
    if text[0].isspace():  # z.B. \n -> kein Space vor Zeilenumbruch
        return text
    return " " + text


def clean_line_boundary_spacing(text: str) -> str:
    """Entfernt horizontale Einrueckungen direkt um Zeilenumbrueche."""
    return _SPACE_AROUND_NEWLINE.sub("\n", text)
