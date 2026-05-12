"""Ollama Post-Processor for local dictation cleanup."""

import json
import time
from typing import Optional

import requests

from core.prompts import get_enhancement_prompt
from core.llm_post_processor import _validate_output

OLLAMA_TIMEOUT_S = 18  # Sekunden bis Timeout bei /api/chat (read timeout)
OLLAMA_CONNECT_TIMEOUT_S = 1.0  # Sekunden bis Timeout bei Verbindungsaufbau
OLLAMA_WARMUP_TIMEOUT_S = 8
OLLAMA_KEEP_ALIVE = "30m"  # Modell im RAM halten (erhöht von 10m)
OLLAMA_NUM_CTX = 768  # System-Prompt ~300 Tokens + 2-3 Sätze Input/Output ≈ 400 Tokens — 768 ist sicher
OLLAMA_WARM_LOAD_WARNING_NS = 250_000_000
SHORT_CLEAN_SKIP_WORDS = 3
MINIMAL_CLEAN_SKIP_WORDS = 8


def should_skip_llm_processing(
    text: str,
    *,
    level: str,
    avg_logprob: float = 0.0,
) -> bool:
    """
    Überspringt Ollama nur bei sehr kurzen, bereits sauberen Outputs.
    """
    stripped = text.strip()
    if not stripped or level == "none":
        return True
    words = stripped.split()
    max_words = MINIMAL_CLEAN_SKIP_WORDS if level == "minimal" else SHORT_CLEAN_SKIP_WORDS
    if len(words) > max_words:
        return False
    if "\n" in stripped:
        return False
    if not stripped.endswith((".", "!", "?")):
        return False
    if "  " in stripped:
        return False
    if avg_logprob and avg_logprob < -0.55:
        return False
    return True


def llm_skip_reason(
    text: str,
    *,
    level: str,
    avg_logprob: float = 0.0,
) -> str | None:
    """Returns a traceable reason when the local LLM can be skipped."""
    stripped = text.strip()
    if not stripped or level == "none":
        return "enhancement_disabled_or_empty"
    words = stripped.split()
    max_words = MINIMAL_CLEAN_SKIP_WORDS if level == "minimal" else SHORT_CLEAN_SKIP_WORDS
    if len(words) > max_words:
        return None
    if "\n" in stripped:
        return None
    if not stripped.endswith((".", "!", "?")):
        return None
    if "  " in stripped:
        return None
    if avg_logprob and avg_logprob < -0.55:
        return None
    return "short_clean_output"


def is_ollama_reachable(base_url: str) -> bool:
    """Prüft ob Ollama unter base_url erreichbar ist."""
    try:
        r = requests.get(
            f"{base_url.rstrip('/')}/api/version",
            timeout=OLLAMA_CONNECT_TIMEOUT_S,
        )
        return r.ok
    except Exception:
        return False


def list_ollama_models(base_url: str) -> list[str]:
    """
    Gibt eine sortierte Liste verfügbarer Ollama-Modellnamen zurück.
    Gibt [] zurück wenn Ollama nicht erreichbar ist.
    """
    try:
        r = requests.get(
            f"{base_url.rstrip('/')}/api/tags",
            timeout=OLLAMA_CONNECT_TIMEOUT_S,
        )
        if not r.ok:
            return []
        data = r.json()
        models = [m["name"] for m in data.get("models", [])]
        return sorted(models)
    except Exception:
        return []


