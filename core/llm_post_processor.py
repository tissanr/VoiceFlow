"""
LLM Post-Processor: Bereinigt und poliert transkribierten Text via lokales Sprachmodell (mlx-lm).

Unterstützt vier Enhancement-Level (minimal → soft → medium → high) und zwei Stile
(standard / developer). Die Validierung des Outputs wird je nach Level unterschiedlich
streng gehandhabt: minimal ist konservativ (±1 Wort), high erlaubt freies Umschreiben.
Fällt bei Fehler transparent auf den Original-Text zurück.
"""

import re as _re
import time
from typing import Any, Optional

LLM_MODEL_REPOS: dict[str, str] = {
    "1.5b": "mlx-community/Qwen2.5-1.5B-Instruct-4bit",
    "3b": "mlx-community/Qwen2.5-3B-Instruct-4bit",
    "phi-4-mini": "mlx-community/Phi-4-mini-instruct-4bit",
}

LLM_MODEL_SIZES = list(LLM_MODEL_REPOS.keys())

# Modul-globale Modell-Cache (einmal laden, mehrfach nutzen)
_model = None
_tokenizer = None
_loaded_repo: Optional[str] = None

# KV-Cache pro System-Prompt (system_prompt_str → KV-Cache-Objekt)
_prompt_caches: dict[str, Any] = {}
_sys_token_counts: dict[str, int] = {}


# ── Hilfsfunktionen ───────────────────────────────────────────────────────────


def _strip_punctuation(text: str) -> str:
    """Entfernt Satzzeichen für Wortvergleiche."""
    return _re.sub(r"[^\w\säöüÄÖÜß]", "", text)


def _is_protected_word(word: str) -> bool:
    """
    True wenn das Wort als korrekt geschriebener Eigenname / Tech-Begriff gilt.

    Kriterien:
    - Enthält Ziffer gemischt mit Buchstaben (Phi-4, GPT-4)
    - Enthält ≥ 2 Großbuchstaben (Abkürzungen wie MLX, API)
    - Enthält Großbuchstaben nicht nur am Wortanfang (CamelCase)
    """
    if _re.search(r"[0-9]", word) and _re.search(r"[a-zA-Z]", word):
        return True
    if sum(1 for c in word if c.isupper()) >= 2:
        return True
    if len(word) > 1 and any(c.isupper() for c in word[1:]):
        return True
    return False


def _has_repetition_loop(text: str, max_repeat: int = 4) -> bool:
    """
    Erkennt LLM-Repetitions-Loops zweifach:
    1. Zeichenmuster (z.B. "LMLMLMLMLM") via Regex
    2. Wort-Ngrams (z.B. "ist ist ist ist") via Häufigkeitszählung
    """
    # Zeichenwiederholung: Sequenz von 1–6 Zeichen, die ≥8-mal wiederholt wird
    if _re.search(r"(.{1,6})\1{8,}", text):
        return True
    # Wort-Ngram-Wiederholung
    words = text.lower().split()
    if len(words) < 8:
        return False
    for n in (2, 3):
        ngrams = [tuple(words[i : i + n]) for i in range(len(words) - n + 1)]
        if not ngrams:
            continue
        counts: dict = {}
        for ng in ngrams:
            counts[ng] = counts.get(ng, 0) + 1
        if max(counts.values()) > max_repeat:
            return True
    return False


def _strip_meta_commentary(text: str) -> str:
    """
    Entfernt Meta-Kommentare wenn der LLM antwortet statt umzuschreiben.
    Analog zu OpenWhisp's cleanRewriteOutput().
    """
    stripped = text.strip()

    # Anführungszeichen entfernen
    if stripped.startswith('"') and stripped.endswith('"'):
        stripped = stripped[1:-1].strip()
    elif stripped.startswith("'") and stripped.endswith("'"):
        stripped = stripped[1:-1].strip()

    meta_pattern = _re.compile(
        r"^(hier ist|hier|das ist|ich habe|ich hab|sicher|natürlich|"
        r"here is|here's|sure|rewritten|revised|updated)",
        _re.IGNORECASE,
    )
    if not meta_pattern.match(stripped):
        return stripped

    # Versuche Text nach Doppelpunkt zu extrahieren
    colon_idx = stripped.find(":")
    if colon_idx >= 0:
        after = stripped[colon_idx + 1 :].strip()
        if after:
            return after

    return stripped


