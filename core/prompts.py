"""Prompt builder for local dictation cleanup."""

from typing import Optional

ENHANCEMENT_LEVELS = ["minimal", "soft", "medium", "high"]
ENHANCEMENT_STYLES = ["standard", "developer"]

# ── Basis-Regeln — immer angewendet ──────────────────────────────────────────

_BASE_RULES = (
    "Bearbeite rohes Diktat. Gib nur den finalen Text zurück, ohne Kommentar, "
    "ohne Anführungszeichen. Sprache beibehalten. Keine Fakten ergänzen."
)

# ── Stil-Anweisungen — setzen den Kontext/Tonfall ────────────────────────────

_STYLE_INSTRUCTIONS: dict[str, str] = {
    "standard": "",
    "developer": (
        "Tech-Begriffe, APIs, Modellnamen und Code-/Developer-Wörter unverändert korrekt halten."
    ),
}

# ── Level-Anweisungen — skalieren von minimal bis vollständig ────────────────

_LEVEL_INSTRUCTIONS: dict[str, str] = {
    "minimal": " ".join(
        [
            "Korrigiere nur Satzzeichen, Groß-/Kleinschreibung und offensichtliche ASR-Fehler.",
            "Bedeutung, Wortwahl und Reihenfolge beibehalten.",
            "Keine Wörter hinzufügen oder entfernen.",
        ]
    ),
    "soft": " ".join(
        [
            "LEVEL: Leichtes Polishing.",
            "Satzzeichen, Groß-/Kleinschreibung und Grammatik korrigieren.",
            "Offensichtliche Füllwörter entfernen (äh, ähm, quasi, halt, sozusagen, irgendwie, also).",
            "Leicht für Klarheit verbessern, aber die natürliche Stimme und Wortwahl des Sprechers bewahren.",
            "Wenn der Sprecher sich korrigiert, die finale Version behalten "
            "— der Fehlstart kann weggelassen werden.",
        ]
    ),
    "medium": " ".join(
        [
            "LEVEL: Moderates Umschreiben.",
            "Umständliche Formulierungen in klare, prägnante Prosa umstrukturieren. "
            "Verbalen Ballast und Füllwörter entfernen.",
            "Wenn der Sprecher sich korrigiert ('mach X... eigentlich Y'), "
            "zur finalen Absicht auflösen.",
            "Für Lesbarkeit umformulieren, dabei die Bedeutung vollständig bewahren.",
        ]
    ),
    "high": " ".join(
        [
            "LEVEL: Vollständige Politur.",
            "In klare, professionelle Sprache umschreiben. Wortwahl straffen, Struktur verbessern.",
            "Wenn der Sprecher sich korrigiert oder zurückrudert, "
            "zur finalen Absicht auflösen — der Output soll so klingen als hätte "
            "er es von Anfang an perfekt formuliert.",
            "Fragmente bei Bedarf für Klarheit zu vollständigen Gedanken erweitern.",
        ]
    ),
}

# ── Öffentliche API ───────────────────────────────────────────────────────────


def get_enhancement_prompt(
    style: str,
    level: str,
    capitalize: Optional[bool] = None,
    vocabulary: Optional[list[str]] = None,
) -> str:
    """
    Erstellt den vollständigen System-Prompt: BASE + STYLE + LEVEL + Kontext-Hinweise.

    capitalize=True  → Satzanfang, erstes Wort großschreiben
    capitalize=False → Satz läuft weiter, erstes Wort kleinschreiben
    capitalize=None  → Kontext unbekannt, Großschreibung nicht anfassen
    vocabulary       → bekannte Eigennamen/Tech-Begriffe aus VocabLearner (max. 25)
    """
    style_instr = _STYLE_INSTRUCTIONS.get(style, _STYLE_INSTRUCTIONS["standard"])
    level_instr = _LEVEL_INSTRUCTIONS.get(level, _LEVEL_INSTRUCTIONS["minimal"])

    parts = [_BASE_RULES, level_instr]
    if style_instr:
        parts.append(style_instr)

    if capitalize is True:
        parts.append(
            "POSITION: Satzanfang - erstes Wort großschreiben, außer es ist schon korrekt."
        )
    elif capitalize is False:
        parts.append(
            "POSITION: Laufender Satz - erstes Wort klein lassen, außer Nomen/Eigenname."
        )
    else:
        parts.append("POSITION: Kontext unbekannt - erstes Wort wie im Input lassen.")

    if vocabulary:
        terms = ", ".join(vocabulary[:12])
        parts.append(f"BEGRIFFE korrekt schreiben: {terms}")

    return "\n".join(parts)
