import json
from datetime import date, timedelta

from core import word_logger


class _ImmediateThread:
    def __init__(self, target=None, args=(), daemon=None):
        self._target = target
        self._args = args

    def start(self):
        if self._target:
            self._target(*self._args)


def test_word_logger_uses_cached_stats(tmp_path, monkeypatch):
    log_file = tmp_path / "word_log.jsonl"
    today = date.today()
    week_day = today - timedelta(days=2)
    entries = [
        {"ts": f"{today.isoformat()}T09:00:00", "words": 4, "text": "eins zwei drei vier"},
        {"ts": f"{week_day.isoformat()}T09:00:00", "words": 2, "text": "fuenf sechs"},
    ]
    log_file.write_text(
        "\n".join(json.dumps(entry) for entry in entries) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("core.word_logger.LOG_FILE", log_file)

    logger = word_logger.WordLogger()
    assert logger.get_stats() == {"today": 4, "week": 6, "total": 6}

    def fail_read_all():
        raise AssertionError("get_stats() should not reread the log file")

    monkeypatch.setattr(logger, "_read_all", fail_read_all)
    assert logger.get_stats() == {"today": 4, "week": 6, "total": 6}


def test_word_logger_updates_cached_stats_on_log(tmp_path, monkeypatch):
    log_file = tmp_path / "word_log.jsonl"
    monkeypatch.setattr("core.word_logger.LOG_FILE", log_file)
    monkeypatch.setattr(word_logger.threading, "Thread", _ImmediateThread)

    logger = word_logger.WordLogger()
    logger.log("eins zwei drei")
    logger.log("vier fuenf")

    assert logger.get_stats() == {"today": 5, "week": 5, "total": 5}

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_word_logger_calls_callback_after_write(tmp_path, monkeypatch):
    log_file = tmp_path / "word_log.jsonl"
    monkeypatch.setattr("core.word_logger.LOG_FILE", log_file)
    monkeypatch.setattr(word_logger.threading, "Thread", _ImmediateThread)

    written = []

    logger = word_logger.WordLogger()
    logger.log("eins zwei", on_written=written.append)

    assert log_file.exists()
    assert len(written) == 1
    assert written[0]["text"] == "eins zwei"


def test_word_logger_reset_clears_file_and_cache(tmp_path, monkeypatch):
    log_file = tmp_path / "word_log.jsonl"
    monkeypatch.setattr("core.word_logger.LOG_FILE", log_file)
    monkeypatch.setattr(word_logger.threading, "Thread", _ImmediateThread)

    logger = word_logger.WordLogger()
    logger.log("eins zwei drei")
    assert log_file.exists()

    logger.reset()

    assert logger.get_stats() == {"today": 0, "week": 0, "total": 0}
    assert log_file.exists() is False


def test_word_logger_stats_fall_back_to_text_word_count():
    today = date.today().isoformat()
    entries = [{"ts": f"{today}T09:00:00", "text": "eins zwei drei"}]

    assert word_logger.WordLogger._compute_stats(entries) == {
        "today": 3,
        "week": 3,
        "total": 3,
    }


def test_word_logger_week_stats_ignore_future_entries():
    today = date.today()
    future = today + timedelta(days=1)
    entries = [
        {"ts": f"{today.isoformat()}T09:00:00", "words": 3, "text": "a b c"},
        {"ts": f"{future.isoformat()}T09:00:00", "words": 8, "text": "future"},
    ]

    assert word_logger.WordLogger._compute_stats(entries) == {
        "today": 3,
        "week": 3,
        "total": 11,
    }


def test_word_logger_wpm_windows_fall_back_to_text_word_count():
    today = date.today().isoformat()
    entries = [{"ts": f"{today}T09:00:00", "text": "eins zwei drei", "duration_s": 60}]

    assert word_logger.WordLogger.compute_wpm_windows(entries)["today"] == 3


def test_word_logger_time_saved_windows_filter_rolling_periods():
    today = date.today()
    entries = [
        {
            "ts": f"{today.isoformat()}T09:00:00",
            "words": 90,
            "text": "today",
            "duration_s": 60,
        },
        {
            "ts": f"{(today - timedelta(days=6)).isoformat()}T09:00:00",
            "words": 90,
            "text": "week",
            "duration_s": 60,
        },
        {
            "ts": f"{(today - timedelta(days=29)).isoformat()}T09:00:00",
            "words": 90,
            "text": "month",
            "duration_s": 60,
        },
        {
            "ts": f"{(today - timedelta(days=30)).isoformat()}T09:00:00",
            "words": 90,
            "text": "all",
            "duration_s": 60,
        },
    ]

    windows = word_logger.WordLogger.compute_time_saved_windows(entries)

    assert windows["today"] == 1
    assert windows["7d"] == 2
    assert windows["30d"] == 3
    assert windows["all"] == 4


def test_word_logger_month_aliases_use_rolling_30_days():
    today = date.today()
    entries = [
        {"ts": f"{today.isoformat()}T09:00:00", "words": 10, "text": "today"},
        {
            "ts": f"{(today - timedelta(days=29)).isoformat()}T09:00:00",
            "words": 20,
            "text": "inside",
        },
        {
            "ts": f"{(today - timedelta(days=30)).isoformat()}T09:00:00",
            "words": 40,
            "text": "outside",
        },
    ]

    assert word_logger.WordLogger.compute_words_last_30_days(entries) == 30
    assert word_logger.WordLogger.compute_words_this_month(entries) == 30
    assert word_logger.WordLogger.compute_sessions_last_30_days(entries) == (2, 0.1)
    assert word_logger.WordLogger.compute_sessions_this_month(entries) == (2, 0.1)


def test_word_logger_period_change_compares_rolling_windows():
    today = date.today()
    entries = [
        {"ts": f"{today.isoformat()}T09:00:00", "words": 10, "text": "current"},
        {
            "ts": f"{(today - timedelta(days=7)).isoformat()}T09:00:00",
            "words": 4,
            "text": "previous",
        },
    ]

    assert word_logger.WordLogger.compute_period_change(entries, 7) == 150.0


def test_word_logger_period_change_requires_previous_window_data():
    today = date.today()
    entries = [{"ts": f"{today.isoformat()}T09:00:00", "words": 10, "text": "current"}]

    assert word_logger.WordLogger.compute_period_change(entries, 30) is None
