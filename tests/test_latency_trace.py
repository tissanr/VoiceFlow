import json

from core.latency_trace import LatencyTrace


def test_latency_trace_records_events_and_compact_line():
    trace = LatencyTrace("abc123")
    trace.mark("recording_stopped", samples=16000)
    trace.mark("asr_first_partial", status="not_supported")

    data = trace.to_dict()

    assert data["trace_id"] == "abc123"
    assert data["events"][0]["name"] == "recording_stopped"
    assert data["events"][0]["data"]["samples"] == 16000
    assert "asr_first_partial" in trace.compact_line()


def test_latency_trace_writes_jsonl(tmp_path):
    trace = LatencyTrace("abc123")
    trace.mark("text_insert_finished", duration_ms=12.3)
    path = tmp_path / "perf.jsonl"

    trace.write_jsonl(path)

    line = path.read_text(encoding="utf-8").strip()
    payload = json.loads(line)
    assert payload["trace_id"] == "abc123"
    assert payload["events"][0]["data"]["duration_ms"] == 12.3
