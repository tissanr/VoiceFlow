from core.vocab_learner import VocabLearner


def test_vocab_needs_multiple_observations(tmp_path, monkeypatch):
    vocab_file = tmp_path / "vocab_cache.json"
    monkeypatch.setattr("core.vocab_learner.VOCAB_FILE", vocab_file)

    learner = VocabLearner()
    learner.learn("opener eye", "OpenAI")

    assert learner.get_corrections() == {}
    assert learner.get_vocabulary() == []

    learner.learn("opener eye", "OpenAI")

    assert learner.get_corrections() == {"opener eye": "OpenAI"}
    assert learner.get_vocabulary() == []
    assert learner.size() == 1

    learner.learn("opener eye", "OpenAI")

    assert learner.get_corrections() == {"opener eye": "OpenAI"}
    assert learner.get_vocabulary() == ["OpenAI"]
    assert learner.size() == 1


def test_vocab_loads_legacy_format(tmp_path, monkeypatch):
    vocab_file = tmp_path / "vocab_cache.json"
    vocab_file.write_text('{"opener eye": "OpenAI"}', encoding="utf-8")
    monkeypatch.setattr("core.vocab_learner.VOCAB_FILE", vocab_file)

    learner = VocabLearner()
    assert learner.get_corrections() == {}

    learner.learn("opener eye", "OpenAI")
    assert learner.get_corrections() == {"opener eye": "OpenAI"}
    assert learner.size() == 1
