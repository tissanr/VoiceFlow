"""
Lokale Whisper-Transkription via mlx-whisper (Apple Silicon / Neural Engine).
Das Modell wird beim ersten Aufruf automatisch von HuggingFace geladen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

# HuggingFace-Repos für jede Modellgröße
MODEL_REPOS: dict[str, str] = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large": "mlx-community/whisper-large-v3-mlx",
    "large-turbo": "mlx-community/whisper-large-v3-turbo",
}

LANGUAGE_CODES: dict[str, Optional[str]] = {
    "auto": None,
    "de": "de",
    "en": "en",
}

MIN_AUDIO_SECONDS = 0.8  # kürzere Aufnahmen ignorieren
NO_SPEECH_THRESHOLD = 0.35  # no_speech_prob über diesem Wert → kein Text (Filter)
MIN_INPUT_RMS = 0.0005  # nur echte Stille herausfiltern; Flüstern (~0.002) läuft durch
QUIET_RMS_THRESHOLD = 0.006  # unterhalb: strengere Sprach-Halluzinationsprüfung
QUIET_PROMPT_RMS_THRESHOLD = 0.006  # unterhalb kein Whisper-Vokabular-Prompt
QUIET_PROMPT_ECHO_LOGPROB_THRESHOLD = -0.45
QUIET_RETRY_RMS_THRESHOLD = 0.012
QUIET_RETRY_LOGPROB_THRESHOLD = -0.75
QUIET_LANGUAGE_RMS_THRESHOLD = 0.018
QUIET_LANGUAGE_LOGPROB_THRESHOLD = -0.50

# Erwartete Sprachen für DE/EN-Nutzung — falsch erkannte Sprache auf leiser Aufnahme ist Halluzination
_QUIET_EXPECTED_LANGUAGES = {"de", "en"}

_BASE_PROMPT = ""  # Kein generischer Prompt — verhindert Halluzinationen

# Rückwärtskompatibilität
INITIAL_PROMPT = _BASE_PROMPT


def build_initial_prompt(vocabulary: Optional[list[str]] = None) -> str:
    """
    Erstellt den Whisper initial_prompt aus gelernten Begriffen des VocabLearners.
    Kein generischer Basis-Prompt — Whisper halluziniert sonst dessen Inhalt
    wenn Audio unklar ist. Nur konkrete Eigennamen/Tech-Begriffe sind sicher.
    """
    if not vocabulary:
        return ""
    return ", ".join(vocabulary[:25])


_HALLUCINATION_BLACKLIST = [
    "vielen dank fürs zuschauen",
    "thanks for watching",
    "thank you.",
    "thank you",
    "untertitel im auftrag des zdf",
    "abonniert den kanal",
    "like und abonnieren",
    "untertitel von",
]

_QUIET_HALLUCINATION_PHRASES = [
    "vielen dank.",
    "vielen dank",
]

PROFILE_OPTIONS: tuple[str, ...] = ("fast", "balanced", "accurate")


@dataclass(slots=True)
class TranscriptionResult:
    text: str = ""
    raw_text: str = ""
    language: Optional[str] = None
    segments: list[dict] = field(default_factory=list)
    audio_seconds: float = 0.0
    processed_seconds: float = 0.0
    trimmed_seconds: float = 0.0
    input_rms: float = 0.0
    input_peak: float = 0.0
    processed_rms: float = 0.0
    processed_peak: float = 0.0
    avg_no_speech: float = 0.0
    avg_logprob: float = 0.0
    max_compression_ratio: float = 0.0
    retried: bool = False
    retry_reason: Optional[str] = None
    error: Optional[str] = None
    was_filtered: bool = False  # Text durch Halluzinations-/Blacklist-Filter geleert
    filter_reason: Optional[str] = None
    filter_action: Optional[str] = None  # kept | truncated | dropped

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


class WhisperTranscriber:
    def __init__(
        self,
        model_size: str = "small",
        language: str = "auto",
        vocabulary: Optional[list[str]] = None,
        profile: str = "balanced",
        debug_trace: bool = False,
    ) -> None:
        self._repo = MODEL_REPOS.get(model_size, MODEL_REPOS["small"])
        self._language = LANGUAGE_CODES.get(language)
        self._vocabulary = vocabulary or []
        self._profile = profile if profile in PROFILE_OPTIONS else "balanced"
        self._debug_trace = debug_trace

    # ---------------------------------------------------------------- public
    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16_000,
        trace=None,
    ) -> TranscriptionResult:
        """
        Transkribiert den Audio-Buffer und gibt den erkannten Text zurück.
        Gibt ein strukturiertes Ergebnis zurück; text="" signalisiert leeres Resultat.
        """
        original_seconds = len(audio) / sample_rate if sample_rate else 0.0
        input_rms, input_peak = self._audio_metrics(audio)
        if original_seconds < MIN_AUDIO_SECONDS:
            return TranscriptionResult(
                audio_seconds=original_seconds,
                input_rms=input_rms,
                input_peak=input_peak,
                error="too_short",
            )

        # Frühzeitige Energie-Prüfung — Whisper überspringen wenn kein Sprachsignal
        if 0 < input_rms < MIN_INPUT_RMS:
            print(
                f"[Transcriber] Kein Sprachsignal (rms={input_rms:.4f}) → Whisper übersprungen"
            )
            return TranscriptionResult(
                audio_seconds=original_seconds,
                input_rms=input_rms,
                input_peak=input_peak,
                error="no_speech_signal",
            )

        if trace:
            trace.mark(
                "audio_preprocessing_started",
                audio_seconds=round(original_seconds, 3),
                input_rms=round(input_rms, 5),
            )
        prepared_audio, trimmed_seconds = self._prepare_audio(
            audio,
            sample_rate,
            apply_pre_emphasis=False,
            trim_threshold=0.005,
            padding_ms=140,
        )
        if trace:
            trace.mark(
                "audio_preprocessing_finished",
                processed_seconds=round(len(prepared_audio) / sample_rate, 3),
                trimmed_seconds=round(trimmed_seconds, 3),
                pre_emphasis=False,
            )

        primary = self._transcribe_once(
            prepared_audio,
            sample_rate=sample_rate,
            original_seconds=original_seconds,
            trimmed_seconds=trimmed_seconds,
            input_rms=input_rms,
            input_peak=input_peak,
            trace=trace,
            attempt="primary",
        )
        primary = self._filter_result(primary)

        retry_reason = self._retry_reason(primary)
        if retry_reason:
            self._trace(f"[Transcriber] Retry-Grund: {retry_reason}")
            if trace:
                trace.mark(
                    "audio_preprocessing_started",
                    attempt="retry",
                    reason=retry_reason,
                )
            retry_audio, retry_trimmed = self._prepare_audio(
                audio,
                sample_rate,
                apply_pre_emphasis=True,
                trim_threshold=0.003,
                padding_ms=220,
            )
            if trace:
                trace.mark(
                    "audio_preprocessing_finished",
                    attempt="retry",
                    processed_seconds=round(len(retry_audio) / sample_rate, 3),
                    trimmed_seconds=round(retry_trimmed, 3),
                    pre_emphasis=True,
                )
            retried = self._transcribe_once(
                retry_audio,
                sample_rate=sample_rate,
                original_seconds=original_seconds,
                trimmed_seconds=retry_trimmed,
                input_rms=input_rms,
                input_peak=input_peak,
                temperature_retry=retry_reason
                in {"low_logprob", "high_compression_ratio"},
                trace=trace,
                attempt="retry",
            )
            retried.retried = True
            retried.retry_reason = retry_reason
            retried = self._filter_result(retried)

            if self._prefer_retry(primary, retried):
                return retried

            primary.retried = True
            primary.retry_reason = retry_reason

        return primary

    @staticmethod
    def _normalize(audio: np.ndarray, target_rms: float = 0.08) -> np.ndarray:
        """Sanfte Lautstärke-Normalisierung."""
        rms = float(np.sqrt(np.mean(audio**2)))
        if rms < 1e-6:
            return audio
        gain = min(target_rms / rms, 10.0)
        return audio * gain

    @staticmethod
    def _audio_metrics(audio: np.ndarray) -> tuple[float, float]:
        if len(audio) == 0:
            return 0.0, 0.0
        rms = float(np.sqrt(np.mean(audio**2)))
        peak = float(np.max(np.abs(audio)))
        return rms, peak

    @staticmethod
    def _trim_silence(
        audio: np.ndarray,
        sample_rate: int,
        threshold: float = 0.005,
        frame_ms: int = 20,
        padding_ms: int = 140,
    ) -> np.ndarray:
        """Entfernt stille Frames am Anfang und Ende mit Sicherheits-Padding."""
        frame_len = int(sample_rate * frame_ms / 1000)
        frames = [audio[i : i + frame_len] for i in range(0, len(audio), frame_len)]
        energies = [float(np.sqrt(np.mean(f**2))) for f in frames]

        # Erstes/letztes Frame über Schwellwert finden
        start = next((i for i, e in enumerate(energies) if e > threshold), 0)
        end = next((i for i, e in enumerate(reversed(energies)) if e > threshold), 0)
        padding_frames = max(1, int(round(padding_ms / frame_ms)))
        start = max(0, start - padding_frames)
        end_frame = min(len(frames), len(frames) - end + padding_frames)
        end_idx = end_frame * frame_len

        trimmed = audio[start * frame_len : end_idx]
        return trimmed if len(trimmed) > 0 else audio

    @staticmethod
    def _pre_emphasis(audio: np.ndarray, coeff: float = 0.97) -> np.ndarray:
        """Hebt Hochfrequenzen an — verbessert Konsonantenerkennung (t, s, k, p)."""
        if len(audio) < 2:
            return audio
        return np.append(audio[0], audio[1:] - coeff * audio[:-1])

    def warmup(self) -> bool:
        """
        Modell einmalig laden damit Metal-Shader kompiliert sind (Hintergrund-Thread).
        Gibt True zurück wenn erfolgreich, False bei Fehler (z.B. Modelldateien fehlen).
        """
        print("[Transcriber] Wärme Modell vor …")
        silent = np.zeros(16_000, dtype=np.float32)  # 1 Sek. Stille
        try:
            self.transcribe(silent)
            print("[Transcriber] Modell bereit.")
            return True
        except Exception as exc:
            print(f"[Transcriber] Warmup-Fehler: {exc}")
            return False

    def update_model(self, model_size: str) -> None:
        self._repo = MODEL_REPOS.get(model_size, MODEL_REPOS["small"])

    def update_language(self, language: str) -> None:
        self._language = LANGUAGE_CODES.get(language)

    def update_vocabulary(self, vocabulary: list[str]) -> None:
        """Aktualisiert die Vokabular-Liste für den initial_prompt."""
        self._vocabulary = vocabulary

    def update_profile(self, profile: str) -> None:
        self._profile = profile if profile in PROFILE_OPTIONS else "balanced"

    def update_debug_trace(self, enabled: bool) -> None:
        self._debug_trace = enabled

    def _prepare_audio(
        self,
        audio: np.ndarray,
        sample_rate: int,
        *,
        apply_pre_emphasis: bool,
        trim_threshold: float,
        padding_ms: int,
    ) -> tuple[np.ndarray, float]:
        prepared = self._normalize(audio)
        prepared = self._trim_silence(
            prepared,
            sample_rate,
            threshold=trim_threshold,
            padding_ms=padding_ms,
        )
        if apply_pre_emphasis:
            prepared = self._pre_emphasis(prepared)
        trimmed_seconds = max(0.0, (len(audio) - len(prepared)) / sample_rate)
        return prepared, trimmed_seconds

    def _transcribe_once(
        self,
        audio: np.ndarray,
        *,
        sample_rate: int,
        original_seconds: float,
        trimmed_seconds: float,
        input_rms: float,
        input_peak: float,
        temperature_retry: bool = False,
        trace=None,
        attempt: str = "primary",
    ) -> TranscriptionResult:
        processed_rms, processed_peak = self._audio_metrics(audio)
        if len(audio) / sample_rate < 0.1:
            return TranscriptionResult(
                audio_seconds=original_seconds,
                processed_seconds=len(audio) / sample_rate,
                trimmed_seconds=trimmed_seconds,
                input_rms=input_rms,
                input_peak=input_peak,
                processed_rms=processed_rms,
                processed_peak=processed_peak,
                error="empty_after_trim",
            )

        import mlx_whisper  # lazy import – spart Startzeit

        include_initial_prompt = input_rms >= QUIET_PROMPT_RMS_THRESHOLD
        kwargs = self._build_decode_kwargs(
            temperature_retry=temperature_retry,
            include_initial_prompt=include_initial_prompt,
        )
        if trace:
            trace.mark(
                "asr_started",
                attempt=attempt,
                repo=self._repo,
                profile=self._profile,
                language=self._language or "auto",
                temperature=kwargs.get("temperature"),
                initial_prompt_enabled=bool(kwargs.get("initial_prompt")),
            )
            trace.mark("asr_first_partial", attempt=attempt, status="not_supported")
        result = mlx_whisper.transcribe(audio, **kwargs)
        if trace:
            trace.mark("asr_finished", attempt=attempt)
        return self._summarize_result(
            result,
            audio_seconds=original_seconds,
            processed_seconds=len(audio) / sample_rate,
            trimmed_seconds=trimmed_seconds,
            input_rms=input_rms,
            input_peak=input_peak,
            processed_rms=processed_rms,
            processed_peak=processed_peak,
        )

    def _build_decode_kwargs(
        self,
        *,
        temperature_retry: bool = False,
        include_initial_prompt: bool = True,
    ) -> dict:
        kwargs: dict = {
            "path_or_hf_repo": self._repo,
            "verbose": False,
            "temperature": 0.0,
            "condition_on_previous_text": False,
            "compression_ratio_threshold": 2.0,
            "logprob_threshold": -1.0,
            "no_speech_threshold": 0.75,
            "initial_prompt": (
                build_initial_prompt(self._vocabulary) if include_initial_prompt else ""
            ),
        }
        if self._language:
            kwargs["language"] = self._language
        if self._profile == "accurate":
            # Beam search ist im eingesetzten mlx-whisper Build nicht verfügbar.
            # Wir bleiben daher bei kompatiblen Greedy/Fallback-Temperaturen.
            kwargs["temperature"] = (0.0, 0.2, 0.4)
            kwargs["condition_on_previous_text"] = True
        elif self._profile == "fast":
            kwargs["compression_ratio_threshold"] = 2.2
        # Temperature-Retry für balanced: weichere Wahrscheinlichkeitsverteilung gibt
        # seltenen aber phonetisch korrekten Wörtern (z.B. "halluziniert") eine Chance
        # gegenüber häufigeren aber falschen Substituten (z.B. "emulsioniert").
        # condition_on_previous_text bleibt False — verhindert Halluzinationen.
        if temperature_retry and self._profile == "balanced":
            kwargs["temperature"] = (0.0, 0.2)
        return kwargs

    def _summarize_result(
        self,
        result: dict,
        *,
        audio_seconds: float,
        processed_seconds: float,
        trimmed_seconds: float,
        input_rms: float,
        input_peak: float,
        processed_rms: float,
        processed_peak: float,
    ) -> TranscriptionResult:
        segments = result.get("segments", []) or []
        avg_no_speech = 0.0
        avg_logprob = 0.0
        max_compression_ratio = 0.0
        if segments:
            avg_no_speech = sum(s.get("no_speech_prob", 0.0) for s in segments) / len(
                segments
            )
            avg_logprob = sum(s.get("avg_logprob", 0.0) for s in segments) / len(
                segments
            )
            max_compression_ratio = max(
                s.get("compression_ratio", 0.0) for s in segments
            )
        summary = TranscriptionResult(
            text=result.get("text", "").strip(),
            raw_text=result.get("text", "").strip(),
            language=result.get("language"),
            segments=segments,
            audio_seconds=audio_seconds,
            processed_seconds=processed_seconds,
            trimmed_seconds=trimmed_seconds,
            input_rms=input_rms,
            input_peak=input_peak,
            processed_rms=processed_rms,
            processed_peak=processed_peak,
            avg_no_speech=avg_no_speech,
            avg_logprob=avg_logprob,
            max_compression_ratio=max_compression_ratio,
        )
        self._trace(
            "[Transcriber] result "
            f"lang={summary.language} text={summary.text!r} "
            f"audio={summary.audio_seconds:.2f}s "
            f"processed={summary.processed_seconds:.2f}s "
            f"trimmed={summary.trimmed_seconds:.2f}s "
            f"rms_in={summary.input_rms:.4f} peak_in={summary.input_peak:.3f} "
            f"rms_proc={summary.processed_rms:.4f} peak_proc={summary.processed_peak:.3f} "
            f"avg_logprob={summary.avg_logprob:.2f} "
            f"avg_no_speech={summary.avg_no_speech:.2f} "
            f"max_cr={summary.max_compression_ratio:.2f}"
        )
        return summary

    @staticmethod
    def _mark_filter(
        result: TranscriptionResult,
        *,
        action: str,
        reason: str,
        text: Optional[str] = None,
    ) -> TranscriptionResult:
        if not result.raw_text:
            result.raw_text = result.text
        result.filter_action = action
        result.filter_reason = reason
        if text is not None:
            result.text = text
        if action == "dropped":
            result.was_filtered = True
        return result

    @staticmethod
    def _has_repetition_loop(text: str, max_repeat: int = 4) -> bool:
        """
        Erkennt Whisper-Halluzinationen durch Wiederholungen.
        Prüft zwei Muster:
        1. Zeichen-Wiederholung (ギギギギ, LMLMLM) via Regex
        2. Wort-Ngram-Wiederholung via Häufigkeitszählung
        """
        # Zeichenmuster: Sequenz von 1–6 Zeichen, die ≥8-mal wiederholt wird
        if re.search(r"(.{1,6})\1{8,}", text):
            return True
        # Einzelwort-Repetition: selbes Wort (≥4 Zeichen) 3+ mal hintereinander
        if re.search(r"\b(\w{4,})\b(?:\W+\1\b){2,}", text, re.IGNORECASE):
            return True
        words = text.lower().split()
        if len(words) < 8:
            return False
        for n in (2, 3):
            ngrams = [tuple(words[i : i + n]) for i in range(len(words) - n + 1)]
            if not ngrams:
                continue
            counts = {}
            for ng in ngrams:
                counts[ng] = counts.get(ng, 0) + 1
            if max(counts.values()) > max_repeat:
                return True
        return False

    @staticmethod
    def _truncate_repetitions(text: str) -> Optional[str]:
        """
        Versucht, den sauberen Präfix vor Whisper-Wiederholungen zu extrahieren.
        Gibt None zurück wenn kein sinnvoller Präfix gefunden werden kann.
        """
        # Einzelwort-Repetition: finde die erste Stelle wo dasselbe Wort wiederholt wird
        m = re.search(r"\b(\w{4,})\b(?=\W+\1\b)", text, re.IGNORECASE)
        if m:
            clean = text[: m.end()].strip().rstrip(",;")
            if len(clean.split()) >= 3:
                return clean

        # Ngram-Wiederholung: finde zweite Vorkommen des häufigsten Ngrams
        words_lower = text.lower().split()
        if len(words_lower) < 8:
            return None
        original_words = text.split()
        for n in (2, 3):
            ngrams = [
                tuple(words_lower[i : i + n]) for i in range(len(words_lower) - n + 1)
            ]
            counts: dict = {}
            for ng in ngrams:
                counts[ng] = counts.get(ng, 0) + 1
            if not counts or max(counts.values()) <= 4:
                continue
            most_repeated = max(counts, key=lambda k: counts[k])
            first_pos = None
            for i, ng in enumerate(ngrams):
                if ng == most_repeated:
                    if first_pos is None:
                        first_pos = i
                    else:
                        clean_words = original_words[:i]
                        if len(clean_words) >= 3:
                            return " ".join(clean_words).rstrip(",;").strip()
                        return None
        return None

    @staticmethod
    def _looks_like_open_fragment(text: str) -> bool:
        """
        True wenn ein gekürzter Prefix wahrscheinlich syntaktisch offen ist.
        In diesem Fall ist Einfügen riskanter als Verwerfen: das LLM könnte
        fehlenden Inhalt ergänzen und damit eine falsche Aussage erzeugen.
        """
        stripped = text.strip()
        if not stripped:
            return True
        if stripped.endswith((".", "!", "?", ":", ";", ")", "]", '"', "'")):
            return False

        words = re.findall(r"[\w-]+", stripped, flags=re.UNICODE)
        if not words:
            return True
        last = words[-1].lower()
        open_end_words = {
            "an",
            "auf",
            "aus",
            "bei",
            "bis",
            "da",
            "das",
            "dem",
            "den",
            "der",
            "des",
            "die",
            "ein",
            "eine",
            "einem",
            "einen",
            "einer",
            "eines",
            "fact",
            "fakt",
            "für",
            "in",
            "mit",
            "nach",
            "ohne",
            "the",
            "to",
            "und",
            "von",
            "vor",
            "zu",
            "zur",
        }
        technical_open_terms = {
            "action",
            "actions",
            "analytics",
            "data",
            "foundation",
            "model",
            "planning",
            "sac",
            "story",
        }
        return last in open_end_words or last in technical_open_terms

    def _filter_result(self, result: TranscriptionResult) -> TranscriptionResult:
        text = result.text.strip()
        if not result.raw_text:
            result.raw_text = text
        if not text:
            result.text = ""
            return result

        # Zu wenig Eingangsenergie → Whisper halluziniert auf Stille/Rauschen
        if 0 < result.input_rms < MIN_INPUT_RMS:
            print(
                f"[Transcriber] Kein Sprachsignal (rms={result.input_rms:.4f}) → ignoriert: {text!r}"
            )
            return self._mark_filter(
                result, action="dropped", reason="no_speech_signal", text=""
            )

        # Leise Aufnahme + weiterhin sehr niedrige Konfidenz nach Retry ist
        # typischerweise Whisper-Halluzination. Vor dem Retry lassen wir solche
        # Resultate stehen, damit _retry_reason() Pre-emphasis versuchen kann.
        if (
            result.retried
            and result.input_rms < QUIET_RETRY_RMS_THRESHOLD
            and result.avg_logprob < QUIET_RETRY_LOGPROB_THRESHOLD
        ):
            print(
                f"[Transcriber] Leise Aufnahme + niedrige Konfidenz → ignoriert: {text!r}"
            )
            return self._mark_filter(
                result, action="dropped", reason="quiet_low_confidence", text=""
            )

        # Leise Aufnahme (Flüstern) + falsch erkannte Sprache → Halluzination.
        # Die App ist auf DE/EN ausgelegt; Auto-Language-Ausreißer wie "ru → 2-3-0"
        # treten bei leisen/unklaren Aufnahmen auch knapp oberhalb des Flüsterbereichs auf.
        if (
            result.input_rms < QUIET_LANGUAGE_RMS_THRESHOLD
            and result.language is not None
            and result.language not in _QUIET_EXPECTED_LANGUAGES
            and (
                result.input_rms < QUIET_RMS_THRESHOLD
                or result.avg_logprob < QUIET_LANGUAGE_LOGPROB_THRESHOLD
            )
        ):
            print(
                f"[Transcriber] Leise Aufnahme + unerwartete Sprache ({result.language}) → ignoriert: {text!r}"
            )
            return self._mark_filter(
                result, action="dropped", reason="quiet_unexpected_language", text=""
            )

        if result.avg_no_speech > NO_SPEECH_THRESHOLD and result.avg_logprob <= -0.2:
            print(
                f"[Transcriber] Stille erkannt (no_speech_prob={result.avg_no_speech:.2f}) → ignoriert"
            )
            return self._mark_filter(
                result, action="dropped", reason="no_speech_prob", text=""
            )

        text_lower = text.lower()
        if any(phrase in text_lower for phrase in _HALLUCINATION_BLACKLIST):
            print(f"[Transcriber] Blacklist-Treffer → ignoriert: {text!r}")
            return self._mark_filter(
                result, action="dropped", reason="hallucination_blacklist", text=""
            )

        if result.input_rms < QUIET_RMS_THRESHOLD and any(
            text_lower == phrase for phrase in _QUIET_HALLUCINATION_PHRASES
        ):
            print(f"[Transcriber] Leise Halluzinationsphrase → ignoriert: {text!r}")
            return self._mark_filter(
                result, action="dropped", reason="quiet_hallucination_phrase", text=""
            )

        if self._is_prompt_echo_hallucination(result):
            print(
                f"[Transcriber] Leises Prompt-Echo aus Vokabular → ignoriert: {text!r}"
            )
            return self._mark_filter(
                result, action="dropped", reason="prompt_echo", text=""
            )

        if text and not re.sub(r"[^\w]", "", text, flags=re.UNICODE):
            print(f"[Transcriber] Nur Satzzeichen erkannt → ignoriert: {text!r}")
            return self._mark_filter(
                result, action="dropped", reason="punctuation_only", text=""
            )

        if self._has_repetition_loop(text):
            clean = self._truncate_repetitions(text)
            if clean:
                if self._looks_like_open_fragment(clean):
                    print(
                        "[Transcriber] Wiederholung erkannt, Prefix wirkt offen "
                        f"→ ignoriert: before={text[:80]!r}… clean={clean[:80]!r}"
                    )
                    return self._mark_filter(
                        result,
                        action="dropped",
                        reason="repetition_open_fragment",
                        text="",
                    )
                print(
                    "[Transcriber] Wiederholung erkannt → gekürzt "
                    f"von {text[:80]!r}… auf {clean[:80]!r}"
                )
                return self._mark_filter(
                    result, action="truncated", reason="repetition_loop", text=clean
                )
            print(
                f"[Transcriber] Wiederholungs-Halluzination erkannt → ignoriert: {text[:80]!r}…"
            )
            return self._mark_filter(
                result, action="dropped", reason="repetition_loop", text=""
            )

        # Non-Latin Script: für DE/EN-App immer Halluzination (z.B. ん, ステッシュッ, ギリギリ)
        alpha_chars = [c for c in text if c.isalpha()]
        if alpha_chars:
            latin_count = sum(1 for c in alpha_chars if ord(c) < 256)
            if latin_count / len(alpha_chars) < 0.5:
                print(f"[Transcriber] Non-Latin Script → ignoriert: {text[:40]!r}")
                return self._mark_filter(
                    result, action="dropped", reason="non_latin_script", text=""
                )

        # Extrem niedriger logprob mit kurzem Text → sichere Halluzination, kein Retry sinnvoll
        if result.avg_logprob < -1.1 and len(text.split()) <= 3:
            print(
                f"[Transcriber] Sehr niedriger logprob ({result.avg_logprob:.2f}) bei kurzem Text → ignoriert: {text!r}"
            )
            return self._mark_filter(
                result, action="dropped", reason="short_low_logprob", text=""
            )

        result.text = text
        if result.filter_action is None:
            result.filter_action = "kept"
        return result

    @staticmethod
    def _normalize_prompt_term(text: str) -> str:
        return " ".join(
            re.findall(r"[a-zA-ZäöüÄÖÜß0-9]+", text.lower(), flags=re.UNICODE)
        )

    def _is_prompt_echo_hallucination(self, result: TranscriptionResult) -> bool:
        if not self._vocabulary:
            return False
        if result.input_rms >= QUIET_PROMPT_RMS_THRESHOLD:
            return False
        if result.avg_logprob > QUIET_PROMPT_ECHO_LOGPROB_THRESHOLD:
            return False
        if len(result.text.split()) > 3:
            return False

        text_key = self._normalize_prompt_term(result.text)
        if not text_key:
            return False
        prompt_terms = {
            self._normalize_prompt_term(term)
            for term in self._vocabulary
            if self._normalize_prompt_term(term)
        }
        return text_key in prompt_terms

    def _retry_reason(self, result: TranscriptionResult) -> Optional[str]:
        # Kein Retry wenn Text durch Halluzinations-Filter geleert wurde —
        # das Audio enthält kein Sprachsignal, ein zweiter Versuch würde dasselbe produzieren.
        if result.was_filtered:
            return None
        if result.error in {"empty_after_trim", "no_speech_signal"}:
            return None
        if result.is_empty:
            return "empty_text"
        if result.avg_logprob and result.avg_logprob < -0.60:
            return "low_logprob"
        if result.max_compression_ratio > 2.4:
            return "high_compression_ratio"
        return None

    @staticmethod
    def _prefer_retry(
        primary: TranscriptionResult, retried: TranscriptionResult
    ) -> bool:
        if primary.is_empty and not retried.is_empty:
            return True
        if retried.is_empty:
            return False
        if retried.avg_logprob > primary.avg_logprob + 0.15:
            return True
        if (
            retried.text
            and len(retried.text) > len(primary.text)
            and retried.avg_logprob >= primary.avg_logprob
        ):
            return True
        return False

    def _trace(self, message: str) -> None:
        if self._debug_trace:
            print(message)
