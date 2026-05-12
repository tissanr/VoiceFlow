from core.text_spacing import (
    apply_leading_space,
    clean_line_boundary_spacing,
    needs_leading_space,
)


def test_needs_leading_space_between_words():
    assert needs_leading_space("vorheriges Wort", "neuer Text") is True


def test_does_not_add_space_after_paragraph_break():
    assert needs_leading_space("vorheriger Absatz\n\n", "neuer Text") is False


def test_does_not_add_space_before_spoken_paragraph_break():
    assert needs_leading_space("vorheriges Wort", "\n\nneuer Text") is False


def test_does_not_add_space_at_empty_context():
    assert needs_leading_space("", "neuer Text") is False


def test_apply_leading_space_adds_separator_between_words():
    assert apply_leading_space("vorheriges Wort", "neuer Text") == " neuer Text"


def test_apply_leading_space_does_not_duplicate_existing_separator():
    assert apply_leading_space("vorheriges Wort", " neuer Text") == " neuer Text"


def test_apply_leading_space_collapses_multiple_existing_separators():
    assert apply_leading_space("vorheriges Wort", "   neuer Text") == " neuer Text"


def test_apply_leading_space_keeps_newline_prefix():
    assert apply_leading_space("vorheriges Wort", "\n\nneuer Text") == "\n\nneuer Text"


def test_clean_line_boundary_spacing_removes_indent_after_newline():
    assert (
        clean_line_boundary_spacing("erste Zeile\n Und weiter")
        == "erste Zeile\nUnd weiter"
    )


def test_clean_line_boundary_spacing_preserves_paragraph_break():
    assert (
        clean_line_boundary_spacing("erste Zeile \n \n Und weiter")
        == "erste Zeile\n\nUnd weiter"
    )


def test_strips_whisper_space_when_cursor_after_space():
    assert apply_leading_space("Satz. ", " Neuer Satz") == "Neuer Satz"


def test_strips_whisper_space_when_cursor_after_newline():
    assert apply_leading_space("Zeile.\n", " Neuer Text") == "Neuer Text"


def test_strips_whisper_space_when_no_context():
    assert apply_leading_space(None, " neuer Text") == "neuer Text"


def test_strips_whisper_space_when_empty_context():
    assert apply_leading_space("", " neuer Text") == "neuer Text"
