# Local Postprocessing Performance

## Current Pipeline

VoiceFlow runs locally. The active path is:

1. `ui/menubar_app.py::_stop_and_transcribe()` stops recording and coordinates the request.
2. `core/transcriber.py::WhisperTranscriber` preprocesses audio and calls `mlx_whisper.transcribe()`.
3. Deterministic cleanup runs in `core/text_normalizer.py` and `core/post_processor.py`.
4. `core/ollama_processor.py::OllamaProcessor` calls the local Ollama HTTP API for postprocessing.
5. `core/text_delivery.py::deliver_text()` inserts or pastes the final text.

The MLX-LM path in `core/llm_post_processor.py` keeps a module-global model cache, but the current menubar app uses Ollama.

## Instrumentation

Each dictation request now creates a `LatencyTrace` and prints a compact `[PerfTrace]` line. The same data is appended as JSONL to:

```text
~/.voiceflow/perf_trace.jsonl
```

Tracked events:

- `recording_stopped`
- `audio_preprocessing_started`
- `audio_preprocessing_finished`
- `asr_started`
- `asr_first_partial` with `status=not_supported`, because the current `mlx-whisper` call is batch-only
- `asr_finished`
- `postprocessing_prompt_built`
- `llm_postprocessing_started`
- `llm_first_token`
- `llm_postprocessing_finished`
- `text_insert_started`
- `text_insert_finished`

Ollama metrics are copied from the final streaming response when available:

- `prompt_eval_count`
- `prompt_eval_duration`
- `eval_count`
- `eval_duration`
- `load_duration`
- `total_duration`
- prompt size, input words, `num_ctx`, `num_predict`, model, runtime URL, warm status

If `load_duration` is high on repeated requests, the trace marks `warm_load_warning=true`. That indicates the model is not staying warm despite `keep_alive=30m`.

## First Optimizations

Measured before/after values are not available yet because Ollama was not reachable during implementation (`localhost:11434` refused the connection). The changes below are therefore instrumented and ready to verify, not claimed as proven wins until local traces are captured.

| Change | Expected latency effect | Measurement to verify |
|---|---:|---|
| Shorter minimal prompt | Lower prefill time | `prompt_eval_count`, `prompt_eval_duration`, `llm_first_token` |
| Streaming Ollama response | Measures time to first token | `llm_first_token` timestamp |
| Lower `minimal` `num_predict` | Lower worst-case decode time | `eval_count`, `eval_duration`, `llm_postprocessing_finished` |
| Deterministic filler removal for `soft+` | Fewer LLM tasks/tokens | prompt size and output diff |
| Traceable short-output skip | Avoids unnecessary LLM call | skipped `llm_postprocessing_*` events |

## Runtime Findings

- ASR uses MLX Whisper on Apple Silicon.
- Active postprocessing runtime is Ollama, configured through `~/.voiceflow/settings.json`.
- Current observed settings during analysis: Whisper `large-turbo`, profile `accurate`, enhancement `minimal`, text output `paste`, Ollama model `gemma4:e4b`.
- Ollama is not started by the app; it must be running separately. Startup warmup uses `/api/chat` with `num_predict=1` and `keep_alive=30m`.
- The app does not reload the Ollama model directly per request. Warm persistence depends on Ollama honoring `keep_alive`; `load_duration` now verifies this per request.

## Benchmark Procedure

Run at least five short-to-medium dictations for each mode and compare the JSONL traces:

1. Current model: `gemma4:e4b`
2. Smaller local instruct model, if installed in Ollama
3. Stronger quantized variant, if installed in Ollama
4. `enhancement_level=none` for the LLM-free baseline

Primary metrics:

- total time from `recording_stopped` to `text_insert_finished`
- ASR time: `asr_started` to `asr_finished`
- LLM prefill: Ollama `prompt_eval_duration`
- first token: `llm_first_token`
- decode: Ollama `eval_duration`
- prompt length: `prompt_eval_count` and prompt chars/words
- output length: `eval_count`

Target: local postprocessing under 700 ms for short-to-medium dictations. If traces still show 2-3 seconds, inspect `load_duration` first. High repeated load time is a critical warm-model issue; low load time with high `prompt_eval_duration` points to prompt/model size; high `eval_duration` points to model size or `num_predict`.
