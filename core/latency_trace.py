"""Lightweight per-request latency tracing for the dictation pipeline."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TRACE_FILE = Path.home() / ".voiceflow" / "perf_trace.jsonl"


@dataclass(slots=True)
class TraceEvent:
    name: str
    t_ms: float
    data: dict[str, Any] = field(default_factory=dict)


class LatencyTrace:
    def __init__(self, trace_id: str | None = None) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex[:10]
        self._start = time.perf_counter()
        self.events: list[TraceEvent] = []

    def mark(self, name: str, **data: Any) -> None:
        self.events.append(
            TraceEvent(
                name=name,
                t_ms=(time.perf_counter() - self._start) * 1000,
                data={k: v for k, v in data.items() if v is not None},
            )
        )

    def finish(self, **data: Any) -> None:
        self.mark("trace_finished", **data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "total_ms": round((time.perf_counter() - self._start) * 1000, 2),
            "events": [
                {
                    "name": event.name,
                    "t_ms": round(event.t_ms, 2),
                    "data": event.data,
                }
                for event in self.events
            ],
        }

    def compact_line(self) -> str:
        parts = [f"id={self.trace_id}"]
        previous = 0.0
        for event in self.events:
            delta = event.t_ms - previous
            previous = event.t_ms
            fields = " ".join(f"{k}={v}" for k, v in event.data.items())
            suffix = f" {fields}" if fields else ""
            parts.append(f"{event.name}=+{delta:.0f}ms@{event.t_ms:.0f}ms{suffix}")
        return "[PerfTrace] " + " | ".join(parts)

    def write_jsonl(self, path: Path = TRACE_FILE) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(self.to_dict(), ensure_ascii=False) + "\n")
        except Exception as exc:
            print(f"[PerfTrace] write failed: {exc}")
