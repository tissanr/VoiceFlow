"""Tests für core/post_processor.py"""

from core.post_processor import post_process


# ── Kein Muster erkannt → Originaltext zurück ────────────────────────────────


def test_plain_text_unverändert():
    text = "Das ist ein normaler Satz ohne Aufzählung."
    assert post_process(text) == text


def test_leerer_string():
    assert post_process("") == ""


def test_whitespace_only():
    assert post_process("   ") == ""


def test_keine_liste_erhaelt_fuehrenden_absatz():
    assert post_process("\n\nUnd wie ist das jetzt?") == "\n\nUnd wie ist das jetzt?"


# ── Deutsch nummeriert (erstens / zweitens / drittens) ───────────────────────


def test_deutsch_nummeriert_basis():
    text = "Erstens ist es schnell, zweitens ist es günstig."
    result = post_process(text)
    assert "1." in result
    assert "2." in result


def test_deutsch_nummeriert_drei():
    text = "erstens Qualität, zweitens Preis, drittens Lieferzeit"
    result = post_process(text)
    assert "1." in result
    assert "2." in result
    assert "3." in result


def test_deutsch_nummeriert_mit_intro():
    text = "Meine Gründe: erstens die Kosten, zweitens die Zeit."
    result = post_process(text)
    assert "Meine Gründe:" in result
    assert "1." in result
    assert "2." in result


def test_deutsch_nur_ein_marker_kein_format():
    # Nur "erstens" → kein Muster erkannt
    text = "Erstens ist es wichtig."
    assert post_process(text) == text


# ── Deutsch "zum einen / zum anderen" → Bullet-Liste ─────────────────────────


def test_zum_einen_zum_anderen():
    text = "zum einen Flexibilität, zum anderen Stabilität"
    result = post_process(text)
    assert "- " in result
    assert "1." not in result  # Bullet, nicht nummeriert


# ── Deutsch "Punkt eins / Punkt zwei" ────────────────────────────────────────


def test_punkt_eins_zwei():
    text = "Punkt eins: Einleitung. Punkt zwei: Hauptteil."
    result = post_process(text)
    assert "1." in result
    assert "2." in result


# ── Englisch -ly Form ─────────────────────────────────────────────────────────


def test_englisch_firstly_secondly():
    text = "Firstly, it's fast. Secondly, it's reliable."
    result = post_process(text)
    assert "1." in result
    assert "2." in result


def test_englisch_firstly_secondly_thirdly():
    text = "firstly speed, secondly cost, thirdly support"
    result = post_process(text)
    assert "1." in result
    assert "2." in result
    assert "3." in result


# ── Führendes Komma/Doppelpunkt wird entfernt ────────────────────────────────


def test_führendes_komma_entfernt():
    text = "erstens, schnell, zweitens, günstig"
    result = post_process(text)
    # Segmente dürfen nicht mit Komma anfangen
    for line in result.splitlines():
        if line.startswith("1.") or line.startswith("2."):
            assert not line[3:].startswith(",")


# ── Großschreibung des ersten Zeichens ───────────────────────────────────────


def test_segment_wird_großgeschrieben():
    text = "erstens schnell, zweitens günstig"
    result = post_process(text)
    lines = [l for l in result.splitlines() if l.startswith("1.")]
    assert lines[0][3].isupper()
