"""
Tests für die reinen Datenfunktionen in ui/history_window.py.
AppKit-abhängige UI-Klassen werden nicht importiert.
"""

import json
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch


# ── Imports der zu testenden Funktionen ──────────────────────────────────────

# AppKit nicht verfügbar in CI → nur Datenfunktionen testen
import sys
import types


# AppKit-Stub damit der Modul-Import nicht abstürzt
class _NSBase:
    """Minimale Basisklasse für AppKit-Stubs."""

    def alloc(self):
        return self

    def __getattr_(self, name):
        return MagicMock()


_NS_CLS = _NSBase()


def _make_appkit():
    stub = types.ModuleType("AppKit")
    base_cls = type("NSObject", (), {"alloc": classmethod(lambda cls: MagicMock())})
    view_cls = type("NSView", (base_cls,), {})
    stub.__dict__.update(
        {
            "NSObject": base_cls,
            "NSView": view_cls,
            "NSTextField": type("NSTextField", (base_cls,), {}),
            "NSWindow": type("NSWindow", (base_cls,), {}),
            "NSScrollView": type("NSScrollView", (base_cls,), {}),
            "NSButton": type("NSButton", (base_cls,), {}),
            "NSBezierPath": MagicMock(),
            "NSTrackingArea": type("NSTrackingArea", (base_cls,), {}),
            "NSPasteboard": MagicMock(),
            "NSColor": MagicMock(),
            "NSFont": MagicMock(),
            "NSCursor": MagicMock(),
            "NSApp": MagicMock(),
            "NSScreen": MagicMock(),
            "NSAppearance": MagicMock(),
            "NSNotificationCenter": MagicMock(),
            "NSOperationQueue": MagicMock(),
            "NSTextAlignmentLeft": 0,
            "NSTextAlignmentRight": 1,
            "NSTextAlignmentCenter": 2,
            "NSLineBreakByWordWrapping": 0,
            "NSLineBreakByTruncatingTail": 1,
            "NSViewWidthSizable": 2,
            "NSViewHeightSizable": 16,
            "NSViewMinXMargin": 1,
            "NSWindowStyleMaskTitled": 1,
            "NSWindowStyleMaskClosable": 2,
            "NSWindowStyleMaskResizable": 8,
            "NSWindowStyleMaskMiniaturizable": 4,
            "NSWindowStyleMaskFullSizeContentView": 32768,
            "NSBackingStoreBuffered": 2,
            "NSBezelStyleInline": 15,
            "NSBezelStyleRounded": 1,
            "NSTrackingMouseEnteredAndExited": 3,
            "NSTrackingActiveInActiveApp": 64,
            "NSCompositingOperationSourceOver": 2,
            "NSPasteboardTypeString": "public.utf8-plain-text",
            "NSScrollViewDidLiveScrollNotification": "NSScrollViewDidLiveScroll",
            "NSWindowDidResizeNotification": "NSWindowDidResize",
            "NSAppearanceNameDarkAqua": "NSAppearanceNameDarkAqua",
            "NSFontWeightBold": 0.62,
            "NSFontWeightSemibold": 0.3,
            "NSFontWeightMedium": 0.23,
            "NSFontWeightRegular": 0.0,
            "NSMakeSize": lambda w, h: (w, h),
            "NSMakePoint": lambda x, y: (x, y),
            "NSRectFill": lambda r: None,
            "NSRectFillUsingOperation": lambda r, op: None,
        }
    )
    return stub


def _make_objc():
    stub = types.ModuleType("objc")
    stub.super = lambda cls, obj: MagicMock()
    return stub


def _make_foundation():
    stub = types.ModuleType("Foundation")
    stub.NSMakeRect = lambda x, y, w, h: (x, y, w, h)
    stub.NSMakePoint = lambda x, y: (x, y)
    stub.NSMakeSize = lambda w, h: (w, h)
    stub.NSOperationQueue = MagicMock()
    stub.NSFullUserName = MagicMock(return_value="Eduard Munt")
    return stub


sys.modules["AppKit"] = _make_appkit()
sys.modules["objc"] = _make_objc()
sys.modules["Foundation"] = _make_foundation()


