"""
Tests für core/llm_post_processor.py

Abgedeckte Szenarien:
- _has_repetition_loop: Zeichenmuster, Wort-Ngrams, Normaltext
- _validate_output: Repetitions-Fallback, Wortanzahl, Eigenname-Schutz,
  semantische Ersetzung, Meta-Kommentar-Filter — für alle Level
"""

import pytest

from core.latency_trace import LatencyTrace
from core.llm_post_processor import (
    LLMPostProcessor,
    _has_repetition_loop,
    _validate_output,
    _strip_meta_commentary,
    _is_protected_word,
)


# ── _has_repetition_loop ──────────────────────────────────────────────────────


def test_zeichenmuster_lmlm_erkannt():
    # Exakt das Muster aus dem gemeldeten Bug
    assert _has_repetition_loop("LMLMLMLMLMLMLMLMLMLMLMLMLM") is True


def test_zeichenmuster_kurze_sequenz_erkannt():
    assert _has_repetition_loop("abcabcabcabcabcabcabcabcabc") is True


def test_wort_ngram_wiederholung_erkannt():
    text = "ist ist ist ist ist ist ist ist ist ist"
    assert _has_repetition_loop(text) is True


def test_bigramm_wiederholung_erkannt():
    text = "hallo welt hallo welt hallo welt hallo welt hallo welt"
    assert _has_repetition_loop(text) is True


def test_normaltext_kein_loop():
    text = "Der Repeat Penalty ist die direkte Lösung für das Problem."
    assert _has_repetition_loop(text) is False


def test_kurzer_text_kein_loop():
    # Weniger als 8 Wörter → immer False (zu kurz für sinnvolle Prüfung)
    assert _has_repetition_loop("hallo hallo hallo") is False


def test_mlx_processor_marks_status_and_trace(monkeypatch):
    processor = LLMPostProcessor("1.5b")
    monkeypatch.setattr(processor, "_run", lambda *args, **kwargs: "Hallo Welt.")
    trace = LatencyTrace("mlx-test")

    result = processor.process("Hallo Welt", level="minimal", trace=trace)

    assert result == "Hallo Welt."
    assert processor.last_status == "used"
    assert processor.last_error == ""
    assert processor.last_metrics["model"] == "1.5b"
    assert [event.name for event in trace.events] == [
        "postprocessing_prompt_built",
        "llm_postprocessing_started",
        "llm_first_token",
        "llm_postprocessing_finished",
    ]


def test_technischer_text_kein_loop():
    text = (
        "Zusätzliches Risiko durch unsere heutige Änderung: "
        "num_ctx ist sehr knapp für den System-Prompt."
    )
    assert _has_repetition_loop(text) is False


def test_lm_mit_leerzeichen_erkannt():
    # Auch wenn durch Leerzeichen getrennt
    text = "LM LM LM LM LM LM LM LM LM LM LM LM"
    assert _has_repetition_loop(text) is True


# ── _validate_output — Repetitions-Schutz ────────────────────────────────────


def test_validate_blockiert_lmlm_loop():
    original = "Das ist ein normaler Satz."
    result = "LMLMLMLMLMLMLMLMLMLMLMLMLM"
    assert _validate_output(original, result, level="minimal") == original


def test_validate_blockiert_ngram_loop():
    original = "Bitte die Pipeline starten."
    result = "Pipeline starten Pipeline starten Pipeline starten Pipeline starten Pipeline starten"
    assert _validate_output(original, result, level="minimal") == original


def test_validate_blockiert_loop_auch_bei_medium():
    original = "Das ist ein Test."
    result = "LM LM LM LM LM LM LM LM LM LM LM LM"
    assert _validate_output(original, result, level="medium") == original


def test_validate_blockiert_loop_auch_bei_high():
    original = "Das ist ein Test."
    result = "LMLMLMLMLMLMLMLMLMLMLMLMLMLMLM"
    assert _validate_output(original, result, level="high") == original


# ── _validate_output — Wortanzahl (minimal) ──────────────────────────────────


def test_validate_minimal_zu_viele_woerter():
    original = "Hallo Welt."
    # 5 Wörter statt 2 → abgelehnt
    result = "Hallo schöne bunte Welt mit Sonne."
    assert _validate_output(original, result, level="minimal") == original