def _validate_output(original: str, result: str, level: str = "minimal") -> str:
    """
    Sicherheitsnetz: prüft ob der LLM-Output zum gewählten Level passt.

    Level-abhängige Strenge:
    - minimal : ±1 Wort, Char-Ratio ≥ 0.40, Eigenname-Schutz, Wort-Diff
    - soft    : ±20% Wörter, Eigenname-Schutz, Char-Ratio ≥ 0.25 für Ersetzungen
    - medium  : nur Meta-Kommentar-Filter + Eigenname-Schutz
    - high    : nur Meta-Kommentar-Filter + Eigenname-Schutz
    """
    from difflib import SequenceMatcher

    if not result.strip():
        print("[LLMPostProcessor] Leerer Output → Original behalten")
        return original

    # Repetitions-Loop-Erkennung — fängt LMLMLM...-Halluzinationen bei allen Levels ab
    if _has_repetition_loop(result):
        print(
            f"[LLMPostProcessor] Repetitions-Loop erkannt → Original behalten: {result[:60]!r}…"
        )
        return original

    # medium / high: nur Meta-Kommentar-Schutz + Eigenname-Schutz
    if level in ("medium", "high"):
        cleaned = _strip_meta_commentary(result)
        if not cleaned:
            return original
        # Eigenname-Schutz auch bei freiem Umschreiben
        orig_raw = _strip_punctuation(original).split()
        result_raw = _strip_punctuation(cleaned).split()
        result_word_set = set(result_raw)
        for word in orig_raw:
            if _is_protected_word(word) and word not in result_word_set:
                # Auch in Komposita suchen (z.B. "OpenAI" in "OpenAIModell")
                if not any(word in rw for rw in result_raw):
                    print(
                        f"[LLMPostProcessor] Eigenname verändert: '{word}' fehlt → Original behalten"
                    )
                    return original
        return cleaned

    orig_raw = _strip_punctuation(original).split()
    result_raw = _strip_punctuation(result).split()

    if level == "soft":
        # Bis zu 20% Wortanzahl-Abweichung erlaubt (Füllwörter entfernt)
        max_diff = max(2, int(len(orig_raw) * 0.20))
        if abs(len(result_raw) - len(orig_raw)) > max_diff:
            print(
                f"[LLMPostProcessor] Wortanzahl zu stark geändert "
                f"({len(orig_raw)} → {len(result_raw)}) → Original behalten"
            )
            return original
        char_threshold = 0.25
    else:
        # minimal: streng ±1 Wort
        if abs(len(result_raw) - len(orig_raw)) > 1:
            print(
                f"[LLMPostProcessor] Wortanzahl geändert "
                f"({len(orig_raw)} → {len(result_raw)}) → Original behalten"
            )
            return original
        char_threshold = 0.40

    # Eigenname-Schutz
    result_word_set = set(result_raw)
    for word in orig_raw:
        if _is_protected_word(word) and word not in result_word_set:
            # Auch in Komposita suchen (z.B. "OpenAI" in "OpenAIModell")
            if not any(word in rw for rw in result_raw):
                print(
                    f"[LLMPostProcessor] Eigenname verändert: '{word}' fehlt im Output "
                    f"→ Original behalten"
                )
                return original

    # Wort-für-Wort-Diff: semantische Ersetzungen blockieren
    orig_lower = [w.lower() for w in orig_raw]
    result_lower = [w.lower() for w in result_raw]
    matcher = SequenceMatcher(None, orig_lower, result_lower, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue
        orig_phrase = " ".join(orig_lower[i1:i2])
        result_phrase = " ".join(result_lower[j1:j2])
        char_ratio = SequenceMatcher(None, orig_phrase, result_phrase).ratio()
        if char_ratio < char_threshold:
            print(
                f"[LLMPostProcessor] Semantische Ersetzung erkannt: "
                f"'{orig_phrase}' → '{result_phrase}' (ratio={char_ratio:.2f}) → Original behalten"
            )
            return original

    return result


# ── Prompt-Cache Hilfsfunktionen ─────────────────────────────────────────────


def _prefill_system_cache(model: Any, tokenizer: Any, system_prompt: str) -> bool:
    """
    Befüllt den KV-Cache mit dem System-Prompt und speichert ihn modul-global.
    Gibt True zurück wenn erfolgreich, False wenn Caching nicht möglich ist.
    """
    try:
        from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache
        import mlx.core as mx

        sys_tokens = tokenizer.apply_chat_template(
            [{"role": "system", "content": system_prompt}],
            tokenize=True,
            add_generation_prompt=False,
        )
        # Sicherstellen dass der System-Prefix im Full-Prompt identisch bleibt
        full_tokens = tokenizer.apply_chat_template(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "x"},
            ],
            tokenize=True,
            add_generation_prompt=True,
        )
        if full_tokens[: len(sys_tokens)] != sys_tokens:
            print("[LLMPostProcessor] Prompt-Prefix nicht stabil → Cache deaktiviert.")
            return False

        cache = make_prompt_cache(model)
        model(mx.array(sys_tokens)[None], cache=cache)
        mx.eval([c.state for c in cache])

        if not can_trim_prompt_cache(cache):
            print(
                "[LLMPostProcessor] Cache-Trimming nicht verfügbar → Cache deaktiviert."
            )
            return False

        _prompt_caches[system_prompt] = cache
        _sys_token_counts[system_prompt] = len(sys_tokens)
        return True
    except Exception as exc:
        print(f"[LLMPostProcessor] _prefill_system_cache Fehler: {exc}")
        return False


