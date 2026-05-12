import numpy as np

from core.transcriber import TranscriptionResult, WhisperTranscriber


def test_retry_reason_for_empty_text():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="")

    assert transcriber._retry_reason(result) == "empty_text"


def test_retry_reason_for_low_logprob():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="unsicher", avg_logprob=-1.3)

    assert transcriber._retry_reason(result) == "low_logprob"


def test_retry_reason_neu_threshold_minus_0_76():
    # Threshold wurde von -1.1 auf -0.75 gesenkt — dieser Wert muss jetzt Retry auslösen.
    # Entspricht dem "Repeat Penalty"-Satz aus dem Bug-Report (logprob=-0.73).
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Der Repeat Penalty ist die Lösung.", avg_logprob=-0.76
    )

    assert transcriber._retry_reason(result) == "low_logprob"


def test_retry_reason_minus_0_47_kein_retry():
    # logprob=-0.47 wie beim "Systempunkt"-Satz — Whisper war zuversichtlich,
    # deshalb kein Retry (Phonetik-Fehler, nicht Unsicherheit).
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Zusätzlich ist Risiko für den Systempunkt.", avg_logprob=-0.47
    )

    assert transcriber._retry_reason(result) is None


def test_retry_reason_grenzwert_genau_minus_0_60():
    # Genau auf dem Threshold: -0.60 < -0.60 ist False → kein Retry
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Grenzwert.", avg_logprob=-0.60)

    assert transcriber._retry_reason(result) is None


def test_retry_reason_emulsioniert_fall_minus_0_66():
    # -0.66 < -0.60 → muss jetzt Retry auslösen (der "emulsioniert"-Fall aus den Logs)
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Das Signal ist knapp, es wird trotzdem emulsioniert.", avg_logprob=-0.66
    )

    assert transcriber._retry_reason(result) == "low_logprob"


def test_prefer_retry_when_primary_empty():
    primary = TranscriptionResult(text="")
    retried = TranscriptionResult(text="Hallo Welt", avg_logprob=-0.3)

    assert WhisperTranscriber._prefer_retry(primary, retried) is True


def test_prefer_retry_rejects_empty_retry():
    primary = TranscriptionResult(text="Hallo", avg_logprob=-0.7)
    retried = TranscriptionResult(text="")

    assert WhisperTranscriber._prefer_retry(primary, retried) is False


def test_balanced_profile_uses_compatible_kwargs():
    transcriber = WhisperTranscriber(profile="balanced")
    kwargs = transcriber._build_decode_kwargs()

    assert "beam_size" not in kwargs
    assert kwargs["temperature"] == 0.0


def test_accurate_profile_avoids_beam_search():
    transcriber = WhisperTranscriber(profile="accurate")
    kwargs = transcriber._build_decode_kwargs()

    assert "beam_size" not in kwargs
    assert kwargs["temperature"] == (0.0, 0.2, 0.4)
    assert kwargs["condition_on_previous_text"] is True


def test_quiet_decode_disables_initial_prompt():
    transcriber = WhisperTranscriber(vocabulary=["Cursor-Kontext"])
    kwargs = transcriber._build_decode_kwargs(include_initial_prompt=False)

    assert kwargs["initial_prompt"] == ""


def test_audio_metrics_for_empty_audio():
    transcriber = WhisperTranscriber()

    assert transcriber._audio_metrics([]) == (0.0, 0.0)


def test_audio_metrics_for_nonempty_audio():
    transcriber = WhisperTranscriber()
    rms, peak = transcriber._audio_metrics(np.array([0.0, 0.5, -0.5], dtype=np.float32))

    assert round(rms, 4) == 0.4082
    assert peak == 0.5


# ── RMS-Filter: Stille-Halluzinationen ───────────────────────────────────────


def test_filter_verwirft_thank_you_bei_stille():
    # Exakter Fall aus dem Bug-Report: rms_in=0.0025, Whisper → "Thank you."
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Thank you.", input_rms=0.0025)
    filtered = transcriber._filter_result(result)
    assert filtered.text == ""


def test_filter_verwirft_halluzination_bei_sehr_niedrigem_rms():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Vielen Dank.", input_rms=0.003)
    filtered = transcriber._filter_result(result)
    assert filtered.text == ""


def test_filter_behaelt_text_bei_ausreichendem_rms():
    # rms=0.028 wie bei normalem Speech aus den Logs
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Das ist ein Test.", input_rms=0.028)
    filtered = transcriber._filter_result(result)
    assert filtered.text == "Das ist ein Test."