from ui.history_window import (  # noqa: E402
    GREETING_H,
    HERO_H,
    PAD,
    ROW_H,
    ROW_H_EXP,
    STATS_W,
    TITLE_BAR_PAD,
    WIN_H,
    WIN_W,
    _compute_analytics,
    _compute_productive_hours,
    _compute_stats,
    _compute_wpm_trend,
    _date_header,
    _fmt,
    _group_by_date,
    _period_change_badge,
    _read_entries,
)


# ── Layout-Konstanten ─────────────────────────────────────────────────────────


def test_window_dimensions():
    assert WIN_W == 1060
    assert WIN_H == 720


def test_stats_sidebar_fits_window():
    assert STATS_W == 230
    assert STATS_W < WIN_W
    assert STATS_W + PAD * 2 <= WIN_W


def test_title_bar_pad_positive():
    assert TITLE_BAR_PAD > 0


def test_greeting_starts_below_title_bar():
    assert TITLE_BAR_PAD >= 28


def test_row_expanded_larger_than_normal():
    assert ROW_H_EXP > ROW_H


def test_hero_and_greeting_fit():
    assert TITLE_BAR_PAD + HERO_H + GREETING_H < WIN_H


# ── _fmt ─────────────────────────────────────────────────────────────────────


def test_fmt_zero():
    assert _fmt(0) == "0"


def test_fmt_thousands():
    assert _fmt(1000) == "1.000"


def test_fmt_large():
    assert _fmt(42180) == "42.180"


def test_fmt_small():
    assert _fmt(42) == "42"


# ── _date_header ──────────────────────────────────────────────────────────────


def test_date_header_today():
    assert _date_header(date.today()) == "Heute"


def test_date_header_yesterday():
    assert _date_header(date.today() - timedelta(1)) == "Gestern"


def test_date_header_other():
    d = date(2026, 1, 15)
    result = _date_header(d)
    assert "15" in result
    assert "2026" in result


# ── _compute_stats ────────────────────────────────────────────────────────────


def _entry(ts: str, text: str) -> dict:
    return {"ts": ts, "text": text}


def test_compute_stats_empty():
    stats = _compute_stats([])
    assert stats == {"today": 0, "week": 0, "total": 0}


def test_compute_stats_today_only():
    today_str = date.today().isoformat() + "T09:00:00"
    entries = [_entry(today_str, "eins zwei drei")]
    stats = _compute_stats(entries)
    assert stats["today"] == 3
    assert stats["week"] == 3
    assert stats["total"] == 3


def test_compute_stats_this_week():
    today = date.today()
    three_days_ago = (today - timedelta(3)).isoformat() + "T10:00:00"
    entries = [_entry(three_days_ago, "a b c d e")]
    stats = _compute_stats(entries)
    assert stats["today"] == 0
    assert stats["week"] == 5
    assert stats["total"] == 5


def test_compute_stats_older_than_week():
    old_date = (date.today() - timedelta(10)).isoformat() + "T10:00:00"
    entries = [_entry(old_date, "x y z")]
    stats = _compute_stats(entries)
    assert stats["today"] == 0
    assert stats["week"] == 0
    assert stats["total"] == 3


def test_compute_wpm_trend_compares_current_14_day_average_with_previous_window():
    today = date.today()
    previous = {
        "ts": (today - timedelta(20)).isoformat() + "T09:00:00",
        "words": 60,
        "duration_s": 60,
    }
    current_old = {
        "ts": (today - timedelta(13)).isoformat() + "T09:00:00",
        "words": 90,
        "duration_s": 60,
    }
    current_new = {
        "ts": today.isoformat() + "T09:00:00",
        "words": 150,
        "duration_s": 60,
    }

    trend = _compute_wpm_trend([previous, current_old, current_new])

    assert len(trend["points"]) == 14
    assert trend["current"] == 120
    assert trend["previous"] == 60
    assert trend["delta_wpm"] == 60
    assert trend["delta_pct"] == 100


def test_compute_wpm_trend_without_previous_window_has_no_comparison():
    today = date.today()
    current = {
        "ts": today.isoformat() + "T09:00:00",
        "words": 150,
        "duration_s": 60,
    }

    trend = _compute_wpm_trend([current])

    assert trend["current"] == 150
    assert trend["previous"] == 0
    assert trend["delta_wpm"] == 0
    assert trend["delta_pct"] is None