# ── Öffentliche Klasse ────────────────────────────────────────────────────────


class LLMPostProcessor:
    def __init__(self, model_size: str = "1.5b") -> None:
        self._repo = LLM_MODEL_REPOS.get(model_size, LLM_MODEL_REPOS["1.5b"])
        self.model_size = model_size if model_size in LLM_MODEL_REPOS else "1.5b"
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
        Bereinigt/poliert den Text via LLM. Gibt Original zurück bei Fehler.

        level  : "minimal" | "soft" | "medium" | "high"
        style  : "standard" | "developer"
        capitalize=True  → Satzanfang, erstes Wort großschreiben
        capitalize=False → mid-sentence, erstes Wort kleinschreiben
        capitalize=None  → Kontext unbekannt, Großschreibung nicht anfassen
        """
        if not text.strip():
            self.last_status = "empty"
            self.last_error = ""
            self.last_metrics = {}
            return text
        try:
            from core.prompts import get_enhancement_prompt

            prompt_t0 = time.perf_counter()
            system_prompt = get_enhancement_prompt(style, level, capitalize, vocabulary)
            if trace:
                trace.mark(
                    "postprocessing_prompt_built",
                    duration_ms=round((time.perf_counter() - prompt_t0) * 1000, 2),
                    prompt_chars=len(system_prompt),
                    prompt_words=len(system_prompt.split()),
                    input_words=len(text.split()),
                    vocabulary_count=len(vocabulary or []),
                )
                trace.mark(
                    "llm_postprocessing_started",
                    runtime="mlx",
                    model=self.model_size,
                    repo=self._repo,
                    prompt_cache=system_prompt in _prompt_caches,
                )
            run_t0 = time.perf_counter()
            result = self._run(text, system_prompt=system_prompt)
            validated = _validate_output(text, result, level=level)
            self.last_status = "used"
            self.last_error = ""
            self.last_metrics = {
                "model": self.model_size,
                "repo": self._repo,
                "prompt_chars": len(system_prompt),
                "prompt_words": len(system_prompt.split()),
                "input_words": len(text.split()),
                "duration_ms": round((time.perf_counter() - run_t0) * 1000, 2),
                "prompt_cache": system_prompt in _prompt_caches,
            }
            if trace:
                trace.mark("llm_first_token", status="not_measured")
                trace.mark(
                    "llm_postprocessing_finished",
                    status="used",
                    runtime="mlx",
                    **self.last_metrics,
                )
            return validated
        except Exception as exc:
            self.last_status = "failed"
            self.last_error = str(exc)
            self.last_metrics = {}
            if trace:
                trace.mark("llm_first_token", status="not_received")
                trace.mark("llm_postprocessing_finished", status="failed", error=str(exc))
            print(f"[LLMPostProcessor] Fehler (Fallback auf Original): {exc}")
            return text

    def warmup(self) -> None:
        """Modell einmalig laden, Metal-Shader kompilieren und System-Prompt-Cache vorladen."""
        print("[LLMPostProcessor] Wärme Modell vor …")
        try:
            from core.prompts import get_enhancement_prompt

            system_prompt = get_enhancement_prompt("standard", "minimal")
            self._run("hallo welt wie geht es dir", system_prompt=system_prompt)

            # System-Prompt-Cache für Standard-Konfiguration vorausfüllen
            if _model is not None and _tokenizer is not None:
                ok = _prefill_system_cache(_model, _tokenizer, system_prompt)
                if ok:
                    print(
                        f"[LLMPostProcessor] Prompt-Cache bereit "
                        f"({_sys_token_counts[system_prompt]} Tokens)."
                    )

            print("[LLMPostProcessor] Modell bereit.")
            self.last_status = "used"
            self.last_error = ""
        except Exception as exc:
            self.last_status = "failed"
            self.last_error = str(exc)
            print(f"[LLMPostProcessor] Warmup-Fehler: {exc}")

    def update_model(self, model_size: str) -> None:
        global _model, _tokenizer, _loaded_repo
        new_repo = LLM_MODEL_REPOS.get(model_size, LLM_MODEL_REPOS["1.5b"])
        if new_repo != self._repo:
            self._repo = new_repo
            self.model_size = model_size if model_size in LLM_MODEL_REPOS else "1.5b"
            _model = None
            _tokenizer = None
            _loaded_repo = None
            _prompt_caches.clear()
            _sys_token_counts.clear()

    # ---------------------------------------------------------------- internal

    def _run(self, text: str, system_prompt: str) -> str:
        global _model, _tokenizer, _loaded_repo

        import mlx_lm  # lazy import – spart Startzeit

        if _loaded_repo != self._repo:
            print(f"[LLMPostProcessor] Lade Modell: {self._repo}")
            _model, _tokenizer = mlx_lm.load(self._repo)
            _loaded_repo = self._repo
            _prompt_caches.clear()
            _sys_token_counts.clear()
            print("[LLMPostProcessor] Modell geladen.")

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ]
        max_tokens = max(80, int(len(text.split()) * 2.5))
        from mlx_lm.sample_utils import make_sampler

        sampler = make_sampler(temp=0.0)

        # Cache-Pfad: System-Prompt bereits im KV-Cache → nur User-Tokens verarbeiten
        if system_prompt in _prompt_caches:
            from mlx_lm.models.cache import can_trim_prompt_cache, trim_prompt_cache

            import mlx.core as mx

            try:
                cache = _prompt_caches[system_prompt]
                n_sys = _sys_token_counts[system_prompt]
                full_tokens = _tokenizer.apply_chat_template(
                    messages, tokenize=True, add_generation_prompt=True
                )
                user_tokens = mx.array(full_tokens[n_sys:])

                result = ""
                generation_tokens = 0
                for response in mlx_lm.stream_generate(
                    _model,
                    _tokenizer,
                    prompt=user_tokens,
                    max_tokens=max_tokens,
                    sampler=sampler,
                    verbose=False,
                    prompt_cache=cache,
                ):
                    result += response.text
                    generation_tokens = response.generation_tokens

                # Cache auf System-Prompt-Stand zurückschneiden
                n_trim = len(full_tokens) - n_sys + generation_tokens
                if can_trim_prompt_cache(cache):
                    trim_prompt_cache(cache, n_trim)
                else:
                    del _prompt_caches[system_prompt]
                    del _sys_token_counts[system_prompt]

                return result.strip()
            except Exception as exc:
                print(f"[LLMPostProcessor] Cache-Pfad Fehler (Fallback): {exc}")
                # Cache-Eintrag entfernen damit nächster Call neu aufbaut
                _prompt_caches.pop(system_prompt, None)
                _sys_token_counts.pop(system_prompt, None)

        # Standard-Pfad: kein Cache vorhanden → volle Prefill-Inferenz
        # Danach Cache lazy für diesen System-Prompt anlegen
        prompt_str = _tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        result = mlx_lm.generate(
            _model,
            _tokenizer,
            prompt=prompt_str,
            max_tokens=max_tokens,
            sampler=sampler,
            verbose=False,
        )

        # Cache für diesen System-Prompt beim ersten Aufruf aufbauen
        if system_prompt not in _prompt_caches:
            _prefill_system_cache(_model, _tokenizer, system_prompt)

        return result.strip()