def test_filter_behaelt_leisen_speech():
    # Grenzwert: 0.007 liegt klar über echter Stille → behalten
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Flüstern.", input_rms=0.007)
    filtered = transcriber._filter_result(result)
    assert filtered.text == "Flüstern."


def test_filter_behaelt_gefluesterten_text_aus_log():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Das ist ein Test",
        language="de",
        input_rms=0.0046,
        avg_logprob=-0.38,
        avg_no_speech=0.0,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == "Das ist ein Test"


def test_filter_laesst_leisen_unsicheren_primary_fuer_retry_stehen():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Deshalb das so für ein Schild.",
        language="de",
        input_rms=0.0095,
        avg_logprob=-0.92,
        avg_no_speech=0.0,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == "Deshalb das so für ein Schild."
    assert transcriber._retry_reason(filtered) == "low_logprob"


def test_filter_verwirft_leise_unsichere_halluzination_nach_retry():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="Deshalb das so für ein Schild.",
        language="de",
        input_rms=0.0095,
        avg_logprob=-0.92,
        avg_no_speech=0.0,
        retried=True,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == ""


def test_filter_verwirft_leisen_auto_language_ausreisser_aus_log():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(
        text="2-3-0",
        language="ru",
        input_rms=0.0124,
        avg_logprob=-0.86,
        avg_no_speech=0.0,
        retried=True,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == ""


def test_filter_verwirft_leises_prompt_echo_aus_aktuellem_log():
    transcriber = WhisperTranscriber(vocabulary=["Cursor-Kontext"])
    result = TranscriptionResult(
        text="Cursor-Kontext",
        language="en",
        input_rms=0.0024,
        avg_logprob=-0.59,
        avg_no_speech=0.0,
        processed_seconds=1.37,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == ""


def test_filter_behaelt_gefluesterten_text_trotz_niedrigem_rms():
    transcriber = WhisperTranscriber(vocabulary=["Cursor-Kontext"])
    result = TranscriptionResult(
        text="Das ist ein Test",
        language="de",
        input_rms=0.0024,
        avg_logprob=-0.38,
        avg_no_speech=0.0,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == "Das ist ein Test"


# ── Zeichen-Wiederholung: _has_repetition_loop ───────────────────────────────


def test_has_repetition_loop_erkennt_japanische_zeichen():
    # ギギギギ-Halluzination aus den Logs
    text = "ギギギギギギギギギギギギギギギギギギギギギギギギギギ"
    assert WhisperTranscriber._has_repetition_loop(text) is True


def test_has_repetition_loop_erkennt_latin_zeichen():
    assert WhisperTranscriber._has_repetition_loop("LMLMLMLMLMLMLMLMLMLMLM") is True


def test_has_repetition_loop_normaltext_kein_loop():
    assert (
        WhisperTranscriber._has_repetition_loop("Das ist ein normaler Satz.") is False
    )


def test_filter_markiert_repetition_truncation_und_behaelt_raw_text():
    transcriber = WhisperTranscriber()
    raw = "Der Vorgang ist abgeschlossen. Danke Danke Danke"
    result = TranscriptionResult(
        text=raw,
        language="de",
        input_rms=0.02,
        avg_logprob=-0.3,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == "Der Vorgang ist abgeschlossen. Danke"
    assert filtered.raw_text == raw
    assert filtered.filter_action == "truncated"
    assert filtered.filter_reason == "repetition_loop"
    assert filtered.was_filtered is False


def test_filter_verwirft_repetition_wenn_prefix_offen_wirkt():
    transcriber = WhisperTranscriber()
    raw = (
        "Das Planungsmodell ist in der SAC erstellt und mit einem Fakt aus der "
        "Data Data Data Data"
    )
    result = TranscriptionResult(
        text=raw,
        language="de",
        input_rms=0.0135,
        avg_logprob=-0.35,
        max_compression_ratio=5.23,
    )

    filtered = transcriber._filter_result(result)

    assert filtered.text == ""
    assert filtered.raw_text == raw
    assert filtered.filter_action == "dropped"
    assert filtered.filter_reason == "repetition_open_fragment"
    assert filtered.was_filtered is True


# ── Blacklist ─────────────────────────────────────────────────────────────────


def test_filter_blacklist_thank_you():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Thank you.", input_rms=0.05)
    filtered = transcriber._filter_result(result)
    assert filtered.text == ""


def test_filter_blacklist_thank_you_ohne_punkt():
    transcriber = WhisperTranscriber()
    result = TranscriptionResult(text="Thank you", input_rms=0.05)
    filtered = transcriber._filter_result(result)
    assert filtered.text == ""