def test_compute_wpm_trend_ignores_zero_wpm_entries_without_shortening_window():
    today = date.today()
    previous_zero = {
        "ts": (today - timedelta(20)).isoformat() + "T09:00:00",
        "words": 0,
        "duration_s": 60,
    }
    previous = {
        "ts": (today - timedelta(19)).isoformat() + "T09:00:00",
        "words": 60,
        "duration_s": 60,
    }
    current_zero = {
        "ts": (today - timedelta(1)).isoformat() + "T09:00:00",
        "words": 0,
        "duration_s": 60,
    }
    current = {
        "ts": today.isoformat() + "T09:00:00",
        "words": 120,
        "duration_s": 60,
    }

    trend = _compute_wpm_trend([previous_zero, previous, current_zero, current])

    assert len(trend["points"]) == 14
    assert trend["points"][-2][1] == 0
    assert trend["current"] == 120
    assert trend["previous"] == 60
    assert trend["delta_wpm"] == 60
    assert trend["delta_pct"] == 100


def test_compute_productive_hours_returns_top_hours_chronologically():
    entries = [
        {"ts": "2026-04-21T09:15:00", "words": 100, "text": ""},
        {"ts": "2026-04-21T14:30:00", "words": 220, "text": ""},
        {"ts": "2026-04-22T09:45:00", "words": 70, "text": ""},
        {"ts": "2026-04-22T08:45:00", "words": 20, "text": ""},
    ]

    hours = _compute_productive_hours(entries, limit=2)

    assert [row["hour"] for row in hours["rows"]] == [9, 14]
    assert [row["words"] for row in hours["rows"]] == [170, 220]
    assert hours["max_words"] == 220


def test_compute_productive_hours_supports_all_non_empty_hours():
    today = date.today()
    entries = [
        {"ts": today.isoformat() + "T00:15:00", "words": 10, "text": ""},
        {"ts": today.isoformat() + "T23:30:00", "words": 40, "text": ""},
        {"ts": today.isoformat() + "T12:45:00", "words": 20, "text": ""},
    ]

    hours = _compute_productive_hours(entries)

    assert [row["label"] for row in hours["rows"]] == ["00-01", "12-13", "23-24"]
    assert [row["words"] for row in hours["rows"]] == [10, 20, 40]
    assert hours["max_words"] == 40


def test_compute_productive_hours_filters_by_period():
    today = date.today()
    entries = [
        {"ts": today.isoformat() + "T10:15:00", "words": 100, "text": ""},
        {
            "ts": (today - timedelta(days=6)).isoformat() + "T11:15:00",
            "words": 70,
            "text": "",
        },
        {
            "ts": (today - timedelta(days=7)).isoformat() + "T12:15:00",
            "words": 40,
            "text": "",
        },
    ]

    today_hours = _compute_productive_hours(entries, "today")
    week_hours = _compute_productive_hours(entries, "7d")

    assert [row["hour"] for row in today_hours["rows"]] == [10]
    assert [row["hour"] for row in week_hours["rows"]] == [10, 11]


def test_compute_stats_uses_words_field_if_present():
    today_str = date.today().isoformat() + "T09:00:00"
    entries = [{"ts": today_str, "text": "nur ein Wort", "words": 99}]
    stats = _compute_stats(entries)
    assert stats["today"] == 99
    assert stats["total"] == 99


def test_compute_stats_mixed():
    today = date.today()
    entries = [
        _entry(today.isoformat() + "T08:00:00", "a b"),
        _entry((today - timedelta(2)).isoformat() + "T08:00:00", "c d e"),
        _entry((today - timedelta(10)).isoformat() + "T08:00:00", "f"),
    ]
    stats = _compute_stats(entries)
    assert stats["today"] == 2
    assert stats["week"] == 5
    assert stats["total"] == 6


def test_compute_stats_week_ignores_future_entries():
    today = date.today()
    entries = [
        {"ts": today.isoformat() + "T08:00:00", "words": 2, "text": "a b"},
        {
            "ts": (today + timedelta(days=1)).isoformat() + "T08:00:00",
            "words": 5,
            "text": "future words",
        },
    ]
    stats = _compute_stats(entries)
    assert stats["today"] == 2
    assert stats["week"] == 2
    assert stats["total"] == 7