class OllamaProcessor:
    def __init__(
        self, base_url: str = "http://localhost:11434", model: str = ""
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._session = requests.Session()
        self._warmed_model = ""
        self.last_status = "idle"
        self.last_error = ""
        self.last_metrics: dict = {}

    # ---------------------------------------------------------------- public

    def process(
        self,
        text: str,
        capitalize: Optional[bool] = None,
        vocabulary: Optional[list[str]] = None,
        level: str = "minimal",
        style: str = "standard",
        trace=None,
    ) -> str:
        """
        Poliert den Text via Ollama. Gibt Original zurück bei Fehler.

        level  : "minimal" | "soft" | "medium" | "high"
        style  : "standard" | "developer"
        """
        if not text.strip():
            self.last_status = "empty"
            self.last_error = ""
            self.last_metrics = {}
            return text
        if not self.model:
            self.last_status = "disabled"
            self.last_error = ""
            self.last_metrics = {}
            print("[OllamaProcessor] Kein Modell konfiguriert → Original behalten")
            return text
        try:
            prompt_t0 = time.perf_counter()
            system_prompt = get_enhancement_prompt(style, level, capitalize, vocabulary)
            num_predict = self._num_predict(len(text.split()), level)
            if trace:
                trace.mark(
                    "postprocessing_prompt_built",
                    duration_ms=round((time.perf_counter() - prompt_t0) * 1000, 2),
                    prompt_chars=len(system_prompt),
                    prompt_words=len(system_prompt.split()),
                    input_words=len(text.split()),
                    vocabulary_count=len(vocabulary or []),
                    num_ctx=OLLAMA_NUM_CTX,
                    num_predict=num_predict,
                )
                trace.mark(
                    "llm_postprocessing_started",
                    runtime="ollama",
                    model=self.model,
                    base_url=self.base_url,
                    warmed=self._warmed_model == self.model,
                    keep_alive=OLLAMA_KEEP_ALIVE,
                )
            result = self._call_ollama(
                system_prompt,
                text,
                level=level,
                num_predict=num_predict,
                trace=trace,
            )
            self.last_status = "used"
            self.last_error = ""
            return _validate_output(text, result, level=level)
        except Exception as exc:
            self.last_status = "failed"
            self.last_error = str(exc)
            self.last_metrics = {}
            if trace:
                if not any(event.name == "llm_first_token" for event in trace.events):
                    trace.mark("llm_first_token", status="not_received")
                trace.mark("llm_postprocessing_finished", status="failed", error=str(exc))
            print(f"[OllamaProcessor] Fehler (Fallback auf Original): {exc}")
            return text

    def update_config(self, base_url: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.last_status = "idle"
        self.last_error = ""
        self.last_metrics = {}
        if self._warmed_model != model:
            self._warmed_model = ""

    def warmup(self) -> bool:
        """
        Lädt das konfigurierte Modell leichtgewichtig in Ollama vor.
        Blockiert den Hauptpfad nicht; Fehler werden nur geloggt.
        """
        if not self.model:
            return False
        if self._warmed_model == self.model:
            return True
        try:
            payload = {
                "model": self.model,
                "stream": False,
                "keep_alive": OLLAMA_KEEP_ALIVE,
                "options": {
                    "temperature": 0,
                    "num_predict": 1,
                    "num_ctx": OLLAMA_NUM_CTX,
                },
                "messages": [{"role": "user", "content": "ok"}],
            }
            r = self._session.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=(OLLAMA_CONNECT_TIMEOUT_S, OLLAMA_WARMUP_TIMEOUT_S),
            )
            if not r.ok:
                raise RuntimeError(f"Ollama antwortete mit HTTP {r.status_code}")
            self._warmed_model = self.model
            print(f"[OllamaProcessor] Warmup bereit: {self.model}")
            return True
        except Exception as exc:
            print(f"[OllamaProcessor] Warmup-Fehler: {exc}")
            return False

    # ---------------------------------------------------------------- internal

    @staticmethod
    def _num_predict(input_words: int, level: str) -> int:
        """
        Level-abhängiges Token-Limit für die Ollama-Generierung.

        minimal : Korrektur only → Output ≈ Input-Länge, kleiner Puffer
        soft    : Füllwörter entfernt → max. 30% mehr
        medium  : Moderates Umschreiben → max. 80% mehr
        high    : Vollständige Politur → max. 2× Input
        """
        if level == "minimal":
            return min(max(24, input_words + 8), input_words + 32)
        if level == "soft":
            return max(50, int(input_words * 1.3))
        if level == "medium":
            return max(60, int(input_words * 1.8))
        return max(80, input_words * 2)  # high

    def _call_ollama(
        self,
        system_prompt: str,
        user_text: str,
        level: str = "minimal",
        num_predict: Optional[int] = None,
        trace=None,
    ) -> str:
        if num_predict is None:
            num_predict = self._num_predict(len(user_text.split()), level)
        payload = {
            "model": self.model,
            "stream": True,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {
                "temperature": 0,
                "repeat_penalty": 1.15,  # verhindert Repetitions-Loops bei greedy decoding
                "repeat_last_n": 64,  # Fenster für Wiederholungs-Erkennung
                "num_predict": num_predict,
                "num_ctx": OLLAMA_NUM_CTX,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
        }
        r = self._session.post(
            f"{self.base_url}/api/chat",
            json=payload,
            timeout=(OLLAMA_CONNECT_TIMEOUT_S, OLLAMA_TIMEOUT_S),
            stream=True,
        )
        if not r.ok:
            raise RuntimeError(f"Ollama antwortete mit HTTP {r.status_code}")
        chunks: list[str] = []
        final_payload: dict = {}
        first_token_seen = False
        for raw_line in r.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            try:
                data = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            token = data.get("message", {}).get("content", "")
            if token:
                if not first_token_seen:
                    first_token_seen = True
                    if trace:
                        trace.mark("llm_first_token")
                chunks.append(token)
            if data.get("done"):
                final_payload = data
                break

        content = "".join(chunks).strip()
        if not content:
            raise RuntimeError("Ollama lieferte leeren Content")
        self.last_metrics = {
            "model": self.model,
            "base_url": self.base_url,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "num_ctx": OLLAMA_NUM_CTX,
            "num_predict": num_predict,
            "prompt_chars": len(system_prompt),
            "prompt_words": len(system_prompt.split()),
            "input_words": len(user_text.split()),
            "prompt_eval_count": final_payload.get("prompt_eval_count"),
            "prompt_eval_duration": final_payload.get("prompt_eval_duration"),
            "eval_count": final_payload.get("eval_count"),
            "eval_duration": final_payload.get("eval_duration"),
            "load_duration": final_payload.get("load_duration"),
            "total_duration": final_payload.get("total_duration"),
            "warm_load_warning": (
                (final_payload.get("load_duration") or 0) > OLLAMA_WARM_LOAD_WARNING_NS
            ),
        }
        if trace:
            trace.mark("llm_postprocessing_finished", status="used", **self.last_metrics)
        if self.last_metrics["warm_load_warning"]:
            print(
                "[OllamaProcessor] Warnung: load_duration hoch "
                f"({self.last_metrics['load_duration']}ns) - Modell evtl. nicht warm"
            )
        return content
