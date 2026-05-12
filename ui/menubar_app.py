"""
Menubar-App (rumps).
"""

from collections import deque
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

import rumps  # type: ignore

from core.audio_recorder import AudioRecorder, list_input_devices
from core.hotkey_manager import HotkeyManager
from core.model_downloader import download_model
from core.model_manager import is_model_cached
from core.cursor_context import (
    get_context_before_cursor,
    get_frontmost_app_name,
    get_frontmost_bundle_id,
    should_capitalize,
)
from core.ollama_processor import (
    OllamaProcessor,
    llm_skip_reason,
    list_ollama_models,
    should_skip_llm_processing,
)
from core.llm_post_processor import LLMPostProcessor, LLM_MODEL_SIZES
from core.post_processor import count_formatted_list_items, post_process
from core.latency_trace import LatencyTrace
from core.text_normalizer import normalize_transcript_text, remove_filler_words
from core.text_spacing import apply_leading_space, clean_line_boundary_spacing
from core.text_delivery import deliver_text
from core.transcriber import PROFILE_OPTIONS, WhisperTranscriber, MODEL_REPOS
from core.vocab_learner import VocabLearner, apply_learned_corrections
from core.word_logger import WordLogger
from settings.app_settings import (
    AppSettings,
    LLM_RUNTIMES,
    MODEL_SIZES,
    TEXT_OUTPUT_MODES,
)
from ui.history_window import HistoryWindow
from ui.overlay import RecordingOverlay

# ── Icon ─────────────────────────────────────────────────────────────────────
_ICON_FILE = Path.home() / "VoiceFlow" / "resources" / "icon.png"
ICON_IMAGE = str(_ICON_FILE) if _ICON_FILE.exists() else "🎙"

SOUND_START = "Bottle"
SOUND_STOP = "Pop"

APP_PATH = str(Path.home() / "Applications" / "VoiceFlow.app")


# ── Login-Item Helpers ────────────────────────────────────────────────────────
def _login_item_exists() -> bool:
    script = 'tell application "System Events" to get name of every login item'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return "VoiceFlow" in r.stdout


def _add_login_item() -> None:
    script = (
        f'tell application "System Events" to make login item at end '
        f'with properties {{name: "VoiceFlow", path: "{APP_PATH}", hidden: false}}'
    )
    subprocess.run(["osascript", "-e", script], capture_output=True)


def _remove_login_item() -> None:
    script = 'tell application "System Events" to delete login item "VoiceFlow"'
    subprocess.run(["osascript", "-e", script], capture_output=True)


