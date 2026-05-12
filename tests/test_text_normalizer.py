from core.text_normalizer import normalize_transcript_text, remove_filler_words


def test_spoken_punctuation_deutsch():
    text = "hallo komma welt punkt"
    assert normalize_transcript_text(text) == "hallo, welt."


def test_spoken_punctuation_english():
    text = "deploy now comma then verify period"
    assert normalize_transcript_text(text) == "deploy now, then verify."


def test_newline_command():
    text = "erste zeile neue zeile zweite zeile"
    assert normalize_transcript_text(text) == "erste zeile\nzweite zeile"


def test_leading_paragraph_command_is_preserved():
    text = "neuer absatz zweite zeile"
    assert normalize_transcript_text(text) == "\n\nzweite zeile"


def test_leading_space_is_preserved_as_single_separator():
    text = "  und wie ist das jetzt"
    assert normalize_transcript_text(text) == " und wie ist das jetzt"


def test_trailing_paragraph_command_is_preserved():
    text = "erste zeile neuer absatz"
    assert normalize_transcript_text(text) == "erste zeile\n\n"


def test_disable_spoken_punctuation():
    text = "hallo komma welt"
    assert normalize_transcript_text(text, enable_spoken_punctuation=False) == text


def test_whisper_exclamation_artifact_after_period_is_removed():
    text = "Beim Vorjahr im Vergleich.! Wenn wir aktuell den 29. Februar."
    assert (
        normalize_transcript_text(text)
        == "Beim Vorjahr im Vergleich. Wenn wir aktuell den 29. Februar."
    )


def test_isolated_exclamation_artifact_after_normalized_period_is_removed():
    text = "Beim Vorjahr im Vergleich. ! Wenn wir aktuell den 29. Februar."
    assert (
        normalize_transcript_text(text)
        == "Beim Vorjahr im Vergleich. Wenn wir aktuell den 29. Februar."
    )


def test_real_sentence_final_exclamation_is_preserved():
    assert normalize_transcript_text("Das ist wichtig! Bitte prüfen.") == (
        "Das ist wichtig! Bitte prüfen."
    )


def test_punkt_als_nomen_bleibt_erhalten():
    assert (
        normalize_transcript_text("Der erste Punkt auf der Agenda")
        == "Der erste Punkt auf der Agenda"
    )


def test_punkt_als_befehl_wird_ersetzt():
    assert normalize_transcript_text("Ich bin fertig Punkt") == "Ich bin fertig."


def test_komma_als_nomen_bleibt_erhalten():
    assert normalize_transcript_text("das Komma fehlt hier") == "das Komma fehlt hier"


def test_komma_als_befehl_wird_ersetzt():
    assert normalize_transcript_text("Äpfel Komma Birnen") == "Äpfel, Birnen"


def test_absatz_als_nomen_bleibt_erhalten():
    assert (
        normalize_transcript_text("im letzten Absatz steht das")
        == "im letzten Absatz steht das"
    )


def test_zum_punkt_kommen_bleibt_erhalten():
    assert (
        normalize_transcript_text("ich möchte zum Punkt kommen")
        == "ich möchte zum Punkt kommen"
    )


def test_zeilenumbruch_als_nomen_bleibt_erhalten():
    assert (
        normalize_transcript_text("nach dem Zeilenumbruch folgt")
        == "nach dem Zeilenumbruch folgt"
    )


def test_neue_zeile_als_nomen_bleibt_erhalten():
    assert (
        normalize_transcript_text("eine neue Zeile beginnen")
        == "eine neue Zeile beginnen"
    )


def test_absatz_befehl_nach_satzende():
    assert (
        normalize_transcript_text("das war Teil eins Absatz jetzt Teil zwei")
        == "das war Teil eins\n\njetzt Teil zwei"
    )


def test_remove_filler_words_keeps_core_text():
    assert remove_filler_words("ähm das ist quasi gut") == "das ist gut"


def test_remove_filler_words_cleans_punctuation_spacing():
    assert remove_filler_words("Das ist ähm, gut.") == "Das ist gut."