def test_compute_analytics_uses_text_fallback_for_dashboard_kpis():
    today = date.today()
    entries = [
        {"ts": today.isoformat() + "T08:00:00", "text": "eins zwei drei"},
        {
            "ts": (today - timedelta(days=1)).isoformat() + "T08:00:00",
            "text": "vier fuenf",
            "duration_s": 60,
        },
        {
            "ts": (today - timedelta(days=30)).isoformat() + "T08:00:00",
            "text": "alt ausserhalb",
        },
    ]

    analytics = _compute_analytics(entries)

    assert analytics["total"] == 7
    assert analytics["today"] == 3
    assert analytics["week"] == 5
    assert analytics["month"] == 5
    assert analytics["period_30d"] == 5
    assert analytics["words_per_day"][today] == 3
    assert analytics["entries_by_day"][today][0]["text"] == "eins zwei drei"


def test_period_change_badge_uses_neutral_copy_without_previous_period():
    assert _period_change_badge(None) == ("Erste 30T", "neutral")


def test_period_change_badge_formats_positive_negative_and_zero_changes():
    assert _period_change_badge(368.2) == ("↑ +368% 30T", "positive")
    assert _period_change_badge(-12.4) == ("↓ -12% 30T", "negative")
    assert _period_change_badge(0.4) == ("±0% 30T", "neutral")


# ── _group_by_date ────────────────────────────────────────────────────────────


def test_group_by_date_single():
    entries = [_entry("2026-04-21T10:00:00", "text")]
    groups = _group_by_date(entries)
    assert len(groups) == 1
    assert groups[0][0] == date(2026, 4, 21)
    assert len(groups[0][1]) == 1


def test_group_by_date_same_day():
    entries = [
        _entry("2026-04-21T09:00:00", "eins"),
        _entry("2026-04-21T10:00:00", "zwei"),
    ]
    groups = _group_by_date(entries)
    assert len(groups) == 1
    assert len(groups[0][1]) == 2


def test_group_by_date_two_days():
    entries = [
        _entry("2026-04-21T09:00:00", "heute"),
        _entry("2026-04-20T09:00:00", "gestern"),
    ]
    groups = _group_by_date(entries)
    assert len(groups) == 2
    assert groups[0][0] == date(2026, 4, 21)
    assert groups[1][0] == date(2026, 4, 20)


def test_group_by_date_order_preserved():
    entries = [
        _entry("2026-04-21T10:00:00", "c"),
        _entry("2026-04-21T09:00:00", "b"),
        _entry("2026-04-20T10:00:00", "a"),
    ]
    groups = _group_by_date(entries)
    assert groups[0][0] == date(2026, 4, 21)
    assert len(groups[0][1]) == 2


# ── _read_entries ─────────────────────────────────────────────────────────────


def test_read_entries_missing_file():
    with patch(
        "ui.history_window.LOG_FILE", Path("/nonexistent/path/does_not_exist.jsonl")
    ):
        result = _read_entries()
    assert result == []


def test_read_entries_reads_and_reverses():
    entries = [
        {"ts": "2026-04-20T09:00:00", "text": "erster"},
        {"ts": "2026-04-21T10:00:00", "text": "zweiter"},
    ]
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")
        tmp = Path(f.name)

    with patch("ui.history_window.LOG_FILE", tmp):
        result = _read_entries()

    tmp.unlink()
    assert len(result) == 2
    # reversed: letzter Eintrag zuerst
    assert result[0]["text"] == "zweiter"
    assert result[1]["text"] == "erster"


def test_read_entries_skips_malformed_lines():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        f.write(json.dumps({"ts": "2026-04-21T10:00:00", "text": "gut"}) + "\n")
        f.write("kein json {\n")
        f.write(json.dumps({"ts": "2026-04-21T11:00:00", "text": "auch gut"}) + "\n")
        tmp = Path(f.name)

    with patch("ui.history_window.LOG_FILE", tmp):
        result = _read_entries()

    tmp.unlink()
    assert len(result) == 2


def test_read_entries_skips_empty_lines():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        f.write("\n")
        f.write(json.dumps({"ts": "2026-04-21T10:00:00", "text": "text"}) + "\n")
        f.write("   \n")
        tmp = Path(f.name)

    with patch("ui.history_window.LOG_FILE", tmp):
        result = _read_entries()

    tmp.unlink()
    assert len(result) == 1
