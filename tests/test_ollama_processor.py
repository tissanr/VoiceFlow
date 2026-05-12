import json

from core.latency_trace import LatencyTrace
from core.ollama_processor import (
    OLLAMA_KEEP_ALIVE,
    OllamaProcessor,
    llm_skip_reason,
    should_skip_llm_processing,
)


def test_skip_llm_for_short_clean_sentence():
    assert should_skip_llm_processing("Hallo.", level="minimal") is True


def test_skip_llm_for_clean_minimal_sentence_up_to_eight_words():
    assert (
        should_skip_llm_processing(
            "Ich moechte einen Termin buchen.",
            level="minimal",
        )
        is True
    )


def test_do_not_extend_clean_skip_for_rewrite_levels():
    assert (
        should_skip_llm_processing(
            "Ich moechte einen Termin buchen.",
            level="soft",
        )
        is False
    )


def test_do_not_skip_llm_for_multiline_text():
    assert should_skip_llm_processing("Hallo.\nWelt.", level="minimal") is False


def test_do_not_skip_llm_for_uncertain_transcript():
    assert (
        should_skip_llm_processing(
            "Hallo.",
            level="minimal",
            avg_logprob=-0.8,
        )
        is False
    )


def test_do_not_skip_llm_for_longer_text():
    assert (
        should_skip_llm_processing(
            "Das ist ein deutlich laengerer Satz mit mehreren Fehlern.",
            level="minimal",
        )
        is False
    )


def test_skip_reason_is_traceable():
    assert (
        llm_skip_reason("Hallo.", level="minimal", avg_logprob=0.0)
        == "short_clean_output"
    )


def test_ollama_processor_marks_successful_use(monkeypatch):
    processor = OllamaProcessor(model="llama3")
    monkeypatch.setattr(
        "core.ollama_processor.get_enhancement_prompt",
        lambda *args, **kwargs: "prompt",
    )
    monkeypatch.setattr(processor, "_call_ollama", lambda *args, **kwargs: "Hallo.")

    assert processor.process("Hallo", level="minimal") == "Hallo."
    assert processor.last_status == "used"
    assert processor.last_error == ""


def test_ollama_processor_marks_failure(monkeypatch):
    processor = OllamaProcessor(model="llama3")
    monkeypatch.setattr(
        "core.ollama_processor.get_enhancement_prompt",
        lambda *args, **kwargs: "prompt",
    )

    def raise_error(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(processor, "_call_ollama", raise_error)

    assert processor.process("Hallo", level="minimal") == "Hallo"
    assert processor.last_status == "failed"
    assert "offline" in processor.last_error


def test_ollama_streaming_collects_tokens_and_metrics(monkeypatch):
    class FakeResponse:
        ok = True
        status_code = 200

        def iter_lines(self, decode_unicode=True):
            lines = [
                {"message": {"content": "Hallo"}, "done": False},
                {"message": {"content": " Welt."}, "done": False},
                {
                    "message": {"content": ""},
                    "done": True,
                    "prompt_eval_count": 42,
                    "prompt_eval_duration": 1000,
                    "eval_count": 3,
                    "eval_duration": 2000,
                    "load_duration": 0,
                    "total_duration": 3000,
                },
            ]
            for line in lines:
                yield json.dumps(line)

    class FakeSession:
        def __init__(self):
            self.payload = None

        def post(self, url, json=None, timeout=None, stream=False):
            self.payload = json
            assert stream is True
            return FakeResponse()

    processor = OllamaProcessor(model="llama3")
    processor._session = FakeSession()
    trace = LatencyTrace("testtrace")

    result = processor._call_ollama(
        "Prompt",
        "Hallo Welt",
        level="minimal",
        num_predict=24,
        trace=trace,
    )

    assert result == "Hallo Welt."
    assert processor._session.payload["stream"] is True
    assert processor._session.payload["keep_alive"] == OLLAMA_KEEP_ALIVE
    assert processor.last_metrics["prompt_eval_count"] == 42
    assert processor.last_metrics["eval_count"] == 3
    assert [event.name for event in trace.events] == [
        "llm_first_token",
        "llm_postprocessing_finished",
    ]