# ── App ───────────────────────────────────────────────────────────────────────
class VoiceFlowApp(rumps.App):
    def __init__(self) -> None:
        super().__init__("🎙", quit_button=None)
        if _ICON_FILE.exists():
            self.icon = ICON_IMAGE
            self.template = True

        self.settings = AppSettings.load()
        self.recorder = AudioRecorder()
        self.recorder.set_device(self.settings.microphone)
        self.word_logger = WordLogger()
        self.overlay = RecordingOverlay()
        self.history_win = HistoryWindow()
        self.vocab_learner = VocabLearner()
        self.transcriber = WhisperTranscriber(
            model_size=self.settings.model_size,
            language=self.settings.language,
            vocabulary=self.vocab_learner.get_vocabulary(),
            profile=self.settings.transcription_profile,
            debug_trace=self.settings.debug_trace_enabled,
        )
        self.ollama_processor = OllamaProcessor(
            base_url=self.settings.ollama_base_url,
            model=self.settings.ollama_model,
        )
        self.mlx_processor = LLMPostProcessor(self.settings.mlx_model_size)
        # States: idle | recording | stopping | processing | downloading | initializing
        self._state = "idle"
        self._lock = threading.Lock()
        self._cursor_context: Optional[str] = None  # vor Aufnahme gelesen
        self._frontmost_bundle: Optional[str] = None  # Bundle-ID bei Hotkey-Druck
        self._frontmost_app_name: Optional[str] = None  # App-Name bei Hotkey-Druck
        self._rec_start_time: Optional[float] = None  # für wpm-Berechnung
        self._latency_history: deque[float] = deque(maxlen=20)
        self._ollama_warm = False
        self._mlx_warm = False

        self.hotkey_mgr = HotkeyManager(
            on_start=self._begin_recording,
            on_stop=self._trigger_stop,
        )

        # Statistik-Items (nicht klickbar)
        self._item_today = rumps.MenuItem("Heute:   –")
        self._item_week = rumps.MenuItem("7 Tage:  –")
        self._item_total = rumps.MenuItem("Gesamt:  –")
        for item in (self._item_today, self._item_week, self._item_total):
            item.set_callback(None)

        # Modell-Untermenü
        self._model_items = {}
        model_menu = rumps.MenuItem("Modell")
        for size in MODEL_SIZES:
            item = rumps.MenuItem(size, callback=self._make_model_callback(size))
            if size == self.settings.model_size:
                item.title = "✓ " + size
            self._model_items[size] = item
            model_menu.add(item)

        # Sprache-Untermenü
        lang_names = {"auto": "Automatisch", "de": "Deutsch", "en": "English"}
        self._lang_items = {}
        lang_menu = rumps.MenuItem("Sprache")
        for code, name in lang_names.items():
            item = rumps.MenuItem(name, callback=self._make_lang_callback(code))
            if code == self.settings.language:
                item.title = "✓ " + name
            self._lang_items[code] = item
            lang_menu.add(item)

        profile_labels = {
            "fast": "Fast",
            "balanced": "Balanced",
            "accurate": "Accurate",
        }
        self._profile_items = {}
        profile_menu = rumps.MenuItem("Transkriptionsprofil")
        for profile in PROFILE_OPTIONS:
            label = profile_labels[profile]
            item = rumps.MenuItem(label, callback=self._make_profile_callback(profile))
            if profile == self.settings.transcription_profile:
                item.title = "✓ " + label
            self._profile_items[profile] = item
            profile_menu.add(item)

        self._item_sound = rumps.MenuItem(
            self._sound_label(), callback=self.toggle_sound
        )
        self._item_login = rumps.MenuItem(
            self._login_label(), callback=self.toggle_login
        )
        self._item_debug_trace = rumps.MenuItem(
            self._debug_trace_label(), callback=self.toggle_debug_trace
        )

        output_mode_labels = {
            "typing": "Text tippen (ohne Zwischenablage)",
            "paste": "Text einfügen",
        }
        self._text_output_mode_items = {}
        text_output_menu = rumps.MenuItem("Textausgabe")
        for mode in TEXT_OUTPUT_MODES:
            label = output_mode_labels[mode]
            item = rumps.MenuItem(
                label, callback=self._make_text_output_mode_callback(mode)
            )
            item.title = (
                "✓ " if mode == self.settings.text_output_mode else "  "
            ) + label
            self._text_output_mode_items[mode] = item
            text_output_menu.add(item)

        # Enhancement-Level Untermenü
        level_labels = {
            "none": "Aus – reiner Whisper-Output",
            "minimal": "Minimal – nur Korrekturen",
            "soft": "Soft – leichtes Polishing",
            "medium": "Medium – moderates Umschreiben",
            "high": "High – vollständige Politur",
        }
        self._enhancement_level_items = {}
        enhancement_level_menu = rumps.MenuItem("Enhancement-Level")
        for lvl, label in level_labels.items():
            item = rumps.MenuItem(
                label, callback=self._make_enhancement_level_callback(lvl)
            )
            if lvl == self.settings.enhancement_level:
                item.title = "✓ " + label
            self._enhancement_level_items[lvl] = item
            enhancement_level_menu.add(item)
        self._enhancement_level_menu = enhancement_level_menu

        # Enhancement-Stil Untermenü
        style_labels = {
            "standard": "Standard – Alltag & Nachrichten",
            "developer": "Developer – Tech & Engineering",
        }
        self._enhancement_style_items = {}
        enhancement_style_menu = rumps.MenuItem("Enhancement-Stil")
        for sty, label in style_labels.items():
            item = rumps.MenuItem(
                label, callback=self._make_enhancement_style_callback(sty)
            )
            if sty == self.settings.enhancement_style:
                item.title = "✓ " + label
            self._enhancement_style_items[sty] = item
            enhancement_style_menu.add(item)
        self._enhancement_style_menu = enhancement_style_menu

        runtime_labels = {
            "ollama": "Ollama",
            "mlx": "MLX-LM",
        }
        self._llm_runtime_items = {}
        llm_runtime_menu = rumps.MenuItem("LLM-Runtime")
        for runtime in LLM_RUNTIMES:
            label = runtime_labels[runtime]
            item = rumps.MenuItem(
                label, callback=self._make_llm_runtime_callback(runtime)
            )
            item.title = (
                "✓ " if runtime == self.settings.llm_runtime else "  "
            ) + label
            self._llm_runtime_items[runtime] = item
            llm_runtime_menu.add(item)
        self._llm_runtime_menu = llm_runtime_menu

        mlx_model_labels = {
            "1.5b": "Qwen 1.5B (schnell)",
            "3b": "Qwen 3B",
            "phi-4-mini": "Phi-4 Mini",
        }
        self._mlx_model_items = {}
        mlx_model_menu = rumps.MenuItem("MLX-Modell")
        for size in LLM_MODEL_SIZES:
            label = mlx_model_labels.get(size, size)
            item = rumps.MenuItem(label, callback=self._make_mlx_model_callback(size))
            item.title = (
                "✓ " if size == self.settings.mlx_model_size else "  "
            ) + label
            self._mlx_model_items[size] = item
            mlx_model_menu.add(item)
        self._mlx_model_menu = mlx_model_menu

        # Ollama-Modell Untermenü (dynamisch befüllt)
        self._ollama_model_items = {}
        self._ollama_model_menu = rumps.MenuItem("Ollama-Modell")
        self._item_ollama_refresh = rumps.MenuItem(
            "↻  Modelle laden", callback=self._refresh_ollama_models
        )
        self._ollama_model_menu.add(self._item_ollama_refresh)
        threading.Thread(target=self._load_ollama_models_bg, daemon=True).start()

        # Mikrofon-Untermenü
        self._mic_items = {}
        mic_menu = rumps.MenuItem("Mikrofon")
        # System-Standard als erste Option
        default_item = rumps.MenuItem(
            "System-Standard", callback=self._make_mic_callback("")
        )
        default_item.title = (
            "✓ " if self.settings.microphone == "" else "  "
        ) + "System-Standard"
        self._mic_items[""] = default_item
        mic_menu.add(default_item)
        mic_menu.add(None)
        for dev in list_input_devices():
            name = dev["name"]
            item = rumps.MenuItem(name, callback=self._make_mic_callback(name))
            item.title = ("✓ " if name == self.settings.microphone else "  ") + name
            self._mic_items[name] = item
            mic_menu.add(item)

        self.menu = [
            rumps.MenuItem("Verlauf", callback=self._open_history),
            None,
            rumps.MenuItem("VoiceFlow"),
            None,
            self._item_today,
            self._item_week,
            self._item_total,
            rumps.MenuItem("Statistik zurücksetzen", callback=self._reset_stats),
            None,
            model_menu,
            lang_menu,
            profile_menu,
            mic_menu,
            text_output_menu,
            None,
            self._enhancement_level_menu,
            self._enhancement_style_menu,
            self._llm_runtime_menu,
            self._mlx_model_menu,
            self._ollama_model_menu,
            None,
            self._item_sound,
            self._item_debug_trace,
            self._item_login,
            None,
            rumps.MenuItem("Beenden", callback=self._quit),
        ]

        self.hotkey_mgr.start()

        threading.Thread(target=self._refresh_stats, daemon=True).start()
        threading.Thread(target=self._startup_warmup, daemon=True).start()

    # ──────────────────────────────────────────────── Startup

    def _startup_warmup(self) -> None:
        """Beim Start: Whisper (und ggf. LLM) laden mit Overlay-Feedback."""
        repo = MODEL_REPOS.get(self.settings.model_size, "")
        if not is_model_cached(repo):
            self._download_model(
                self.settings.model_size, after_download=self._warmup_current
            )
        else:
            self._warmup_current()

    def _warmup_current(self) -> None:
        """Modell ins RAM laden (Initialisierungs-Phase)."""
        with self._lock:
            self._state = "initializing"
        self.overlay.show_initializing(self.settings.model_size)
        success = self.transcriber.warmup()
        if not success:
            # Modelldateien fehlen oder sind unvollständig → Download neu starten
            print(
                f"[VoiceFlow] Warmup fehlgeschlagen für {self.settings.model_size}"
                " – Download wird neu gestartet."
            )
            with self._lock:
                self._state = "idle"
            self._download_model(
                self.settings.model_size, after_download=self._warmup_current
            )
            return
        # LLM-Warmup inline — "bereit" erscheint erst wenn die aktive Runtime warm ist
        if self.settings.enhancement_level != "none" and self.settings.llm_runtime == "mlx":
            self.overlay.update_spinner_text("MLX lädt …")
            self._warmup_mlx_bg()
        elif (
            self.settings.enhancement_level != "none"
            and self.settings.llm_runtime == "ollama"
            and self.settings.ollama_model
        ):
            self.overlay.update_spinner_text("LLM lädt …")
            self._warmup_ollama_bg()
        self.overlay.show_ready()
        with self._lock:
            self._state = "idle"

    # ──────────────────────────────────────────────── Download

    def _download_model(self, size: str, after_download=None) -> None:
        """Download starten, Overlay anzeigen, Hotkey sperren."""
        repo = MODEL_REPOS.get(size, "")
        if not repo:
            return

        with self._lock:
            self._state = "downloading"

        def on_progress(dl_bytes, total_bytes, eta_s):
            pct = (dl_bytes / total_bytes * 100) if total_bytes > 0 else 0
            self.overlay.show_downloading(size, pct, dl_bytes, total_bytes, eta_s)

        def on_done():
            print(f"[VoiceFlow] Modell {size} heruntergeladen.")
            if after_download:
                after_download()
            else:
                self.overlay.show_ready()
                with self._lock:
                    self._state = "idle"

        def on_error(exc):
            print(f"[VoiceFlow] Download-Fehler: {exc}")
            self.overlay.hide()
            with self._lock:
                self._state = "idle"

        download_model(repo, on_progress, on_done, on_error)

    # ──────────────────────────────────────────────── PTT

    def _trigger_stop(self) -> None:
        with self._lock:
            if self._state != "recording":
                print(f"[VoiceFlow] Stop ignoriert: state={self._state}")
                return
            self._state = "stopping"
        threading.Thread(target=self._stop_and_transcribe, daemon=True).start()

    def _begin_recording(self) -> None:
        with self._lock:
            if self._state != "idle":
                print(f"[VoiceFlow] Start ignoriert: state={self._state}")
                return
            self._state = "recording"

        start_t0 = time.perf_counter()
        try:
            started = self.recorder.start()
        except Exception as exc:
            started = False
            self.recorder.last_error = f"start_exception:{exc}"
            print(f"[AudioRecorder] Start-Exception: {exc}")
        if not started:
            print(f"[VoiceFlow] Aufnahme-Start fehlgeschlagen: {self.recorder.last_error}")
            self.overlay.hide()
            with self._lock:
                self._state = "idle"
            return
        self._rec_start_time = time.time()
        print(
            "[VoiceFlow] Aufnahme aktiv: "
            f"backend={self.recorder.backend} "
            f"start_ms={(time.perf_counter() - start_t0) * 1000:.1f}"
        )

        # Kontext VOR dem Overlay lesen — danach hat das Overlay den Fokus.
        # Wichtig: Audio läuft hier bereits, damit AX- oder Sound-Latenz keine
        # erste Silbe verschluckt.
        context_t0 = time.perf_counter()
        self._frontmost_bundle = get_frontmost_bundle_id()
        self._frontmost_app_name = get_frontmost_app_name()
        self._cursor_context = get_context_before_cursor()
        print(
            "[VoiceFlow] Cursor-Kontext erfasst: "
            f"context_ms={(time.perf_counter() - context_t0) * 1000:.1f}"
        )
        self._sound(SOUND_START)
        self.overlay.show_recording(get_rms=self.recorder.get_rms)

    def _stop_and_transcribe(self) -> None:
        trace = LatencyTrace()
        pipeline_start = time.perf_counter()
        timings: dict[str, float] = {}
        duration_s = (
            (time.time() - self._rec_start_time) if self._rec_start_time else None
        )
        stop_t0 = time.perf_counter()
        rec_diag_before = self.recorder.diagnostics()
        print(
            "[AudioRecorder] Stop angefordert: "
            f"backend={rec_diag_before['backend']} "
            f"chunks={rec_diag_before['chunks']} "
            f"samples={rec_diag_before['samples']} "
            f"since_callback={rec_diag_before['seconds_since_callback']}"
        )
        audio = self.recorder.stop()
        rec_diag_after = self.recorder.diagnostics()
        timings["record_stop"] = time.perf_counter() - stop_t0
        if len(audio) == 0 and self.recorder.last_error:
            trace.mark("recording_failed", error=self.recorder.last_error)
            print(f"[VoiceFlow] Aufnahme fehlgeschlagen: {self.recorder.last_error}")
        trace.mark(
            "recording_stopped",
            duration_ms=round(timings["record_stop"] * 1000, 2),
            samples=len(audio),
            backend=self.recorder.backend,
            chunks=rec_diag_before["chunks"],
            recorder_samples=rec_diag_before["samples"],
            seconds_since_callback=rec_diag_before["seconds_since_callback"],
            callback_status=rec_diag_after["callback_status"],
        )
        self._sound(SOUND_STOP)

        with self._lock:
            self._state = "processing"
        self.overlay.show_processing()

        try:
            transcribe_t0 = time.perf_counter()
            transcription = self.transcriber.transcribe(audio, trace=trace)
            timings["transcribe"] = time.perf_counter() - transcribe_t0
            text_raw = transcription.text
            self._log_stt_diagnostics(transcription)
            if transcription.raw_text and transcription.raw_text != text_raw:
                print(
                    "[WhisperASRRaw] "
                    f"lang={transcription.language or 'unknown'} "
                    f"logprob={transcription.avg_logprob:.2f} "
                    f"no_speech={transcription.avg_no_speech:.2f} "
                    f"retried={transcription.retried} "
                    f"filter={transcription.filter_action or '-'}:"
                    f"{transcription.filter_reason or '-'} "
                    f"→ {transcription.raw_text!r}"
                )
            if text_raw:
                print(
                    "[WhisperRaw] "
                    f"lang={transcription.language or 'unknown'} "
                    f"logprob={transcription.avg_logprob:.2f} "
                    f"no_speech={transcription.avg_no_speech:.2f} "
                    f"retried={transcription.retried} "
                    f"filter={transcription.filter_action or '-'}:"
                    f"{transcription.filter_reason or '-'} "
                    f"→ {text_raw!r}"
                )
                capitalize = should_capitalize(self._cursor_context)
                print(f"[Capitalize] context={self._cursor_context!r} → {capitalize}")

                # Gelernte Korrekturen immer anwenden (auch ohne LLM)
                normalize_t0 = time.perf_counter()
                text = apply_learned_corrections(
                    text_raw, self.vocab_learner.get_corrections()
                )
                if text != text_raw:
                    print(f"[VocabCache] → {text!r}")

                text_normalized = normalize_transcript_text(
                    text,
                    enable_spoken_punctuation=self.settings.spoken_punctuation_enabled,
                )
                if text_normalized != text:
                    print(f"[Normalize] → {text_normalized!r}")
                text = text_normalized

                if self.settings.enhancement_level in ("soft", "medium", "high"):
                    text_without_fillers = remove_filler_words(text)
                    if text_without_fillers != text:
                        print(f"[FillerWords] → {text_without_fillers!r}")
                    text = text_without_fillers

                text_pre_llm = post_process(text)
                pre_llm_list_items = count_formatted_list_items(text_pre_llm)
                if text_pre_llm != text:
                    print(f"[PreFormat] → {text_pre_llm!r}")
                text = text_pre_llm
                timings["normalize"] = time.perf_counter() - normalize_t0

                llm_t0 = time.perf_counter()
                llm_used = False
                llm_skipped = False
                llm_failed = False
                llm_changed = False
                llm_reason = "enhancement_disabled"
                if self.settings.enhancement_level != "none":
                    if transcription.filter_action == "truncated":
                        skip_reason = "asr_truncated"
                    else:
                        skip_reason = llm_skip_reason(
                            text,
                            level=self.settings.enhancement_level,
                            avg_logprob=transcription.avg_logprob,
                        )
                    if skip_reason or should_skip_llm_processing(
                        text,
                        level=self.settings.enhancement_level,
                        avg_logprob=transcription.avg_logprob,
                    ):
                        text_llm = text
                        llm_skipped = True
                        llm_reason = skip_reason or "skip_rule"
                        trace.mark(
                            "postprocessing_prompt_built",
                            status="skipped",
                            reason=llm_reason,
                            input_words=len(text.split()),
                        )
                        trace.mark(
                            "llm_postprocessing_started",
                            status="skipped",
                            reason=llm_reason,
                        )
                        trace.mark(
                            "llm_first_token",
                            status="skipped",
                            reason=llm_reason,
                        )
                        trace.mark(
                            "llm_postprocessing_finished",
                            status="skipped",
                            reason=llm_reason,
                        )
                        print(f"[LLM] übersprungen ({llm_reason})")
                    else:
                        text_before_llm = text
                        processor = (
                            self.mlx_processor
                            if self.settings.llm_runtime == "mlx"
                            else self.ollama_processor
                        )
                        text_llm = processor.process(
                            text,
                            capitalize=capitalize,  # None → LLM lässt Groß/Klein unverändert
                            vocabulary=self.vocab_learner.get_vocabulary(),
                            level=self.settings.enhancement_level,
                            style=self.settings.enhancement_style,
                            trace=trace,
                        )
                        llm_used = processor.last_status == "used"
                        llm_failed = processor.last_status == "failed"
                        llm_changed = text_llm != text_before_llm
                        llm_reason = processor.last_status
                        if text_llm != text:
                            print(f"[LLM] → {text_llm!r}")
                        else:
                            print("[LLM] keine Änderung")
                    text = text_llm
                    # Automatisch lernen wenn LLM Korrekturen vorgenommen hat
                    if text != text_raw:
                        threading.Thread(
                            target=self._learn_and_update_vocab,
                            args=(text_raw, text),
                            daemon=True,
                        ).start()
                else:
                    llm_skipped = True
                    trace.mark(
                        "postprocessing_prompt_built",
                        status="skipped",
                        reason=llm_reason,
                    )
                    trace.mark(
                        "llm_postprocessing_started",
                        status="skipped",
                        reason=llm_reason,
                    )
                    trace.mark("llm_first_token", status="skipped", reason=llm_reason)
                    trace.mark(
                        "llm_postprocessing_finished",
                        status="skipped",
                        reason=llm_reason,
                    )
                timings["llm"] = time.perf_counter() - llm_t0
                print(
                    "[LLMStatus] "
                    f"used={'true' if llm_used else 'false'} "
                    f"skipped={'true' if llm_skipped else 'false'} "
                    f"failed={'true' if llm_failed else 'false'} "
                    f"changed={'true' if llm_changed else 'false'} "
                    f"reason={llm_reason}"
                )

                text_post_llm = post_process(text)
                post_llm_list_items = count_formatted_list_items(text_post_llm)
                if pre_llm_list_items >= 2 and post_llm_list_items < pre_llm_list_items:
                    print(
                        "[FormatGuard] Liste nach LLM kollabiert → Pre-LLM-Format beibehalten"
                    )
                    text = text_pre_llm
                else:
                    text = text_post_llm

                text = clean_line_boundary_spacing(text)

                # Kapitalisierung erzwingen — nur wenn Kontext bekannt (nicht None)
                if self.settings.auto_capitalize and text and capitalize is not None:
                    if capitalize:
                        text = text[0].upper() + text[1:]
                    else:
                        text = text[0].lower() + text[1:]

                # Leerzeichen voranstellen wenn Cursor direkt nach einem Nicht-Leerzeichen steht
                text = apply_leading_space(self._cursor_context, text)

                self._log_text_stages(
                    raw=text_raw,
                    normalized=text_pre_llm,
                    final=text,
                )
                print(f"[Inject] → {text!r}")
                inject_t0 = time.perf_counter()
                trace.mark(
                    "text_insert_started",
                    mode=self.settings.text_output_mode,
                    chars=len(text),
                )
                deliver_text(
                    text,
                    self._cursor_context,
                    self.overlay,
                    self._frontmost_bundle,
                    self._frontmost_app_name,
                    self.settings.text_output_mode,
                )
                timings["inject"] = time.perf_counter() - inject_t0
                trace.mark(
                    "text_insert_finished",
                    duration_ms=round(timings["inject"] * 1000, 2),
                )
                with self._lock:
                    self._state = "idle"
                accuracy_ratio = None
                if llm_used and not llm_failed:
                    if llm_changed:
                        from difflib import SequenceMatcher

                        accuracy_ratio = SequenceMatcher(
                            None, text_before_llm, text
                        ).ratio()
                    else:
                        accuracy_ratio = 1.0
                self.word_logger.log(
                    text,
                    duration_s=duration_s,
                    correction_ratio=accuracy_ratio,
                    on_written=lambda _: self.history_win.refresh_if_visible(),
                )
                stats_t0 = time.perf_counter()
                self._refresh_stats()
                timings["stats"] = time.perf_counter() - stats_t0
                total_latency = time.perf_counter() - pipeline_start
                self._latency_history.append(total_latency)
                trace.finish(total_ms=round(total_latency * 1000, 2))
                self._log_pipeline_timings(timings, total_latency)
                print(trace.compact_line())
                trace.write_jsonl()
                return
            trace.finish(status="empty_transcription")
            print(trace.compact_line())
            trace.write_jsonl()
        except Exception as exc:
            trace.finish(status="error", error=str(exc))
            print(trace.compact_line())
            trace.write_jsonl()
            print(f"[VoiceFlow] Fehler: {exc}")

        self.overlay.hide()
        with self._lock:
            self._state = "idle"

    def _learn_and_update_vocab(self, original: str, corrected: str) -> None:
        """Lernt Korrekturen und aktualisiert Whisper-Prompt (Hintergrund-Thread)."""
        previous_vocabulary = tuple(self.vocab_learner.get_vocabulary())
        self.vocab_learner.learn(original, corrected)
        current_vocabulary = tuple(self.vocab_learner.get_vocabulary())
        if current_vocabulary != previous_vocabulary:
            self.transcriber.update_vocabulary(list(current_vocabulary))
            print(f"[VoiceFlow] Vokabular: {self.vocab_learner.size()} Einträge")

    # ──────────────────────────────────────────────── Sound

    def _sound(self, name: str) -> None:
        if not self.settings.sound_enabled:
            return
        try:
            import AppKit  # type: ignore

            s = AppKit.NSSound.soundNamed_(name)
            if s:
                s.play()
        except Exception:
            pass

    # ──────────────────────────────────────────────── Stats

    @staticmethod
    def _fmt(n: int) -> str:
        return f"{n:,}".replace(",", ".")

    def _refresh_stats(self) -> None:
        stats = self.word_logger.get_stats()
        self._item_today.title = f"Heute:   {self._fmt(stats['today'])} Wörter"
        self._item_week.title = f"7 Tage:  {self._fmt(stats['week'])} Wörter"
        self._item_total.title = f"Gesamt:  {self._fmt(stats['total'])} Wörter"

    def _reset_stats(self, _) -> None:
        response = rumps.alert(
            title="Statistik zurücksetzen",
            message="Alle aufgezeichneten Wörter werden unwiderruflich gelöscht.",
            ok="Zurücksetzen",
            cancel="Abbrechen",
        )
        if response == 1:
            self.word_logger.reset()
            self._refresh_stats()

    # ──────────────────────────────────────────────── Model / Language

    def _make_model_callback(self, size: str):
        def callback(_):
            self._set_model(size)

        return callback

    def _set_model(self, size: str) -> None:
        with self._lock:
            if self._state in ("downloading", "initializing"):
                # Modellwechsel während laufendem Download oder Init ignorieren
                return

        self.settings.model_size = size
        self.settings.save()
        self.transcriber.update_model(size)
        for s, item in self._model_items.items():
            item.title = ("✓ " if s == size else "  ") + s

        repo = MODEL_REPOS.get(size, "")
        if not is_model_cached(repo):
            # Noch nicht vorhanden → herunterladen, danach initialisieren
            self._download_model(size, after_download=self._warmup_current)
        else:
            # Bereits gecacht → nur initialisieren
            threading.Thread(target=self._warmup_current, daemon=True).start()

    def _make_mic_callback(self, name: str):
        def callback(_):
            self._set_microphone(name)

        return callback

    def _set_microphone(self, name: str) -> None:
        self.settings.microphone = name
        self.settings.save()
        self.recorder.set_device(name)
        display = name if name else "System-Standard"
        for n, item in self._mic_items.items():
            label = "System-Standard" if n == "" else n
            item.title = ("✓ " if n == name else "  ") + label
        print(f"[VoiceFlow] Mikrofon: {display}")

    def _make_lang_callback(self, code: str):
        def callback(_):
            self._set_language(code)

        return callback

    def _set_language(self, code: str) -> None:
        lang_names = {"auto": "Automatisch", "de": "Deutsch", "en": "English"}
        self.settings.language = code
        self.settings.save()
        self.transcriber.update_language(code)
        for c, item in self._lang_items.items():
            name = lang_names[c]
            item.title = ("✓ " if c == code else "  ") + name

    def _make_profile_callback(self, profile: str):
        def callback(_):
            self._set_profile(profile)

        return callback

    def _set_profile(self, profile: str) -> None:
        profile_labels = {
            "fast": "Fast",
            "balanced": "Balanced",
            "accurate": "Accurate",
        }
        self.settings.transcription_profile = profile
        self.settings.save()
        self.transcriber.update_profile(profile)
        for key, item in self._profile_items.items():
            label = profile_labels[key]
            item.title = ("✓ " if key == profile else "  ") + label
        print(f"[VoiceFlow] Transkriptionsprofil: {profile}")

    # ──────────────────────────────────────────────── Menu

    def toggle_sound(self, _) -> None:
        self.settings.sound_enabled = not self.settings.sound_enabled
        self.settings.save()
        self._item_sound.title = self._sound_label()

    def toggle_debug_trace(self, _) -> None:
        self.settings.debug_trace_enabled = not self.settings.debug_trace_enabled
        self.settings.save()
        self.transcriber.update_debug_trace(self.settings.debug_trace_enabled)
        self._item_debug_trace.title = self._debug_trace_label()
        state = "an" if self.settings.debug_trace_enabled else "aus"
        print(f"[VoiceFlow] STT-Debug: {state}")

    def toggle_login(self, _) -> None:
        if _login_item_exists():
            _remove_login_item()
        else:
            _add_login_item()
        self._item_login.title = self._login_label()

    def _make_text_output_mode_callback(self, mode: str):
        def callback(_):
            self._set_text_output_mode(mode)

        return callback

    def _set_text_output_mode(self, mode: str) -> None:
        if mode not in TEXT_OUTPUT_MODES:
            return
        labels = {
            "typing": "Text tippen (ohne Zwischenablage)",
            "paste": "Text einfügen",
        }
        self.settings.text_output_mode = mode
        self.settings.save()
        for key, item in self._text_output_mode_items.items():
            item.title = ("✓ " if key == mode else "  ") + labels[key]
        print(f"[VoiceFlow] Textausgabe: {mode}")

    def _make_enhancement_level_callback(self, level: str):
        def callback(_):
            self._set_enhancement_level(level)

        return callback

    def _set_enhancement_level(self, level: str) -> None:
        level_labels = {
            "none": "Aus – reiner Whisper-Output",
            "minimal": "Minimal – nur Korrekturen",
            "soft": "Soft – leichtes Polishing",
            "medium": "Medium – moderates Umschreiben",
            "high": "High – vollständige Politur",
        }
        self.settings.enhancement_level = level
        self.settings.save()
        for lvl, item in self._enhancement_level_items.items():
            label = level_labels[lvl]
            item.title = ("✓ " if lvl == level else "  ") + label
        print(f"[VoiceFlow] Enhancement-Level: {level}")

    def _make_llm_runtime_callback(self, runtime: str):
        def callback(_):
            self._set_llm_runtime(runtime)

        return callback

    def _set_llm_runtime(self, runtime: str) -> None:
        if runtime not in LLM_RUNTIMES:
            return
        labels = {
            "ollama": "Ollama",
            "mlx": "MLX-LM",
        }
        self.settings.llm_runtime = runtime
        self.settings.save()
        for key, item in self._llm_runtime_items.items():
            item.title = ("✓ " if key == runtime else "  ") + labels[key]
        print(f"[VoiceFlow] LLM-Runtime: {runtime}")
        if runtime == "mlx":
            threading.Thread(target=self._warmup_mlx_bg, daemon=True).start()
        elif self.settings.ollama_model:
            threading.Thread(target=self._warmup_ollama_bg, daemon=True).start()

    def _make_mlx_model_callback(self, size: str):
        def callback(_):
            self._set_mlx_model(size)

        return callback

    def _set_mlx_model(self, size: str) -> None:
        if size not in LLM_MODEL_SIZES:
            return
        labels = {
            "1.5b": "Qwen 1.5B (schnell)",
            "3b": "Qwen 3B",
            "phi-4-mini": "Phi-4 Mini",
        }
        self.settings.mlx_model_size = size
        self.settings.save()
        self.mlx_processor.update_model(size)
        self._mlx_warm = False
        for key, item in self._mlx_model_items.items():
            item.title = ("✓ " if key == size else "  ") + labels.get(key, key)
        print(f"[VoiceFlow] MLX-Modell: {size}")
        if self.settings.llm_runtime == "mlx":
            threading.Thread(target=self._warmup_mlx_bg, daemon=True).start()

    def _refresh_ollama_models(self, _) -> None:
        threading.Thread(target=self._load_ollama_models_bg, daemon=True).start()

    def _load_ollama_models_bg(self) -> None:
        """Lädt Ollama-Modelle im Hintergrund und aktualisiert das Untermenü."""
        models = list_ollama_models(self.settings.ollama_base_url)
        # Altes Menü leeren (Refresh-Button behalten)
        for key in list(self._ollama_model_items.keys()):
            try:
                del self._ollama_model_menu[key]
            except Exception:
                pass
        self._ollama_model_items.clear()

        if not models:
            status = rumps.MenuItem("(Ollama nicht erreichbar)")
            status.set_callback(None)
            self._ollama_model_menu.add(status)
            print("[VoiceFlow] Ollama nicht erreichbar")
            return

        for name in models:
            item = rumps.MenuItem(name, callback=self._make_ollama_model_callback(name))
            if name == self.settings.ollama_model:
                item.title = "✓ " + name
            self._ollama_model_items[name] = item
            self._ollama_model_menu.add(item)

        # Erstes Modell vorauswählen wenn noch keines gesetzt
        if not self.settings.ollama_model and models:
            self._set_ollama_model(models[0])

        print(f"[VoiceFlow] Ollama-Modelle geladen: {models}")

    def _make_ollama_model_callback(self, name: str):
        def callback(_):
            self._set_ollama_model(name)

        return callback

    def _set_ollama_model(self, name: str) -> None:
        self.settings.ollama_model = name
        self.settings.save()
        self.ollama_processor.update_config(self.settings.ollama_base_url, name)
        self._ollama_warm = False
        for n, item in self._ollama_model_items.items():
            item.title = ("✓ " if n == name else "  ") + n
        print(f"[VoiceFlow] Ollama-Modell: {name}")
        threading.Thread(target=self._warmup_ollama_bg, daemon=True).start()

    def _make_enhancement_style_callback(self, style: str):
        def callback(_):
            self._set_enhancement_style(style)

        return callback

    def _set_enhancement_style(self, style: str) -> None:
        style_labels = {
            "standard": "Standard – Alltag & Nachrichten",
            "developer": "Developer – Tech & Engineering",
        }
        self.settings.enhancement_style = style
        self.settings.save()
        for sty, item in self._enhancement_style_items.items():
            label = style_labels[sty]
            item.title = ("✓ " if sty == style else "  ") + label
        print(f"[VoiceFlow] Enhancement-Stil: {style}")

    def _open_history(self, _) -> None:
        self.history_win.show()

    def _quit(self, _) -> None:
        self.hotkey_mgr.stop()
        rumps.quit_application()

    def _sound_label(self) -> str:
        return f"Töne:    {'An ✓' if self.settings.sound_enabled else 'Aus'}"

    def _debug_trace_label(self) -> str:
        return f"STT-Debug: {'An ✓' if self.settings.debug_trace_enabled else 'Aus'}"

    def _login_label(self) -> str:
        return f"Bei Login starten: {'An ✓' if _login_item_exists() else 'Aus'}"

    def _warmup_ollama_bg(self) -> None:
        if self._ollama_warm or not self.settings.ollama_model:
            return
        model = self.settings.ollama_model
        print(
            f"[VoiceFlow] Ollama-Warmup: verbinde mit {self.settings.ollama_base_url} (Modell: {model}) …"
        )
        if self.ollama_processor.warmup():
            self._ollama_warm = True
            print(f"[VoiceFlow] Ollama erreichbar ✓ — {model} warm")
        else:
            print(
                f"[VoiceFlow] Ollama nicht erreichbar — {model} kalt (LLM-Post-Processing deaktiviert bis Verbindung steht)"
            )

    def _warmup_mlx_bg(self) -> None:
        if self._mlx_warm:
            return
        model = self.settings.mlx_model_size
        print(f"[VoiceFlow] MLX-Warmup: lade {model} …")
        self.mlx_processor.warmup()
        self._mlx_warm = self.mlx_processor.last_status != "failed"
        if self._mlx_warm:
            print(f"[VoiceFlow] MLX bereit ✓ — {model} warm")
        else:
            print(
                f"[VoiceFlow] MLX-Warmup fehlgeschlagen — {model} kalt "
                f"({self.mlx_processor.last_error})"
            )

    def _log_pipeline_timings(self, timings: dict[str, float], total: float) -> None:
        avg_ms = 0.0
        if self._latency_history:
            avg_ms = sum(self._latency_history) / len(self._latency_history) * 1000
        metrics = " ".join(
            f"{name}={duration * 1000:.0f}ms" for name, duration in timings.items()
        )
        print(
            f"[Perf] total={total * 1000:.0f}ms avg20={avg_ms:.0f}ms {metrics}".strip()
        )

    def _log_stt_diagnostics(self, transcription) -> None:
        trim_ratio = (
            transcription.trimmed_seconds / transcription.audio_seconds
            if transcription.audio_seconds > 0
            else 0.0
        )
        print(
            "[STTDiag] "
            f"profile={self.settings.transcription_profile} "
            f"lang_setting={self.settings.language} "
            f"lang_detected={transcription.language or 'unknown'} "
            f"audio={transcription.audio_seconds:.2f}s "
            f"processed={transcription.processed_seconds:.2f}s "
            f"trimmed={transcription.trimmed_seconds:.2f}s "
            f"trim_ratio={trim_ratio:.0%} "
            f"rms_in={transcription.input_rms:.4f} "
            f"peak_in={transcription.input_peak:.3f} "
            f"rms_proc={transcription.processed_rms:.4f} "
            f"peak_proc={transcription.processed_peak:.3f} "
            f"logprob={transcription.avg_logprob:.2f} "
            f"no_speech={transcription.avg_no_speech:.2f} "
            f"max_cr={transcription.max_compression_ratio:.2f} "
            f"retried={'true' if transcription.retried else 'false'} "
            f"retry_reason={transcription.retry_reason or '-'} "
            f"filter={transcription.filter_action or '-'}:"
            f"{transcription.filter_reason or '-'} "
            f"error={transcription.error or '-'}"
        )

    @staticmethod
    def _log_text_stages(*, raw: str, normalized: str, final: str) -> None:
        print(f"[TextStages] raw={raw!r} normalized={normalized!r} final={final!r}")