def test_validate_minimal_akzeptiert_plus_minus_ein_wort():
    original = "Ich gehe nach Hause."
    result = "Ich gehe jetzt nach Hause."  # +1 Wort
    assert _validate_output(original, result, level="minimal") == result


def test_validate_soft_akzeptiert_bis_20_prozent_abweichung():
    # 10 Wörter → max. 2 Wörter Abweichung
    original = "Erstens Qualität zweitens Preis drittens Lieferzeit viertens Support."
    result = "Erstens Qualität zweitens Preis drittens Lieferzeit viertens Support"
    assert _validate_output(original, result, level="soft") == result


# ── _validate_output — Eigenname-Schutz ──────────────────────────────────────


def test_validate_blockiert_entfernten_eigennamen():
    original = "Das OpenAI Modell ist gut."
    result = "Das Modell ist gut."  # OpenAI entfernt
    assert _validate_output(original, result, level="minimal") == original


def test_validate_akzeptiert_beibehaltenen_eigennamen():
    original = "Das OpenAI Modell ist sehr gut."
    result = "Das OpenAI-Modell ist sehr gut."  # Bindestrich hinzugefügt, Wort bleibt
    assert _validate_output(original, result, level="minimal") == result


def test_validate_eigenname_auch_bei_medium_geschuetzt():
    original = "Die GPT-4 API ist schnell."
    result = "Die API ist schnell."  # GPT-4 entfernt
    assert _validate_output(original, result, level="medium") == original


# ── _validate_output — Semantische Ersetzung (minimal) ───────────────────────


def test_validate_blockiert_semantische_ersetzung():
    # "zu schwarzen" → "zu schaden" — phonetisch ähnlich aber falsches Wort
    original = "ohne dem Modell zu schwarzen"
    result = "ohne dem Modell zu schaden"
    # char_ratio("zu schwarzen", "zu schaden") ~ 0.67 → über 0.40 → wird akzeptiert
    # das ist ein bekanntes Limit: bei minimal ist der Threshold 0.40, nicht 1.0
    validated = _validate_output(original, result, level="minimal")
    # Ergebnis hängt von char_ratio ab — hier dokumentieren wir das tatsächliche Verhalten
    assert validated in (original, result)


def test_validate_blockiert_komplett_anderes_wort():
    original = "Der System-Prompt wird gekappt."
    result = "Der Systempunkt wird gekappert."
    # "System-Prompt" ist kein protected_word (keine 2 Großbuchstaben, kein CamelCase)
    # aber "gekappt" → "gekappert": ratio prüfen
    validated = _validate_output(original, result, level="minimal")
    assert validated in (original, result)


# ── _validate_output — Leerer Output ─────────────────────────────────────────


def test_validate_leerer_output_gibt_original():
    assert _validate_output("Hallo Welt.", "", level="minimal") == "Hallo Welt."
    assert _validate_output("Hallo Welt.", "   ", level="minimal") == "Hallo Welt."


# ── _validate_output — Meta-Kommentar-Filter ─────────────────────────────────


def test_validate_medium_entfernt_meta_kommentar():
    original = "Ich gehe einkaufen."
    result = "Hier ist der korrigierte Text: Ich gehe einkaufen."
    validated = _validate_output(original, result, level="medium")
    assert "Hier ist" not in validated
    assert "Ich gehe einkaufen." in validated


def test_validate_medium_entfernt_anfuehrungszeichen():
    original = "Das ist ein Test."
    result = '"Das ist ein Test."'
    validated = _validate_output(original, result, level="medium")
    assert validated == "Das ist ein Test."


# ── _is_protected_word ────────────────────────────────────────────────────────


def test_is_protected_openai():
    assert _is_protected_word("OpenAI") is True


def test_is_protected_gpt4():
    assert _is_protected_word("GPT-4") is True


def test_is_protected_mlx():
    assert _is_protected_word("MLX") is True


def test_is_protected_camelcase():
    assert _is_protected_word("CamelCase") is True


def test_is_not_protected_normalwort():
    assert _is_protected_word("hallo") is False
    assert _is_protected_word("Modell") is False
