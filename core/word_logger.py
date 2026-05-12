"""
Wort-Logging: speichert jede erfolgreiche Transkription mit Zeitstempel.
Format: JSONL (eine JSON-Zeile pro Eintrag) für schnelles Anhängen.
Alle Operationen die Datei-I/O machen laufen in einem Hintergrund-Thread.
"""

import json
import threading
from datetime import datetime, timedelta, date
from pathlib import Path
from typing import Callable, Optional

LOG_FILE = Path.home() / ".voiceflow" / "word_log.jsonl"


def _entry_date(entry: dict) -> Optional[date]:
    try:
        return date.fromisoformat(entry["ts"][:10])
    except Exception:
        return None


def _entry_words(entry: dict) -> int:
    try:
        return int(entry.get("words", len(entry.get("text", "").split())))
    except Exception:
        return 0


class WordLogger:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._stats = {"today": 0, "week": 0, "total": 0}
        self._hydrate_stats()

    # ---------------------------------------------------------------- public

    def log(
        self,
        text: str,
        duration_s: Optional[float] = None,
        correction_ratio: Optional[float] = None,
        on_written: Optional[Callable[[dict], None]] = None,
    ) -> None:
        """Eintrag asynchron in Hintergrund-Thread schreiben."""
        words = len(text.split())
        if words == 0:
            return
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "words": words,
            "text": text,
        }
        if duration_s is not None and duration_s > 0:
            entry["duration_s"] = round(duration_s, 2)
        if correction_ratio is not None:
            entry["accuracy"] = round(correction_ratio, 4)
        self._update_stats_cache(entry)
        threading.Thread(
            target=self._append, args=(entry, on_written), daemon=True
        ).start()

    @staticmethod
    def compute_streak(entries: list) -> int:
        """Aufeinanderfolgende Tage mit mind. 1 Aufnahme, rückwärts ab heute."""
        days = set()
        today = date.today()
        for e in entries:
            d = _entry_date(e)
            if d and d <= today and _entry_words(e) > 0:
                days.add(d)
        streak = 0
        d = today
        while d in days:
            streak += 1
            d -= timedelta(days=1)
        return streak

    @staticmethod
    def compute_wpm(entries: list) -> int:
        """Durchschnittliche Wörter pro Minute über alle Aufnahmen mit duration_s."""
        total_words = sum(
            _entry_words(e) for e in entries if e.get("duration_s", 0) > 0
        )
        total_min = (
            sum(e["duration_s"] for e in entries if e.get("duration_s", 0) > 0) / 60
        )
        return round(total_words / total_min) if total_min > 0.5 else 0

    @staticmethod
    def compute_wpm_windows(entries: list) -> dict:
        """WPM für verschiedene Zeitfenster: all / today / week / day_record."""
        today = date.today()
        week_ago = today - timedelta(days=6)

        def _wpm(elist: list) -> int:
            tw = sum(_entry_words(e) for e in elist if e.get("duration_s", 0) > 0)
            tm = (
                sum(e.get("duration_s", 0) for e in elist if e.get("duration_s", 0) > 0)
                / 60
            )
            return round(tw / tm) if tm > 0.5 else 0

        entries_today = [e for e in entries if _entry_date(e) == today]
        entries_week = [
            e for e in entries if (d := _entry_date(e)) and week_ago <= d <= today
        ]

        # Tagesrekord: WPM des besten einzelnen Tages
        by_day: dict = {}
        for e in entries:
            d = _entry_date(e)
            if d and d <= today:
                by_day.setdefault(d, []).append(e)
        day_record = max((_wpm(v) for v in by_day.values()), default=0)

        return {
            "all": _wpm(entries),
            "today": _wpm(entries_today),
            "week": _wpm(entries_week),
            "day_record": day_record,
        }

    @staticmethod
    def compute_period_change(entries: list, days: int = 30) -> Optional[float]:
        """Prozentualer Unterschied: letzte `days` Tage vs. die `days` Tage davor.
        Gibt None zurück wenn keine Vorperioden-Daten vorhanden sind."""
        today = date.today()
        period_a_start = today - timedelta(days=days - 1)
        period_b_end = today - timedelta(days=days)
        period_b_start = today - timedelta(days=days * 2 - 1)
        this_words = last_words = 0
        for e in entries:
            d = _entry_date(e)
            if not d or d > today:
                continue
            if period_a_start <= d <= today:
                this_words += _entry_words(e)
            elif period_b_start <= d <= period_b_end:
                last_words += _entry_words(e)
        if last_words == 0:
            return None
        return round((this_words - last_words) / last_words * 100, 1)

    @staticmethod
    def compute_monthly_change(entries: list) -> Optional[float]:
        return WordLogger.compute_period_change(entries, 30)

    @staticmethod
    def compute_words_this_month(entries: list) -> int:
        """Kompatibilitätsalias für compute_words_last_30_days()."""
        return WordLogger.compute_words_last_30_days(entries)

    @staticmethod
    def compute_words_last_30_days(entries: list) -> int:
        """Wörter in den letzten 30 Tagen."""
        today = date.today()
        start = today - timedelta(days=29)
        total = 0
        for e in entries:
            d = _entry_date(e)
            if d and start <= d <= today:
                total += _entry_words(e)
        return total

    @staticmethod
    def compute_words_per_day(entries: list, n: int = 30) -> dict:
        """Wörter je Tag für die letzten n Tage. Gibt dict[date, int] zurück."""
        today = date.today()
        cutoff = today - timedelta(days=n - 1)
        result: dict = {}
        for e in entries:
            d = _entry_date(e)
            if d and cutoff <= d <= today:
                result[d] = result.get(d, 0) + _entry_words(e)
        return result

    @staticmethod
    def compute_longest_streak(entries: list) -> int:
        """Längste je erreichte Streak (aufeinanderfolgende Tage mit mind. 1 Aufnahme)."""
        days = set()
        for e in entries:
            d = _entry_date(e)
            if d and d <= date.today() and _entry_words(e) > 0:
                days.add(d)
        if not days:
            return 0
        sorted_days = sorted(days)
        best = cur = 1
        for i in range(1, len(sorted_days)):
            if sorted_days[i] - sorted_days[i - 1] == timedelta(days=1):
                cur += 1
                best = max(best, cur)
            else:
                cur = 1
        return best

    @staticmethod
    def compute_sessions_this_month(entries: list) -> tuple:
        """Kompatibilitätsalias für compute_sessions_last_30_days()."""
        return WordLogger.compute_sessions_last_30_days(entries)

    @staticmethod
    def compute_sessions_last_30_days(entries: list) -> tuple:
        """(Anzahl Sitzungen in den letzten 30 Tagen, Ø pro Tag)."""
        today = date.today()
        start = today - timedelta(days=29)
        period_entries = [
            e
            for e in entries
            if (d := _entry_date(e)) and start <= d <= today
        ]
        count = len(period_entries)
        avg = round(count / 30, 1)
        return (count, avg)

    @staticmethod
    def compute_avg_duration_s(entries: list) -> float:
        """Ø Sitzungsdauer in Sekunden über alle Einträge mit duration_s."""
        valid = [e["duration_s"] for e in entries if e.get("duration_s", 0) > 0]
        return sum(valid) / len(valid) if valid else 0.0

    @staticmethod
    def compute_max_session_words(entries: list) -> int:
        """Wörter in der längsten einzelnen Sitzung."""
        return max((_entry_words(e) for e in entries), default=0)

    @staticmethod
    def compute_time_saved(entries: list, typing_wpm: int = 45) -> float:
        """Eingesparte Minuten vs. typing_wpm auf Basis aller Einträge mit duration_s."""
        timed = [e for e in entries if e.get("duration_s", 0) > 0]
        total_words = sum(_entry_words(e) for e in timed)
        total_min_app = sum(e["duration_s"] for e in timed) / 60
        if total_min_app <= 0 or total_words == 0:
            return 0.0
        typing_min = total_words / typing_wpm
        return max(0.0, typing_min - total_min_app)

    @staticmethod
    def compute_time_saved_windows(entries: list, typing_wpm: int = 45) -> dict:
        """Eingesparte Minuten für today / 7d / 30d / all."""
        today = date.today()

        def _between(days: int) -> list:
            start = today - timedelta(days=days - 1)
            return [
                e
                for e in entries
                if (d := _entry_date(e)) and start <= d <= today
            ]

        return {
            "today": WordLogger.compute_time_saved(
                [e for e in entries if _entry_date(e) == today], typing_wpm
            ),
            "7d": WordLogger.compute_time_saved(_between(7), typing_wpm),
            "30d": WordLogger.compute_time_saved(_between(30), typing_wpm),
            "all": WordLogger.compute_time_saved(entries, typing_wpm),
        }

    @staticmethod
    def compute_accuracy(entries: list) -> Optional[float]:
        """Ø Genauigkeit (0–1) aus gespeicherten accuracy-Feldern; None wenn keine Daten."""
        vals = [e["accuracy"] for e in entries if "accuracy" in e]
        return sum(vals) / len(vals) if vals else None

    def get_stats(self) -> dict:
        """Gibt {'today': int, 'week': int, 'total': int} zurück."""
        with self._lock:
            return dict(self._stats)

    def reset(self) -> None:
        """Löscht die Log-Datei."""
        with self._lock:
            if LOG_FILE.exists():
                LOG_FILE.unlink()
            self._stats = {"today": 0, "week": 0, "total": 0}

    # ---------------------------------------------------------------- private

    def _append(
        self, entry: dict, on_written: Optional[Callable[[dict], None]] = None
    ) -> None:
        with self._lock:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if on_written is not None:
            try:
                on_written(entry)
            except Exception as exc:
                print(f"[WordLogger] on_written callback failed: {exc}")

    def _hydrate_stats(self) -> None:
        try:
            entries = self._read_all()
        except Exception:
            entries = []
        stats = self._compute_stats(entries)
        with self._lock:
            self._stats = stats

    def _read_all(self) -> list:
        if not LOG_FILE.exists():
            return []
        with self._lock:
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
        result = []
        for line in lines:
            line = line.strip()
            if line:
                try:
                    result.append(json.loads(line))
                except Exception:
                    pass
        return result

    @staticmethod
    def _compute_stats(entries: list) -> dict:
        today = date.today()
        week_ago = today - timedelta(days=6)
        total = week = day = 0

        for e in entries:
            w = _entry_words(e)
            total += w
            try:
                d = date.fromisoformat(e["ts"][:10])
                if week_ago <= d <= today:
                    week += w
                if d == today:
                    day += w
            except Exception:
                pass

        return {"today": day, "week": week, "total": total}

    def _update_stats_cache(self, entry: dict) -> None:
        words = int(entry.get("words", 0))
        if words <= 0:
            return
        try:
            entry_date = date.fromisoformat(str(entry["ts"])[:10])
        except Exception:
            return

        today = date.today()
        week_ago = today - timedelta(days=6)
        with self._lock:
            self._stats["total"] += words
            if entry_date >= week_ago:
                self._stats["week"] += words
            if entry_date == today:
                self._stats["today"] += words
