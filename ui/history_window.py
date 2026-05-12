"""
Verlauf-Fenster: Transkriptions-Historie aus ~/.voiceflow/word_log.jsonl.

Design: Void Signal — near-black (0.04, 0.04, 0.06), Violet als Aufnahme-Akzent,
Sky Blue als Daten-Akzent, kühles Off-White.

Layout:
  ┌─────────────────────────────────────────┬──────────────┐
  │  Greeting + Hero-Card                   │              │
  │  ─────────────────────────────────────  │  Stats       │
  │  Datumsgrupierte Transkriptionsliste    │  Sidebar     │
  │                                         │              │
  └─────────────────────────────────────────┴──────────────┘
"""

import json
from datetime import datetime, date, timedelta
from pathlib import Path

import AppKit
import objc
from Foundation import NSMakeRect, NSMakePoint, NSMakeSize, NSOperationQueue

LOG_FILE = Path.home() / ".voiceflow" / "word_log.jsonl"
PAGE_SIZE = 15
PREVIEW_CHARS = 80
WIN_W = 1060
WIN_H = 720
STATS_W = 230
PAD = 20
TIME_W = 46
ROW_H = 40
ROW_H_EXP = 110
HEADER_H = 32
FONT_SIZE = 12.5
HERO_H = 100
GREETING_H = 50
TITLE_BAR_PAD = 36

# Analytics-Dashboard
ANALYTICS_PAD = 20
CARD_GAP = 12
CARD_RADIUS = 8
ROW1_H = 200
ROW2_H = 230
ROW3_H = 110
MAX_WPM = 200
AVG_TYPING_WPM = 45
PRODUCTIVE_HOUR_PERIODS = ("today", "7d", "30d", "all")
PRODUCTIVE_HOUR_PERIOD_LABELS = ("Heute", "7T", "30T", "Gesamt")


def _on_main(fn):
    NSOperationQueue.mainQueue().addOperationWithBlock_(fn)


# ── Farbpalette ───────────────────────────────────────────────────────────────


def _c_bg():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.04, 0.04, 0.06, 1.0)


def _c_bg_sub():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.03, 0.03, 0.05, 1.0)


def _c_card():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.07, 0.07, 0.10, 1.0)


def _c_text():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.87, 0.90, 0.95, 1.0)


def _c_sub():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.48, 0.50, 0.56, 1.0)


def _c_ter():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.28, 0.30, 0.36, 1.0)


def _c_sep():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.05)


def _c_border():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.08)


def _c_blue():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.40, 0.80, 1.0, 1.0)


def _c_violet():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.72, 0.50, 1.0, 1.0)


def _c_violet_dim():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.72, 0.50, 1.0, 0.12)


def _c_hover():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.04)


def _c_press():
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.72, 0.50, 1.0, 0.07)


# ── Hilfsfunktionen ───────────────────────────────────────────────────────────


class _FlippedView(AppKit.NSView):
    def isFlipped(self):
        return True


def _label(
    text,
    frame,
    *,
    font=None,
    color=None,
    align=AppKit.NSTextAlignmentLeft,
    wrap=False,
    lines=1,
):
    f = AppKit.NSTextField.alloc().initWithFrame_(frame)
    f.setEditable_(False)
    f.setSelectable_(False)
    f.setBordered_(False)
    f.setDrawsBackground_(False)
    f.setStringValue_(text)
    f.setAlignment_(align)
    if wrap:
        f.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        f.setMaximumNumberOfLines_(lines)
    else:
        f.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    if font:
        f.setFont_(font)
    if color:
        f.setTextColor_(color)
    return f


def _sep_line(frame):
    line = AppKit.NSView.alloc().initWithFrame_(frame)
    line.setWantsLayer_(True)
    line.layer().setBackgroundColor_(_c_sep().CGColor())
    return line


def _date_header(d: date) -> str:
    today = date.today()
    if d == today:
        return "Heute"
    if d == today - timedelta(1):
        return "Gestern"
    return d.strftime("%-d. %B %Y")


def _read_entries() -> list:
    if not LOG_FILE.exists():
        return []
    entries = []
    try:
        with open(LOG_FILE, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return list(reversed(entries))


def _entry_date(entry: dict):
    try:
        return date.fromisoformat(entry["ts"][:10])
    except Exception:
        return None


def _entry_local_datetime(entry: dict):
    try:
        dt = datetime.fromisoformat(entry["ts"])
    except Exception:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.replace(tzinfo=None)


def _entry_words(entry: dict) -> int:
    try:
        return int(entry.get("words", len(entry.get("text", "").split())))
    except Exception:
        return 0


def _compute_stats(all_entries: list) -> dict:
    today = date.today()
    week_ago = today - timedelta(days=6)
    total = week = day = 0
    for e in all_entries:
        w = _entry_words(e)
        total += w
        d = _entry_date(e)
        if not d:
            continue
        if week_ago <= d <= today:
            week += w
        if d == today:
            day += w
    return {"today": day, "week": week, "total": total}


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _group_by_date(entries: list) -> list:
    groups, order = {}, []
    for e in entries:
        try:
            d = date.fromisoformat(e["ts"][:10])
        except Exception:
            d = date.today()
        if d not in groups:
            groups[d] = []
            order.append(d)
        groups[d].append(e)
    return [(d, groups[d]) for d in order]


def _user_first_name() -> str:
    try:
        from Foundation import NSFullUserName

        full = NSFullUserName()
        if full:
            return full.split()[0]
    except Exception:
        pass
    try:
        import os

        return os.environ.get("USER", "there").capitalize()
    except Exception:
        return "there"


# ── Klickbare Zeile ────────────────────────────────────────────────────────────


class _RowView(AppKit.NSView):
    def initWithFullText_(self, full_text):
        self = objc.super(_RowView, self).initWithFrame_(NSMakeRect(0, 0, 0, 0))
        if self is None:
            return None
        self._full_text = full_text
        self._hovered = False
        self._pressed = False
        self._tracking = None
        return self

    def drawRect_(self, rect):
        if self._pressed:
            color = _c_press()
        elif self._hovered:
            color = _c_hover()
        else:
            AppKit.NSColor.clearColor().set()
            AppKit.NSRectFill(self.bounds())
            return
        b = self.bounds()
        AppKit.NSRectFillUsingOperation(b, AppKit.NSCompositingOperationSourceOver)
        color.set()
        AppKit.NSRectFill(b)

    def updateTrackingAreas(self):
        objc.super(_RowView, self).updateTrackingAreas()
        if self._tracking:
            self.removeTrackingArea_(self._tracking)
        self._tracking = (
            AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
                self.bounds(),
                AppKit.NSTrackingMouseEnteredAndExited
                | AppKit.NSTrackingActiveInActiveApp,
                self,
                None,
            )
        )
        self.addTrackingArea_(self._tracking)

    def mouseEntered_(self, _e):
        self._hovered = True
        self.setNeedsDisplay_(True)

    def mouseExited_(self, _e):
        self._hovered = False
        self._pressed = False
        self.setNeedsDisplay_(True)

    def resetHover(self):
        if self._hovered or self._pressed:
            self._hovered = False
            self._pressed = False
            self.setNeedsDisplay_(True)

    def mouseDown_(self, _e):
        self._pressed = True
        self.setNeedsDisplay_(True)

    def mouseUp_(self, _e):
        if self._pressed and self._hovered:
            pb = AppKit.NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(self._full_text, AppKit.NSPasteboardTypeString)
        self._pressed = False
        self.setNeedsDisplay_(True)

    def resetCursorRects(self):
        self.addCursorRect_cursor_(self.bounds(), AppKit.NSCursor.pointingHandCursor())


# ── ObjC-Controller ───────────────────────────────────────────────────────────


class _HistoryController(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_HistoryController, self).init()
        if self is None:
            return None
        self._owner = owner
        return self

    def loadMore_(self, _sender):
        o = self._owner
        o._shown = min(o._shown + PAGE_SIZE, len(o._entries))
        o._scroll_to_top = False
        _on_main(o._render)

    def toggleExpand_(self, sender):
        o = self._owner
        idx = sender.tag()
        if idx in o._expanded:
            o._expanded.discard(idx)
        else:
            o._expanded.add(idx)
        o._scroll_to_top = False
        _on_main(o._render)

    def windowDidResize_(self, _n):
        self._owner._scroll_to_top = False
        _on_main(self._owner._render)

    def scrollViewDidScroll_(self, _n):
        for v in self._owner._subviews:
            if isinstance(v, _RowView):
                v.resetHover()

    def switchTab_(self, sender):
        _on_main(lambda: self._owner._switch_tab(sender.tag()))

    def switchWordsPeriod_(self, sender):
        days = 7 if sender.selectedSegment() == 0 else 30
        self._owner._kpi_period = days
        _on_main(self._owner._render_analytics)

    def switchTimeSavedPeriod_(self, sender):
        periods = ("today", "7d", "30d", "all")
        idx = sender.selectedSegment()
        if 0 <= idx < len(periods):
            self._owner._time_saved_period = periods[idx]
            _on_main(self._owner._render_analytics)

    def switchProductiveHoursPeriod_(self, sender):
        idx = sender.selectedSegment()
        if 0 <= idx < len(PRODUCTIVE_HOUR_PERIODS):
            self._owner._productive_hours_period = PRODUCTIVE_HOUR_PERIODS[idx]
            _on_main(self._owner._render_analytics)

    def windowDidResizeAnalytics_(self, _n):
        if self._owner._active_tab == 1:
            self._owner._scroll_to_top = False
            _on_main(self._owner._render_analytics)


# ── Hero-Card ─────────────────────────────────────────────────────────────────


class _HeroCardView(AppKit.NSView):
    """Dunkle Card oben mit Waveform-Dekoration + Shortcut-Hinweis."""

    def drawRect_(self, rect):
        w = self.bounds().size.width
        h = self.bounds().size.height

        # Hintergrund
        AppKit.NSColor.colorWithRed_green_blue_alpha_(0.07, 0.07, 0.11, 1.0).setFill()
        path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            self.bounds(), 8, 8
        )
        path.fill()

        # Waveform-Balken (dekorativ, rechts)
        bar_heights = [8, 18, 6, 28, 14, 36, 10, 30, 12, 22, 8, 16, 20, 10, 14]
        bw, bg = 3, 4
        total_w = len(bar_heights) * bw + (len(bar_heights) - 1) * bg
        start_x = w - total_w - 28
        AppKit.NSColor.colorWithRed_green_blue_alpha_(0.72, 0.50, 1.0, 0.18).setFill()
        for i, bh in enumerate(bar_heights):
            bx = start_x + i * (bw + bg)
            by = (h - bh) / 2.0
            bp = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(bx, by, bw, bh), 1.5, 1.5
            )
            bp.fill()

        # Border
        AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.07).setStroke()
        path.setLineWidth_(0.5)
        path.stroke()


def _build_hero_card(parent: AppKit.NSView, x: float, y: float, w: float) -> float:
    """Baut die Hero-Card und gibt die Höhe zurück."""
    card = _HeroCardView.alloc().initWithFrame_(NSMakeRect(x, y, w, HERO_H))
    card.setAutoresizingMask_(AppKit.NSViewWidthSizable)

    # Titel
    title = _label(
        "Starte dein nächstes Diktat",
        NSMakeRect(PAD, HERO_H - 36, w - PAD * 2 - 120, 18),
        font=AppKit.NSFont.systemFontOfSize_weight_(13.5, AppKit.NSFontWeightSemibold),
        color=AppKit.NSColor.colorWithRed_green_blue_alpha_(0.87, 0.90, 0.95, 1.0),
    )
    card.addSubview_(title)

    # Subtitle
    subtitle = _label(
        "VoiceFlow transkribiert lokal — kein Cloud, kein API-Key.",
        NSMakeRect(PAD, HERO_H - 56, w - PAD * 2 - 120, 14),
        font=AppKit.NSFont.systemFontOfSize_(11.5),
        color=AppKit.NSColor.colorWithRed_green_blue_alpha_(0.48, 0.50, 0.56, 1.0),
    )
    card.addSubview_(subtitle)

    # Shortcut-Zeile
    hint = _label(
        "Halte gedrückt:",
        NSMakeRect(PAD, 16, 90, 14),
        font=AppKit.NSFont.systemFontOfSize_(11.0),
        color=AppKit.NSColor.colorWithRed_green_blue_alpha_(0.48, 0.50, 0.56, 1.0),
    )
    card.addSubview_(hint)

    _add_key_pill(card, "fn", PAD + 92, 12, 28, 22)
    _add_key_pill(card, "+ ⇧ Shift", PAD + 92 + 32, 12, 72, 22)

    parent.addSubview_(card)
    return HERO_H


def _add_key_pill(parent, text: str, x: float, y: float, w: float, h: float) -> None:
    bg = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
    bg.setWantsLayer_(True)
    bg.layer().setCornerRadius_(5)
    bg.layer().setBackgroundColor_(
        AppKit.NSColor.colorWithRed_green_blue_alpha_(0.12, 0.12, 0.17, 1.0).CGColor()
    )
    bg.layer().setBorderWidth_(0.5)
    bg.layer().setBorderColor_(
        AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.10).CGColor()
    )
    lbl = _label(
        text,
        NSMakeRect(0, (h - 14) / 2, w, 14),
        font=AppKit.NSFont.systemFontOfSize_weight_(10.5, AppKit.NSFontWeightMedium),
        color=AppKit.NSColor.colorWithRed_green_blue_alpha_(0.87, 0.90, 0.95, 1.0),
        align=AppKit.NSTextAlignmentCenter,
    )
    bg.addSubview_(lbl)
    parent.addSubview_(bg)


# ── Stats-Sidebar ─────────────────────────────────────────────────────────────


def _build_stats_sidebar(parent_view, height: float) -> AppKit.NSView:
    x = WIN_W - STATS_W
    sv = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(x, 0, STATS_W, height))
    sv.setWantsLayer_(True)
    sv.layer().setBackgroundColor_(_c_bg_sub().CGColor())
    sv.setAutoresizingMask_(AppKit.NSViewMinXMargin | AppKit.NSViewHeightSizable)

    left_line = _sep_line(NSMakeRect(0, 0, 1, height))
    left_line.setAutoresizingMask_(AppKit.NSViewHeightSizable)
    sv.addSubview_(left_line)

    parent_view.addSubview_(sv)
    return sv


def _render_stats_content(sv: AppKit.NSView, stats: dict) -> None:
    """Füllt die Stats-Sidebar mit Werten."""
    for sub in list(sv.subviews()):
        if sub.frame().size.width != 1:
            sub.removeFromSuperview()

    sw = STATS_W
    sh = sv.frame().size.height if sv.frame().size.height > 0 else WIN_H
    pad = PAD

    # Sidebar ist NICHT-FLIPPED: y=0 ist unten, höhere y-Werte = höher auf dem Bildschirm.
    # Damit "total words" oben erscheint, muss es den höchsten y-Wert haben (i=2).
    stat_items = [
        (_fmt(stats["today"]), "today"),
        (_fmt(stats["week"]), "last 7 days"),
        (_fmt(stats["total"]), "total words"),
    ]

    # Stats-Card (abgerundeter Bereich oben)
    card_h = min(sh * 0.60, 300)
    card_y = sh - card_h - pad
    card_bg = AppKit.NSView.alloc().initWithFrame_(
        NSMakeRect(pad - 4, card_y, sw - pad * 2 + 8, card_h)
    )
    card_bg.setWantsLayer_(True)
    card_bg.layer().setCornerRadius_(10)
    card_bg.layer().setBackgroundColor_(
        AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.02).CGColor()
    )
    card_bg.layer().setBorderWidth_(0.5)
    card_bg.layer().setBorderColor_(
        AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.06).CGColor()
    )
    sv.addSubview_(card_bg)

    item_h = card_h / len(stat_items)
    num_font = AppKit.NSFont.systemFontOfSize_weight_(36, AppKit.NSFontWeightBold)
    lbl_font = AppKit.NSFont.systemFontOfSize_(11.5)
    num_h = 46
    avail_w = sw - pad * 2

    for i, (value, caption) in enumerate(stat_items):
        iy = card_y + i * item_h

        if i > 0:
            sep = _sep_line(NSMakeRect(pad, iy, sw - pad * 2, 1))
            sv.addSubview_(sep)

        # Mindestbreite 80px verhindert Abschneiden bei einstelligen Zahlen (36pt bold).
        num_w = max(len(value) * 21 + 8, 80)
        num_w = min(num_w, int(avail_w * 0.68))
        lbl_w = avail_w - num_w - 8
        base_y = iy + (item_h - num_h) / 2

        num_lbl = _label(
            value,
            NSMakeRect(pad, base_y, num_w, num_h),
            font=num_font,
            color=_c_text(),
        )
        sv.addSubview_(num_lbl)

        cap_lbl = _label(
            caption,
            NSMakeRect(pad + num_w + 8, base_y + 4, lbl_w, num_h - 8),
            font=lbl_font,
            color=_c_sub(),
            wrap=True,
            lines=2,
        )
        sv.addSubview_(cap_lbl)

    # Model-Info unterhalb — ebenfalls umgekehrt (Modell hat höchstes y → erscheint oben).
    info_items = [
        ("Enhancement", "Soft"),
        ("Profil", "Balanced"),
        ("Sprache", "Auto"),
        ("Modell", "medium"),
    ]
    info_y = pad
    info_fnt = AppKit.NSFont.systemFontOfSize_(11.0)
    for k, v in info_items:
        key_lbl = _label(
            k,
            NSMakeRect(pad, info_y, sw // 2 - 4, 14),
            font=info_fnt,
            color=_c_ter(),
        )
        val_lbl = _label(
            v,
            NSMakeRect(sw // 2 + 4, info_y, sw // 2 - pad, 14),
            font=info_fnt,
            color=_c_sub(),
            align=AppKit.NSTextAlignmentRight,
        )
        sv.addSubview_(key_lbl)
        sv.addSubview_(val_lbl)
        info_y += 20


# ── Analytics-Hilfsfunktionen ─────────────────────────────────────────────────


def _word_count_context(n: int) -> str:
    if n < 2_000:
        return "einem langen Artikel"
    if n < 10_000:
        return "einer Kurzgeschichte"
    if n < 40_000:
        return "einem Sachbuch-Kapitel"
    if n < 80_000:
        return "einem Sachbuch"
    return "einem Roman"


def _fmt_duration(seconds: float) -> str:
    if seconds <= 0:
        return "—"
    m = int(seconds) // 60
    s = int(seconds) % 60
    return f"{m}:{s:02d}"


def _typing_speed_gain(wpm: int) -> int:
    if wpm <= 0:
        return 0
    return round((wpm / AVG_TYPING_WPM - 1) * 100)


def _fmt_time_saved(minutes: float) -> str:
    if minutes <= 0:
        return "0m"
    total = int(minutes)
    h, m = total // 60, total % 60
    if h > 0:
        return f"{h}h {m:02d}m" if m > 0 else f"{h}h"
    return f"{m}m"


def _compute_wpm_trend(entries: list, days: int = 14) -> dict:
    today = date.today()
    start = today - timedelta(days=days - 1)
    previous_start = start - timedelta(days=days)
    previous_end = start - timedelta(days=1)
    by_day: dict = {}
    current_totals = {"words": 0, "duration_s": 0.0}
    previous_totals = {"words": 0, "duration_s": 0.0}
    for e in entries:
        d = _entry_date(e)
        duration = float(e.get("duration_s", 0) or 0)
        if not d or d < previous_start or d > today or duration <= 0:
            continue
        words = _entry_words(e)
        if words <= 0:
            continue
        if start <= d <= today:
            bucket = by_day.setdefault(d, {"words": 0, "duration_s": 0.0})
            bucket["words"] += words
            bucket["duration_s"] += duration
            current_totals["words"] += words
            current_totals["duration_s"] += duration
        elif previous_start <= d <= previous_end:
            previous_totals["words"] += words
            previous_totals["duration_s"] += duration

    points = []
    for i in range(days):
        d = start + timedelta(days=i)
        bucket = by_day.get(d, {"words": 0, "duration_s": 0.0})
        minutes = bucket["duration_s"] / 60
        wpm = round(bucket["words"] / minutes) if minutes > 0 else 0
        points.append((d, wpm))

    def _average_wpm(totals: dict) -> int:
        minutes = totals["duration_s"] / 60
        return round(totals["words"] / minutes) if minutes > 0 else 0

    current = _average_wpm(current_totals)
    previous = _average_wpm(previous_totals)
    has_comparison = previous > 0 and current > 0
    delta = current - previous if has_comparison else 0
    pct = round(delta / previous * 100) if has_comparison else None
    return {
        "points": points,
        "current": current,
        "previous": previous,
        "delta_wpm": delta,
        "delta_pct": pct,
    }


def _productive_hours_start_date(period: str, today: date) -> date | None:
    if period == "today":
        return today
    if period == "7d":
        return today - timedelta(days=6)
    if period == "30d":
        return today - timedelta(days=29)
    return None


def _compute_productive_hours(
    entries: list, period: str = "all", limit: int | None = None
) -> dict:
    if period not in PRODUCTIVE_HOUR_PERIODS:
        period = "all"
    today = date.today()
    start = _productive_hours_start_date(period, today)
    totals = {h: 0 for h in range(24)}
    for e in entries:
        dt = _entry_local_datetime(e)
        if not dt:
            continue
        d = dt.date()
        if d > today or (start is not None and d < start):
            continue
        totals[dt.hour] += _entry_words(e)

    hour_items = sorted(totals.items())
    if limit is not None:
        top_hours = sorted(totals.items(), key=lambda item: (-item[1], item[0]))[:limit]
        hour_items = sorted(top_hours)

    rows = [
        {
            "hour": hour,
            "label": f"{hour:02d}-{(hour + 1):02d}" if hour < 23 else "23-24",
            "words": words,
        }
        for hour, words in hour_items
        if words > 0
    ]
    max_words = max((row["words"] for row in rows), default=0)
    return {"rows": rows, "max_words": max_words, "period": period}


def _compute_analytics(entries: list) -> dict:
    from core.word_logger import WordLogger

    today = date.today()
    week_ago = today - timedelta(days=6)
    period_30d_start = today - timedelta(days=29)
    total = week = day = period_30d = 0
    entries_by_day: dict = {}
    for e in entries:
        w = _entry_words(e)
        total += w
        d = _entry_date(e)
        if not d or d > today:
            continue
        entries_by_day.setdefault(d, []).append(e)
        if week_ago <= d <= today:
            week += w
        if d == today:
            day += w
        if period_30d_start <= d <= today:
            period_30d += w
    sessions_30d = WordLogger.compute_sessions_last_30_days(entries)
    return {
        "wpm_windows": WordLogger.compute_wpm_windows(entries),
        "total": total,
        "today": day,
        "week": week,
        "month": period_30d,
        "change_7d": WordLogger.compute_period_change(entries, 7),
        "change_30d": WordLogger.compute_period_change(entries, 30),
        "period_7d": week,
        "period_30d": period_30d,
        "monthly_change": WordLogger.compute_monthly_change(entries),
        "streak": WordLogger.compute_streak(entries),
        "longest_streak": WordLogger.compute_longest_streak(entries),
        "words_per_day": WordLogger.compute_words_per_day(entries, 30),
        "entries_by_day": entries_by_day,
        "sessions_30d": sessions_30d,
        "sessions_month": sessions_30d,
        "avg_duration_s": WordLogger.compute_avg_duration_s(entries),
        "max_session_words": WordLogger.compute_max_session_words(entries),
        "accuracy": WordLogger.compute_accuracy(entries),
        "time_saved_min": WordLogger.compute_time_saved(entries),
        "time_saved_windows": WordLogger.compute_time_saved_windows(entries),
        "wpm_trend": _compute_wpm_trend(entries, 14),
        "productive_hours": {
            period: _compute_productive_hours(entries, period)
            for period in PRODUCTIVE_HOUR_PERIODS
        },
    }


def _make_card(parent, x: float, y: float, w: float, h: float) -> AppKit.NSView:
    card = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
    card.setWantsLayer_(True)
    card.layer().setCornerRadius_(CARD_RADIUS)
    card.layer().setBackgroundColor_(_c_card().CGColor())
    card.layer().setBorderWidth_(0.5)
    card.layer().setBorderColor_(_c_border().CGColor())
    parent.addSubview_(card)
    return card


def _card_title(card, text: str, w: float, h: float) -> None:
    card.addSubview_(
        _label(
            text,
            NSMakeRect(PAD, h - 26, w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_weight_(9, AppKit.NSFontWeightSemibold),
            color=_c_ter(),
        )
    )


# ── Gauge-View ────────────────────────────────────────────────────────────────


class _GaugeView(AppKit.NSView):
    def initWithWPM_maxWPM_(self, wpm: int, max_wpm: int):
        self = objc.super(_GaugeView, self).initWithFrame_(NSMakeRect(0, 0, 110, 110))
        if self is None:
            return None
        self._wpm = wpm
        self._max_wpm = max_wpm
        return self

    def drawRect_(self, rect):
        b = self.bounds()
        cx = b.size.width / 2
        cy = b.size.height / 2 - 4
        r = min(b.size.width, b.size.height) / 2 - 12
        ratio = min(self._wpm / max(self._max_wpm, 1), 1.0)

        # Hintergrund-Arc (grau, 270° Sweep, CW von 225° nach -45°)
        AppKit.NSColor.colorWithRed_green_blue_alpha_(0.20, 0.20, 0.26, 1.0).setStroke()
        bg = AppKit.NSBezierPath.bezierPath()
        bg.setLineWidth_(6)
        bg.setLineCapStyle_(AppKit.NSLineCapStyleRound)
        bg.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
            NSMakePoint(cx, cy), r, 225, -45, True
        )
        bg.stroke()

        # Füll-Arc (Sky Blue, proportional zu WPM/MAX_WPM)
        if ratio > 0.01:
            _c_blue().setStroke()
            fg = AppKit.NSBezierPath.bezierPath()
            fg.setLineWidth_(6)
            fg.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            fg.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                NSMakePoint(cx, cy), r, 225, 225 - ratio * 270, True
            )
            fg.stroke()

        # WPM-Zahl
        num_str = str(self._wpm) if self._wpm > 0 else "—"
        num_font = AppKit.NSFont.systemFontOfSize_weight_(26, AppKit.NSFontWeightBold)
        num_as = AppKit.NSAttributedString.alloc().initWithString_attributes_(
            num_str,
            {
                AppKit.NSForegroundColorAttributeName: _c_text(),
                AppKit.NSFontAttributeName: num_font,
            },
        )
        ns = num_as.size()
        num_as.drawAtPoint_(NSMakePoint(cx - ns.width / 2, cy - ns.height / 2 + 6))

        # "WPM"-Untertitel
        lbl_as = AppKit.NSAttributedString.alloc().initWithString_attributes_(
            "WPM",
            {
                AppKit.NSForegroundColorAttributeName: _c_sub(),
                AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(
                    8.5, AppKit.NSFontWeightMedium
                ),
            },
        )
        ls = lbl_as.size()
        lbl_as.drawAtPoint_(NSMakePoint(cx - ls.width / 2, cy - ns.height / 2 - 8))


# ── Heatmap-View ──────────────────────────────────────────────────────────────


class _HeatmapView(AppKit.NSView):
    _LABEL_W = 26
    _LEGEND_H = 22
    _GAP = 5

    def initWithWordsPerDay_(self, wpd: dict):
        return self.initWithWordsPerDay_dayEntries_(wpd, {})

    def initWithWordsPerDay_dayEntries_(self, wpd: dict, day_entries: dict):
        self = objc.super(_HeatmapView, self).initWithFrame_(NSMakeRect(0, 0, 100, 100))
        if self is None:
            return None
        self._wpd = wpd
        self._day_entries = day_entries
        self._hover_day = None
        self._tracking = None
        return self

    def _layout(self):
        today = date.today()
        start = today - timedelta(days=29)
        monday = start - timedelta(days=start.weekday())
        n_cols = (today - monday).days // 7 + 1
        b = self.bounds()
        h = b.size.height
        lw = self._LABEL_W
        lh = self._LEGEND_H
        g = self._GAP
        grid_h = h - lh - g
        cell_h = (grid_h - 6 * g) / 7
        cell_w = cell_h  # quadratische Zellen
        return monday, n_cols, lw, lh, g, cell_w, cell_h

    def _thresholds(self):
        non_zero = sorted(v for v in self._wpd.values() if v > 0)
        if not non_zero:
            return 1, 1
        q33 = non_zero[max(0, len(non_zero) // 3 - 1)]
        q66 = non_zero[max(0, len(non_zero) * 2 // 3 - 1)]
        return q33, q66

    def _cell_color(self, words: int, q33: int, q66: int) -> AppKit.NSColor:
        if words == 0:
            return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.12, 0.12, 0.16, 1.0)
        if words <= q33:
            return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.22, 0.42, 0.58, 1.0)
        if words <= q66:
            return AppKit.NSColor.colorWithRed_green_blue_alpha_(0.30, 0.60, 0.80, 1.0)
        return _c_blue()

    def drawRect_(self, rect):
        today = date.today()
        monday, n_cols, lw, lh, g, cell_w, cell_h = self._layout()
        q33, q66 = self._thresholds()

        day_names = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
        lbl_font = AppKit.NSFont.monospacedSystemFontOfSize_weight_(
            9.5, AppKit.NSFontWeightRegular
        )

        # Wochentag-Labels (Mo oben = höchster row-index in y-up-Koordinaten)
        for row in range(7):
            cy = lh + g + (6 - row) * (cell_h + g) + (cell_h - 11) / 2
            as_ = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                day_names[row],
                {
                    AppKit.NSForegroundColorAttributeName: _c_ter(),
                    AppKit.NSFontAttributeName: lbl_font,
                },
            )
            as_.drawAtPoint_(NSMakePoint(0, cy))

        # Zellen
        for col in range(n_cols):
            for row in range(7):
                d = monday + timedelta(days=col * 7 + row)
                if d > today:
                    continue
                cx = lw + g + col * (cell_w + g)
                cy = lh + g + (6 - row) * (cell_h + g)
                words = self._wpd.get(d, 0)
                self._cell_color(words, q33, q66).setFill()
                path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    NSMakeRect(cx, cy, cell_w, cell_h), 3, 3
                )
                path.fill()
                if d == self._hover_day:
                    AppKit.NSColor.colorWithRed_green_blue_alpha_(
                        1.0, 1.0, 1.0, 0.18
                    ).setFill()
                    path.fill()

        # Legende
        leg_font = AppKit.NSFont.systemFontOfSize_(9.5)
        leg_attrs = {
            AppKit.NSForegroundColorAttributeName: _c_sub(),
            AppKit.NSFontAttributeName: leg_font,
        }
        leg_colors = [
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.12, 0.12, 0.16, 1.0),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.22, 0.42, 0.58, 1.0),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.30, 0.60, 0.80, 1.0),
            _c_blue(),
        ]
        lx = lw + g
        ly = 3
        AppKit.NSAttributedString.alloc().initWithString_attributes_(
            "Wenig", leg_attrs
        ).drawAtPoint_(NSMakePoint(lx, ly))
        for i, lc in enumerate(leg_colors):
            lc.setFill()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(lx + 36 + i * 15, ly + 1, 11, 11), 2, 2
            ).fill()
        AppKit.NSAttributedString.alloc().initWithString_attributes_(
            "Viel", leg_attrs
        ).drawAtPoint_(NSMakePoint(lx + 36 + len(leg_colors) * 15 + 4, ly))

    def updateTrackingAreas(self):
        objc.super(_HeatmapView, self).updateTrackingAreas()
        if self._tracking:
            self.removeTrackingArea_(self._tracking)
        self._tracking = (
            AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
                self.bounds(),
                AppKit.NSTrackingMouseMoved
                | AppKit.NSTrackingMouseEnteredAndExited
                | AppKit.NSTrackingActiveInActiveApp,
                self,
                None,
            )
        )
        self.addTrackingArea_(self._tracking)

    def _day_at(self, pt):
        today = date.today()
        monday, n_cols, lw, lh, g, cell_w, cell_h = self._layout()
        if pt.x < lw + g or pt.y < lh + g:
            return None
        rel_x = pt.x - lw - g
        rel_y = pt.y - lh - g
        col = int(rel_x / (cell_w + g))
        drawn_row = int(rel_y / (cell_h + g))
        if rel_x - col * (cell_w + g) > cell_w:
            return None
        if rel_y - drawn_row * (cell_h + g) > cell_h:
            return None
        row = 6 - drawn_row
        if 0 <= col < n_cols and 0 <= row < 7:
            d = monday + timedelta(days=col * 7 + row)
            if d <= today:
                return d
        return None

    def _tooltip_for_day(self, d: date) -> str:
        words = self._wpd.get(d, 0)
        return "\n".join(
            [
                f"{_date_header(d)} ({d.strftime('%d.%m.%Y')})",
                f"{_fmt(words)} Wörter",
            ]
        )

    def mouseMoved_(self, event):
        pt = self.convertPoint_fromView_(event.locationInWindow(), None)
        hover_day = self._day_at(pt)
        if hover_day != self._hover_day:
            self._hover_day = hover_day
            self.setToolTip_(self._tooltip_for_day(hover_day) if hover_day else None)
        self.setNeedsDisplay_(True)

    def mouseExited_(self, _event):
        self._hover_day = None
        self.setToolTip_(None)
        self.setNeedsDisplay_(True)


class _WPMTrendView(AppKit.NSView):
    def initWithTrend_(self, trend: dict):
        self = objc.super(_WPMTrendView, self).initWithFrame_(NSMakeRect(0, 0, 100, 100))
        if self is None:
            return None
        self._points = trend.get("points", [])
        self._tracking = None
        self._hover_idx = None
        return self

    def updateTrackingAreas(self):
        objc.super(_WPMTrendView, self).updateTrackingAreas()
        if self._tracking:
            self.removeTrackingArea_(self._tracking)
        self._tracking = AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(),
            AppKit.NSTrackingMouseMoved
            | AppKit.NSTrackingMouseEnteredAndExited
            | AppKit.NSTrackingActiveInActiveApp,
            self,
            None,
        )
        self.addTrackingArea_(self._tracking)

    def _coords(self):
        b = self.bounds()
        w, h = b.size.width, b.size.height
        values = [wpm for _, wpm in self._points]
        if not values or max(values, default=0) <= 0:
            return []

        pad_x = 4
        pad_y = 8
        measured = [(i, v) for i, v in enumerate(values) if v > 0]
        if not measured:
            return []

        max_v = max(v for _, v in measured)
        min_v = min(v for v in values if v > 0)
        span = max(max_v - min_v, 1)

        coords = []
        step = (w - pad_x * 2) / max(len(values) - 1, 1)
        for i, val in measured:
            ratio = 0.5 if len(measured) == 1 else (val - min_v) / span
            x = pad_x + i * step
            y = pad_y + ratio * (h - pad_y * 2)
            coords.append((i, x, y))
        return coords

    def _point_index_at(self, point):
        best_idx = None
        best_dist = None
        for point_idx, x, y in self._coords():
            dx = point.x - x
            dy = point.y - y
            dist = dx * dx + dy * dy
            if best_dist is None or dist < best_dist:
                best_idx = point_idx
                best_dist = dist
        return best_idx if best_dist is not None and best_dist <= 100 else None

    def _tooltip_for_index(self, idx: int) -> str:
        d, wpm = self._points[idx]
        return "\n".join(
            [
                f"{_date_header(d)} ({d.strftime('%d.%m.%Y')})",
                f"{_fmt(wpm)} WPM",
            ]
        )

    def _append_smooth_curve(self, path, coords) -> None:
        if len(coords) < 2:
            return

        points = [(x, y) for _, x, y in coords]
        for i in range(len(points) - 1):
            p0 = points[max(i - 1, 0)]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[min(i + 2, len(points) - 1)]

            c1 = NSMakePoint(
                p1[0] + (p2[0] - p0[0]) / 6,
                p1[1] + (p2[1] - p0[1]) / 6,
            )
            c2 = NSMakePoint(
                p2[0] - (p3[0] - p1[0]) / 6,
                p2[1] - (p3[1] - p1[1]) / 6,
            )
            path.curveToPoint_controlPoint1_controlPoint2_(
                NSMakePoint(p2[0], p2[1]),
                c1,
                c2,
            )

    def mouseMoved_(self, event):
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        hover_idx = self._point_index_at(point)
        if hover_idx != self._hover_idx:
            self._hover_idx = hover_idx
            tooltip = (
                self._tooltip_for_index(hover_idx) if hover_idx is not None else None
            )
            self.setToolTip_(tooltip)
            self.setNeedsDisplay_(True)

    def mouseExited_(self, _event):
        self._hover_idx = None
        self.setToolTip_(None)
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        b = self.bounds()
        w, h = b.size.width, b.size.height
        coords = self._coords()
        if not coords:
            msg = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                "Noch keine WPM-Daten",
                {
                    AppKit.NSForegroundColorAttributeName: _c_sub(),
                    AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_(11),
                },
            )
            ms = msg.size()
            msg.drawAtPoint_(NSMakePoint((w - ms.width) / 2, (h - ms.height) / 2))
            return

        pad_y = 8

        if len(coords) >= 2:
            fill = AppKit.NSBezierPath.bezierPath()
            fill.moveToPoint_(NSMakePoint(coords[0][1], pad_y))
            fill.lineToPoint_(NSMakePoint(coords[0][1], coords[0][2]))
            self._append_smooth_curve(fill, coords)
            fill.lineToPoint_(NSMakePoint(coords[-1][1], pad_y))
            fill.closePath()
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.20, 0.55, 0.75, 0.18).setFill()
            fill.fill()

            line = AppKit.NSBezierPath.bezierPath()
            line.setLineWidth_(2.4)
            line.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            line.setLineJoinStyle_(AppKit.NSLineJoinStyleRound)
            line.moveToPoint_(NSMakePoint(coords[0][1], coords[0][2]))
            self._append_smooth_curve(line, coords)
            _c_blue().setStroke()
            line.stroke()

        _, lx, ly = coords[-1]
        _c_blue().setFill()
        AppKit.NSBezierPath.bezierPathWithOvalInRect_(
            NSMakeRect(lx - 4.5, ly - 4.5, 9, 9)
        ).fill()

        hovered = next((c for c in coords if c[0] == self._hover_idx), None)
        if hovered is not None:
            _, hx, hy = hovered
            AppKit.NSColor.colorWithRed_green_blue_alpha_(
                0.35, 0.78, 1.0, 0.18
            ).setFill()
            AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                NSMakeRect(hx - 9, hy - 9, 18, 18)
            ).fill()
            _c_blue().setFill()
            AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                NSMakeRect(hx - 5, hy - 5, 10, 10)
            ).fill()


class _ProductiveHoursView(AppKit.NSView):
    def initWithHours_(self, hours: dict):
        self = objc.super(_ProductiveHoursView, self).initWithFrame_(
            NSMakeRect(0, 0, 100, 100)
        )
        if self is None:
            return None
        self._rows = hours.get("rows", [])
        self._max_words = hours.get("max_words", 0)
        self._tracking = None
        self._hover_row = None
        self._mouse_point = NSMakePoint(0, 0)
        return self

    def _row_metrics(self):
        b = self.bounds()
        w, h = b.size.width, b.size.height
        label_w = 54
        gap = 8
        row_h = min(30, h / max(len(self._rows), 1))
        bar_h = min(9, max(3.5, row_h * 0.58))
        bar_x = label_w + gap
        bar_w = max(0, w - bar_x)
        return h, row_h, bar_x, bar_w, bar_h

    def _point_in_rect(self, point, rect) -> bool:
        return (
            rect.origin.x <= point.x <= rect.origin.x + rect.size.width
            and rect.origin.y <= point.y <= rect.origin.y + rect.size.height
        )

    def _bar_rects(self):
        if not self._rows or self._max_words <= 0:
            return []
        h, row_h, bar_x, bar_w, bar_h = self._row_metrics()
        rects = []
        for i, row in enumerate(self._rows):
            cy = h - (i + 0.5) * row_h
            ratio = row["words"] / self._max_words if self._max_words > 0 else 0
            fg_w = max(4, bar_w * ratio) if row["words"] > 0 else 0
            if row["words"] == self._max_words:
                fg_w = min(fg_w, max(4, bar_w - 44))
            rects.append((row, NSMakeRect(bar_x, cy - bar_h / 2, fg_w, bar_h)))
        return rects

    def _row_at_point(self, point):
        for row, bar_rect in self._bar_rects():
            if self._point_in_rect(point, bar_rect):
                return row
        return None

    def _tooltip_text(self, row: dict) -> str:
        return f"{row['label']} Uhr: {_fmt(row['words'])} Wörter"

    def updateTrackingAreas(self):
        objc.super(_ProductiveHoursView, self).updateTrackingAreas()
        if self._tracking:
            self.removeTrackingArea_(self._tracking)
        self._tracking = AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(),
            AppKit.NSTrackingMouseMoved
            | AppKit.NSTrackingMouseEnteredAndExited
            | AppKit.NSTrackingActiveInActiveApp,
            self,
            None,
        )
        self.addTrackingArea_(self._tracking)

    def mouseMoved_(self, event):
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        self._mouse_point = point
        row = self._row_at_point(point)
        if row != self._hover_row:
            self._hover_row = row
            self.setNeedsDisplay_(True)
        elif row is not None:
            self.setNeedsDisplay_(True)

    def mouseExited_(self, _event):
        if self._hover_row is not None:
            self._hover_row = None
            self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        b = self.bounds()
        w, h = b.size.width, b.size.height
        if not self._rows or self._max_words <= 0:
            msg = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                "Noch keine Stundendaten",
                {
                    AppKit.NSForegroundColorAttributeName: _c_sub(),
                    AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_(11),
                },
            )
            ms = msg.size()
            msg.drawAtPoint_(NSMakePoint((w - ms.width) / 2, (h - ms.height) / 2))
            return

        _, row_h, bar_x, bar_w, bar_h = self._row_metrics()
        label_size = 9 if len(self._rows) > 12 else 11
        label_font = AppKit.NSFont.monospacedSystemFontOfSize_weight_(
            label_size, AppKit.NSFontWeightRegular
        )
        peak_font = AppKit.NSFont.systemFontOfSize_weight_(10, AppKit.NSFontWeightSemibold)
        for i, row in enumerate(self._rows):
            cy = h - (i + 0.5) * row_h
            label = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                row["label"],
                {
                    AppKit.NSForegroundColorAttributeName: _c_sub(),
                    AppKit.NSFontAttributeName: label_font,
                },
            )
            ls = label.size()
            label.drawAtPoint_(NSMakePoint(0, cy - ls.height / 2))

            ratio = row["words"] / self._max_words
            is_peak = row["words"] == self._max_words
            peak = None
            peak_size = None
            if is_peak:
                peak = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                    "Peak",
                    {
                        AppKit.NSForegroundColorAttributeName: _c_blue(),
                        AppKit.NSFontAttributeName: peak_font,
                    },
                )
                peak_size = peak.size()

            track_w = bar_w
            if peak_size is not None:
                peak_gap = 8
                track_w = max(4, w - peak_size.width - peak_gap - bar_x)

            bg = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(bar_x, cy - bar_h / 2, track_w, bar_h), 4.5, 4.5
            )
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.13, 0.13, 0.17, 1.0).setFill()
            bg.fill()

            fg_w = max(4, track_w * ratio)
            fg = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(bar_x, cy - bar_h / 2, fg_w, bar_h), 4.5, 4.5
            )
            (
                _c_blue()
                if is_peak
                else AppKit.NSColor.colorWithRed_green_blue_alpha_(
                    0.28, 0.48, 0.60, 1.0
                )
            ).setFill()
            fg.fill()

            if peak is not None and peak_size is not None:
                peak.drawAtPoint_(
                    NSMakePoint(w - peak_size.width, cy - peak_size.height / 2)
                )

        if self._hover_row is not None:
            self._draw_tooltip(w, h)

    def _draw_tooltip(self, w: float, h: float):
        text = self._tooltip_text(self._hover_row)
        font = AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightMedium)
        attrs = {
            AppKit.NSForegroundColorAttributeName: _c_text(),
            AppKit.NSFontAttributeName: font,
        }
        label = AppKit.NSAttributedString.alloc().initWithString_attributes_(text, attrs)
        size = label.size()
        pad_x = 9
        pad_y = 6
        tooltip_w = size.width + pad_x * 2
        tooltip_h = size.height + pad_y * 2
        x = min(max(self._mouse_point.x + 12, 0), max(0, w - tooltip_w))
        y = min(max(self._mouse_point.y + 12, 0), max(0, h - tooltip_h))

        shadow = AppKit.NSShadow.alloc().init()
        shadow.setShadowBlurRadius_(12)
        shadow.setShadowOffset_(NSMakeSize(0, -2))
        shadow.setShadowColor_(
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0, 0, 0, 0.35)
        )
        AppKit.NSGraphicsContext.saveGraphicsState()
        shadow.set()
        bg = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            NSMakeRect(x, y, tooltip_w, tooltip_h), 6, 6
        )
        AppKit.NSColor.colorWithRed_green_blue_alpha_(0.05, 0.05, 0.08, 0.96).setFill()
        bg.fill()
        AppKit.NSGraphicsContext.restoreGraphicsState()

        border = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            NSMakeRect(x, y, tooltip_w, tooltip_h), 6, 6
        )
        border.setLineWidth_(0.5)
        AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.10).setStroke()
        border.stroke()
        label.drawAtPoint_(NSMakePoint(x + pad_x, y + pad_y))


# ── Card-Builder-Funktionen ───────────────────────────────────────────────────


def _build_wpm_card(
    parent,
    x: float,
    y: float,
    w: float,
    h: float,
    analytics: dict,
    time_saved_period: str = "all",
    controller=None,
) -> None:
    card = _make_card(parent, x, y, w, h)
    _card_title(card, "WÖRTER PRO MINUTE", w, h)

    wpm = analytics["wpm_windows"]
    gain = _typing_speed_gain(wpm["week"])
    left_w = max(180, w * 0.55)

    # ── Linke Sektion: Prozentwert + Zeitersparnis ────────────────────────────

    gain_str = f"+{gain}%" if gain > 0 else "—"
    card.addSubview_(
        _label(
            gain_str,
            NSMakeRect(PAD, h - 70, left_w - PAD * 2, 44),
            font=AppKit.NSFont.systemFontOfSize_weight_(36, AppKit.NSFontWeightBold),
            color=_c_blue() if gain > 0 else _c_text(),
        )
    )
    card.addSubview_(
        _label(
            "schneller als Tippen",
            NSMakeRect(PAD, h - 88, left_w - PAD * 2, 16),
            font=AppKit.NSFont.systemFontOfSize_weight_(
                11.5, AppKit.NSFontWeightMedium
            ),
            color=_c_text(),
        )
    )
    card.addSubview_(
        _label(
            "gemessen an 7 Tage Ø",
            NSMakeRect(PAD, h - 104, left_w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_(10),
            color=_c_sub(),
        )
    )

    # Horizontaler Separator
    h_sep = AppKit.NSView.alloc().initWithFrame_(
        NSMakeRect(PAD, h - 117, left_w - PAD * 2, 1)
    )
    h_sep.setWantsLayer_(True)
    h_sep.layer().setBackgroundColor_(_c_sep().CGColor())
    card.addSubview_(h_sep)

    # Zeitersparnis-Sektion
    time_periods = ("today", "7d", "30d", "all")
    time_period_titles = {
        "today": "ZEITERSPARNIS HEUTE",
        "7d": "ZEITERSPARNIS 7 TAGE",
        "30d": "ZEITERSPARNIS 30 TAGE",
        "all": "ZEITERSPARNIS GESAMT",
    }
    time_period_idx = (
        time_periods.index(time_saved_period) if time_saved_period in time_periods else 3
    )
    card.addSubview_(
        _label(
            time_period_titles[time_periods[time_period_idx]],
            NSMakeRect(PAD, h - 131, left_w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_weight_(9, AppKit.NSFontWeightSemibold),
            color=_c_ter(),
        )
    )

    seg = AppKit.NSSegmentedControl.alloc().initWithFrame_(
        NSMakeRect(PAD, h - 157, left_w - PAD * 2, 18)
    )
    seg.setSegmentCount_(4)
    for idx, label in enumerate(("Heute", "7T", "30T", "Gesamt")):
        seg.setLabel_forSegment_(label, idx)
    seg.setSelectedSegment_(time_period_idx)
    seg.setSegmentStyle_(AppKit.NSSegmentStyleRounded)
    seg.setFont_(AppKit.NSFont.systemFontOfSize_weight_(8.5, AppKit.NSFontWeightMedium))
    if controller is not None:
        seg.setTarget_(controller)
        seg.setAction_("switchTimeSavedPeriod:")
    card.addSubview_(seg)

    time_saved = analytics.get("time_saved_windows", {}).get(
        time_periods[time_period_idx], analytics.get("time_saved_min", 0.0)
    )
    time_saved_str = _fmt_time_saved(time_saved)
    card.addSubview_(
        _label(
            time_saved_str,
            NSMakeRect(PAD, h - 189, left_w - PAD * 2, 32),
            font=AppKit.NSFont.systemFontOfSize_weight_(28, AppKit.NSFontWeightBold),
            color=_c_text(),
        )
    )
    card.addSubview_(
        _label(
            f"vs. {AVG_TYPING_WPM} WPM Tippen",
            NSMakeRect(PAD, h - 207, left_w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_(10),
            color=_c_sub(),
        )
    )

    # Vertikaler Separator zwischen links und rechts
    v_sep = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(left_w, 14, 1, h - 42))
    v_sep.setWantsLayer_(True)
    v_sep.layer().setBackgroundColor_(_c_sep().CGColor())
    card.addSubview_(v_sep)

    # ── Rechte Sektion: KPI-Spalte ────────────────────────────────────────────

    tx = left_w + PAD
    tw = w - tx - PAD
    rows_data = [
        ("Heute", wpm["today"]),
        ("7 Tage Ø", wpm["week"]),
        ("Tagesrekord", wpm["day_record"]),
    ]
    rh = (h - 44) / 3
    num_font = AppKit.NSFont.systemFontOfSize_weight_(17, AppKit.NSFontWeightSemibold)
    lbl_font_r = AppKit.NSFont.systemFontOfSize_(11)
    for i, (lbl, val) in enumerate(rows_data):
        base_y = h - 34 - (i + 1) * rh + rh / 2 - 8
        card.addSubview_(
            _label(
                lbl,
                NSMakeRect(tx, base_y + 16, tw * 0.65, 13),
                font=lbl_font_r,
                color=_c_sub(),
            )
        )
        val_str = str(val) if val > 0 else "—"
        num_w = 48
        card.addSubview_(
            _label(
                val_str,
                NSMakeRect(tx, base_y - 2, num_w, 18),
                font=num_font,
                color=_c_text(),
            )
        )
        if val > 0:
            card.addSubview_(
                _label(
                    "WPM",
                    NSMakeRect(tx + num_w + 4, base_y + 2, tw - num_w - 4, 13),
                    font=AppKit.NSFont.systemFontOfSize_weight_(
                        9, AppKit.NSFontWeightSemibold
                    ),
                    color=_c_ter(),
                )
            )


def _build_badge(card, text, bg_color, border_color, txt_color, w, h):
    font = AppKit.NSFont.systemFontOfSize_weight_(10.5, AppKit.NSFontWeightMedium)
    as_ = AppKit.NSAttributedString.alloc().initWithString_attributes_(
        text,
        {
            AppKit.NSForegroundColorAttributeName: txt_color,
            AppKit.NSFontAttributeName: font,
        },
    )
    bs = as_.size()
    bw, bh = bs.width + 26, 22
    bg = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(w - PAD - bw, h - 33, bw, bh))
    bg.setWantsLayer_(True)
    bg.layer().setCornerRadius_(11)
    bg.layer().setBackgroundColor_(bg_color.CGColor())
    bg.layer().setBorderWidth_(1.0)
    bg.layer().setBorderColor_(border_color.CGColor())
    lbl = AppKit.NSTextField.alloc().initWithFrame_(
        NSMakeRect(9, (bh - bs.height) / 2, bw - 14, bs.height + 2)
    )
    lbl.setEditable_(False)
    lbl.setSelectable_(False)
    lbl.setBordered_(False)
    lbl.setDrawsBackground_(False)
    lbl.setAttributedStringValue_(as_)
    bg.addSubview_(lbl)
    card.addSubview_(bg)


def _period_change_badge(change, label: str = "30T") -> tuple:
    if change is None:
        return f"Erste {label}", "neutral"

    rounded = round(change)
    if rounded == 0:
        return f"±0% {label}", "neutral"

    arrow = "↑" if rounded > 0 else "↓"
    sign = "+" if rounded > 0 else ""
    state = "positive" if rounded > 0 else "negative"
    return f"{arrow} {sign}{rounded}% {label}", state


def _build_total_words_card(
    parent,
    x: float,
    y: float,
    w: float,
    h: float,
    analytics: dict,
    period: int = 7,
    controller=None,
) -> None:
    card = _make_card(parent, x, y, w, h)
    _card_title(card, "WÖRTER HEUTE", w, h)

    # Segment-Control "7T | 30T" (neben Titel)
    seg = AppKit.NSSegmentedControl.alloc().initWithFrame_(
        NSMakeRect(PAD + 108, h - 28, 72, 18)
    )
    seg.setSegmentCount_(2)
    seg.setLabel_forSegment_("7T", 0)
    seg.setLabel_forSegment_("30T", 1)
    seg.setSelectedSegment_(0 if period == 7 else 1)
    seg.setSegmentStyle_(AppKit.NSSegmentStyleRounded)
    seg.setFont_(AppKit.NSFont.systemFontOfSize_weight_(9.5, AppKit.NSFontWeightMedium))
    if controller is not None:
        seg.setTarget_(controller)
        seg.setAction_("switchWordsPeriod:")
    card.addSubview_(seg)

    # Badge: % wenn Vorperiode vorhanden, sonst neutral
    change = analytics[f"change_{period}d"]
    label = "7T" if period == 7 else "30T"
    badge_text, badge_state = _period_change_badge(change, label)
    if badge_state == "neutral":
        _build_badge(
            card,
            badge_text,
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.10, 0.12, 0.18, 1.0),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.10),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.50, 0.52, 0.58, 1.0),
            w,
            h,
        )
    else:
        is_pos = badge_state == "positive"
        _build_badge(
            card,
            badge_text,
            AppKit.NSColor.colorWithRed_green_blue_alpha_(
                0.06, 0.18, 0.06, 1.0 if is_pos else 0.0
            )
            if is_pos
            else AppKit.NSColor.colorWithRed_green_blue_alpha_(0.22, 0.04, 0.04, 1.0),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.20, 0.72, 0.20, 0.55)
            if is_pos
            else AppKit.NSColor.colorWithRed_green_blue_alpha_(0.80, 0.20, 0.20, 0.55),
            AppKit.NSColor.colorWithRed_green_blue_alpha_(0.70, 1.0, 0.70, 1.0)
            if is_pos
            else AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 0.70, 0.70, 1.0),
            w,
            h,
        )

    # Große Tageszahl
    big_y = h - 76
    card.addSubview_(
        _label(
            _fmt(analytics["today"]),
            NSMakeRect(PAD, big_y, w - PAD * 2, 44),
            font=AppKit.NSFont.systemFontOfSize_weight_(38, AppKit.NSFontWeightBold),
            color=_c_text(),
        )
    )
    card.addSubview_(
        _label(
            f"Das entspricht {_word_count_context(analytics['today'])}",
            NSMakeRect(PAD, big_y - 20, w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_(11.5),
            color=_c_sub(),
        )
    )

    # Sub-Stats: 7 Tage / 30 Tage / Gesamt
    sub_data = [
        (_fmt(analytics["week"]), "7 Tage"),
        (_fmt(analytics["period_30d"]), "30 Tage"),
        (_fmt(analytics["total"]), "Gesamt"),
    ]
    col_w = (w - PAD * 2) / 3
    num_font = AppKit.NSFont.systemFontOfSize_weight_(30, AppKit.NSFontWeightBold)
    lbl_font_s = AppKit.NSFont.systemFontOfSize_(11)
    for i, (val, lbl) in enumerate(sub_data):
        cx = PAD + i * col_w
        card.addSubview_(
            _label(
                val, NSMakeRect(cx, 34, col_w - 4, 40), font=num_font, color=_c_text()
            )
        )
        card.addSubview_(
            _label(
                lbl, NSMakeRect(cx, 14, col_w - 4, 14), font=lbl_font_s, color=_c_sub()
            )
        )


def _build_streak_card(
    parent, x: float, y: float, w: float, h: float, analytics: dict
) -> None:
    card = _make_card(parent, x, y, w, h)

    # Titel + Rekord
    card.addSubview_(
        _label(
            "30-TAGE-STREAK",
            NSMakeRect(PAD, h - 28, w // 2, 14),
            font=AppKit.NSFont.systemFontOfSize_weight_(9, AppKit.NSFontWeightSemibold),
            color=_c_ter(),
        )
    )
    streak = analytics["streak"]
    streak_str = f"{streak} {'Tag aktiv' if streak == 1 else 'Tage aktiv'}"
    card.addSubview_(
        _label(
            streak_str,
            NSMakeRect(PAD, h - 60, w // 2, 26),
            font=AppKit.NSFont.systemFontOfSize_weight_(20, AppKit.NSFontWeightBold),
            color=_c_text(),
        )
    )
    longest = analytics["longest_streak"]
    card.addSubview_(
        _label(
            "Rekord",
            NSMakeRect(w // 2, h - 28, w // 2 - PAD, 12),
            font=AppKit.NSFont.systemFontOfSize_(9),
            color=_c_ter(),
            align=AppKit.NSTextAlignmentRight,
        )
    )
    card.addSubview_(
        _label(
            f"{longest} Tage",
            NSMakeRect(w // 2, h - 56, w // 2 - PAD, 24),
            font=AppKit.NSFont.systemFontOfSize_weight_(18, AppKit.NSFontWeightBold),
            color=_c_blue(),
            align=AppKit.NSTextAlignmentRight,
        )
    )

    # Heatmap
    hm_h = h - 72
    hm = _HeatmapView.alloc().initWithWordsPerDay_dayEntries_(
        analytics["words_per_day"], analytics["entries_by_day"]
    )
    hm.setFrame_(NSMakeRect(PAD, 8, w - PAD * 2, hm_h))
    card.addSubview_(hm)


def _build_mini_card(
    parent,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    value: str,
    subtitle: str,
    accent: bool = False,
) -> None:
    card = _make_card(parent, x, y, w, h)
    _card_title(card, title, w, h)
    card.addSubview_(
        _label(
            value,
            NSMakeRect(PAD, h - 76, w - PAD * 2, 40),
            font=AppKit.NSFont.systemFontOfSize_weight_(30, AppKit.NSFontWeightBold),
            color=_c_blue() if accent else _c_text(),
        )
    )
    card.addSubview_(
        _label(
            subtitle,
            NSMakeRect(PAD, 14, w - PAD * 2, 14),
            font=AppKit.NSFont.systemFontOfSize_(11),
            color=_c_sub(),
        )
    )


def _build_wpm_trend_card(
    parent, x: float, y: float, w: float, h: float, analytics: dict
) -> None:
    card = _make_card(parent, x, y, w, h)
    _card_title(card, "WPM VERLAUF", w, h)
    trend = analytics["wpm_trend"]
    current = trend["current"]
    previous = trend.get("previous", 0)
    delta_wpm = trend["delta_wpm"]
    delta_pct = trend["delta_pct"]

    has_comparison = previous > 0 and current > 0
    delta_color = _c_blue() if delta_wpm >= 0 else AppKit.NSColor.colorWithRed_green_blue_alpha_(1.0, 0.45, 0.45, 1.0)
    arrow = "↑" if delta_wpm >= 0 else "↓"
    pct_text = f"{arrow} {delta_pct:+d}%" if has_comparison and delta_pct is not None else "—"
    wpm_delta_text = f"{delta_wpm:+d} WPM" if has_comparison else "—"

    card.addSubview_(
        _label(
            str(current) if current > 0 else "—",
            NSMakeRect(PAD, h - 74, 72, 38),
            font=AppKit.NSFont.systemFontOfSize_weight_(30, AppKit.NSFontWeightBold),
            color=_c_text(),
        )
    )
    card.addSubview_(
        _label(
            pct_text,
            NSMakeRect(PAD + 76, h - 63, 90, 20),
            font=AppKit.NSFont.systemFontOfSize_weight_(15, AppKit.NSFontWeightSemibold),
            color=delta_color,
        )
    )
    card.addSubview_(
        _label(
            "14 Tage",
            NSMakeRect(w - PAD - 90, h - 38, 90, 18),
            font=AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium),
            color=_c_ter(),
            align=AppKit.NSTextAlignmentRight,
        )
    )
    card.addSubview_(
        _label(
            wpm_delta_text,
            NSMakeRect(w - PAD - 110, h - 64, 110, 18),
            font=AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium),
            color=_c_ter(),
            align=AppKit.NSTextAlignmentRight,
        )
    )

    chart = _WPMTrendView.alloc().initWithTrend_(trend)
    chart.setFrame_(NSMakeRect(PAD, 28, w - PAD * 2, h - 116))
    card.addSubview_(chart)


def _build_productive_hours_card(
    parent,
    x: float,
    y: float,
    w: float,
    h: float,
    analytics: dict,
    period: str = "all",
    controller=None,
) -> None:
    card = _make_card(parent, x, y, w, h)
    _card_title(card, "PRODUKTIVSTE STUNDEN", w, h)

    period_idx = (
        PRODUCTIVE_HOUR_PERIODS.index(period)
        if period in PRODUCTIVE_HOUR_PERIODS
        else 3
    )
    seg_w = 168
    seg = AppKit.NSSegmentedControl.alloc().initWithFrame_(
        NSMakeRect(w - PAD - seg_w, h - 29, seg_w, 18)
    )
    seg.setSegmentCount_(len(PRODUCTIVE_HOUR_PERIOD_LABELS))
    for idx, label in enumerate(PRODUCTIVE_HOUR_PERIOD_LABELS):
        seg.setLabel_forSegment_(label, idx)
    seg.setSelectedSegment_(period_idx)
    seg.setSegmentStyle_(AppKit.NSSegmentStyleRounded)
    seg.setFont_(AppKit.NSFont.systemFontOfSize_weight_(8.5, AppKit.NSFontWeightMedium))
    if controller is not None:
        seg.setTarget_(controller)
        seg.setAction_("switchProductiveHoursPeriod:")
    card.addSubview_(seg)

    productive_hours = analytics["productive_hours"].get(
        PRODUCTIVE_HOUR_PERIODS[period_idx], analytics["productive_hours"]["all"]
    )
    bars = _ProductiveHoursView.alloc().initWithHours_(productive_hours)
    bars.setFrame_(NSMakeRect(PAD, 24, w - PAD * 2, h - 62))
    card.addSubview_(bars)


# ── Hauptklasse ───────────────────────────────────────────────────────────────


class HistoryWindow:
    def __init__(self):
        self._window = None
        self._doc_view = None
        self._scroll = None
        self._stats_sv = None
        self._entries = []
        self._all_entries = []
        self._shown = 0
        self._expanded = set()
        self._controller = None
        self._subviews = []
        self._scroll_to_top = True
        # Tab-Navigation
        self._active_tab = 0
        self._tab_buttons = []
        self._history_container = None
        self._analytics_scroll = None
        self._analytics_doc = None
        self._kpi_period = 7
        self._time_saved_period = "all"
        self._productive_hours_period = "all"
        _on_main(self._build)

    def show(self):
        _on_main(self._open)

    def refresh_if_visible(self):
        _on_main(self._refresh_if_visible)

    # ──────────────────────────────────────── build

    def _build(self):
        screen = AppKit.NSScreen.mainScreen().frame()
        x = (screen.size.width - WIN_W) / 2
        y = (screen.size.height - WIN_H) / 2

        style = (
            AppKit.NSWindowStyleMaskTitled
            | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskResizable
            | AppKit.NSWindowStyleMaskMiniaturizable
            | AppKit.NSWindowStyleMaskFullSizeContentView
        )

        win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, WIN_W, WIN_H),
            style,
            AppKit.NSBackingStoreBuffered,
            False,
        )
        win.setTitle_("VoiceFlow")
        win.setTitlebarAppearsTransparent_(True)
        win.setMinSize_(AppKit.NSMakeSize(800, 520))
        win.setReleasedWhenClosed_(False)
        win.setBackgroundColor_(_c_bg())
        win.setAppearance_(
            AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua)
        )

        content = win.contentView()

        # Controller zuerst (Tab-Buttons brauchen ihn als Target)
        self._controller = _HistoryController.alloc().initWithOwner_(self)

        # ── History-Container ───────────────────────────────────
        history_container = AppKit.NSView.alloc().initWithFrame_(
            NSMakeRect(0, 0, WIN_W, WIN_H)
        )
        history_container.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable
        )

        stats_sv = _build_stats_sidebar(history_container, WIN_H)

        scroll_w = WIN_W - STATS_W
        # Frame endet bei WIN_H - TITLE_BAR_PAD damit Inhalt nicht unter die Titelleiste scrollt
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(
            NSMakeRect(0, 0, scroll_w, WIN_H - TITLE_BAR_PAD)
        )
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setDrawsBackground_(False)
        scroll.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable
        )
        doc = _FlippedView.alloc().initWithFrame_(NSMakeRect(0, 0, scroll_w, 0))
        doc.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        scroll.setDocumentView_(doc)
        history_container.addSubview_(scroll)
        content.addSubview_(history_container)

        # ── Analytics-Container ─────────────────────────────────
        analytics_scroll = AppKit.NSScrollView.alloc().initWithFrame_(
            NSMakeRect(0, 0, WIN_W, WIN_H - TITLE_BAR_PAD)
        )
        analytics_scroll.setHasVerticalScroller_(True)
        analytics_scroll.setAutohidesScrollers_(True)
        analytics_scroll.setDrawsBackground_(False)
        analytics_scroll.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable
        )
        analytics_doc = _FlippedView.alloc().initWithFrame_(NSMakeRect(0, 0, WIN_W, 0))
        analytics_doc.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        analytics_scroll.setDocumentView_(analytics_doc)
        analytics_scroll.setHidden_(True)
        content.addSubview_(analytics_scroll)

        # ── Fixierter Header (über den Scroll-Views, deckt Titelleisten-Bereich ab) ──
        header_strip = AppKit.NSView.alloc().initWithFrame_(
            NSMakeRect(0, WIN_H - TITLE_BAR_PAD, WIN_W, TITLE_BAR_PAD)
        )
        header_strip.setWantsLayer_(True)
        header_strip.layer().setBackgroundColor_(_c_bg().CGColor())
        header_strip.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin
        )
        content.addSubview_(header_strip)

        # ── Tab-Buttons in der fixierten Kopfleiste ──────────────
        # Werden NACH den Containern hinzugefügt damit sie im Z-Order oben liegen
        for i, lbl in enumerate(["Verlauf", "Analyse"]):
            btn = AppKit.NSButton.alloc().initWithFrame_(
                NSMakeRect(84 + i * 88, WIN_H - 29, 82, 22)
            )
            btn.setTitle_(lbl)
            btn.setBordered_(False)
            btn.setWantsLayer_(True)
            btn.layer().setCornerRadius_(6.0)
            btn.setAutoresizingMask_(AppKit.NSViewMinYMargin | AppKit.NSViewMaxXMargin)
            btn.setTag_(i)
            btn.setTarget_(self._controller)
            btn.setAction_("switchTab:")
            content.addSubview_(btn)
            self._tab_buttons.append(btn)
        self._update_tab_pills(0)

        self._window = win
        self._doc_view = doc
        self._scroll = scroll
        self._stats_sv = stats_sv
        self._history_container = history_container
        self._analytics_scroll = analytics_scroll
        self._analytics_doc = analytics_doc

        nc = AppKit.NSNotificationCenter.defaultCenter()
        nc.addObserver_selector_name_object_(
            self._controller,
            "windowDidResize:",
            AppKit.NSWindowDidResizeNotification,
            win,
        )
        nc.addObserver_selector_name_object_(
            self._controller,
            "scrollViewDidScroll:",
            AppKit.NSScrollViewDidLiveScrollNotification,
            scroll,
        )

    # ──────────────────────────────────────── open

    def _scroll_to_newest(self):
        self._scroll.documentView().scrollPoint_(AppKit.NSMakePoint(0, 0))

    def _open(self):
        if not self._window:
            return
        self._all_entries = _read_entries()
        self._entries = self._all_entries
        self._shown = min(PAGE_SIZE, len(self._entries))
        self._expanded = set()
        self._scroll_to_top = True
        self._render()
        if self._active_tab == 1:
            self._render_analytics()
        self._window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        self._scroll_to_newest()

    def _refresh_if_visible(self):
        if not self._window or not self._window.isVisible():
            return
        prev_count = len(self._entries)
        self._all_entries = _read_entries()
        self._entries = self._all_entries
        self._shown = min(max(self._shown, PAGE_SIZE), len(self._entries))
        self._expanded = set()
        self._render()
        if self._active_tab == 1:
            self._render_analytics()
        if len(self._entries) > prev_count:
            self._scroll_to_newest()

    # ──────────────────────────────────────── render

    def _render(self):
        for sub in list(self._doc_view.subviews()):
            sub.removeFromSuperview()
        self._subviews = []

        scroll_w = max(self._doc_view.frame().size.width, WIN_W - STATS_W)
        entries = self._entries[: self._shown]
        groups = _group_by_date(entries)
        stats = _compute_stats(self._all_entries)

        _render_stats_content(self._stats_sv, stats)

        # ── Greeting-Header ───────────────────────────────────────
        first_name = _user_first_name()
        greeting = f"Willkommen zurück, {first_name}"
        greeting_lbl = _label(
            greeting,
            NSMakeRect(PAD, PAD, scroll_w - PAD * 2, GREETING_H),
            font=AppKit.NSFont.systemFontOfSize_weight_(
                16, AppKit.NSFontWeightSemibold
            ),
            color=_c_text(),
        )
        self._doc_view.addSubview_(greeting_lbl)
        self._subviews.append(greeting_lbl)

        # ── Hero-Card ─────────────────────────────────────────────
        _build_hero_card(
            self._doc_view,
            x=PAD,
            y=PAD + GREETING_H,
            w=scroll_w - PAD * 2,
        )

        y_offset = PAD + GREETING_H + HERO_H + 12
        global_idx = 0

        if not entries:
            lbl = _label(
                "Noch keine Transkriptionen vorhanden.",
                NSMakeRect(PAD, y_offset + 16, scroll_w - PAD * 2, 20),
                font=AppKit.NSFont.systemFontOfSize_(FONT_SIZE),
                color=_c_sub(),
            )
            self._doc_view.addSubview_(lbl)
            self._subviews.append(lbl)
            total_h = y_offset + 80
            self._doc_view.setFrame_(NSMakeRect(0, 0, scroll_w, total_h))
            if self._scroll_to_top:
                self._scroll.documentView().scrollPoint_(AppKit.NSMakePoint(0, 0))
            return

        # Gesamthöhe vorausberechnen
        total_h = y_offset
        gi = 0
        for _, grp in groups:
            total_h += HEADER_H
            for _ in grp:
                total_h += ROW_H_EXP if gi in self._expanded else ROW_H
                gi += 1
        has_more = self._shown < len(self._entries)
        if has_more:
            total_h += 56
        total_h += 16
        self._doc_view.setFrame_(NSMakeRect(0, 0, scroll_w, total_h))

        # ── Gruppen rendern ────────────────────────────────────────
        y = y_offset
        for group_date, grp in groups:
            # Datums-Header
            hdr_text = _date_header(group_date).upper()
            hdr = _label(
                hdr_text,
                NSMakeRect(PAD, y + 10, scroll_w - PAD * 2, 12),
                font=AppKit.NSFont.systemFontOfSize_weight_(
                    9.5, AppKit.NSFontWeightMedium
                ),
                color=_c_ter(),
            )
            self._doc_view.addSubview_(hdr)
            self._subviews.append(hdr)

            # Trennlinie neben Datum
            approx_w = len(hdr_text) * 5.8 + 10
            line_x = PAD + approx_w
            if line_x < scroll_w - PAD - 20:
                hdr_line = _sep_line(
                    NSMakeRect(line_x, y + 16, scroll_w - line_x - PAD, 1)
                )
                self._doc_view.addSubview_(hdr_line)
                self._subviews.append(hdr_line)

            y += HEADER_H

            # Abgerundeter Card-Container für die Gruppe
            grp_total_h = sum(
                ROW_H_EXP if (global_idx + ri) in self._expanded else ROW_H
                for ri in range(len(grp))
            )
            grp_card = _FlippedView.alloc().initWithFrame_(
                NSMakeRect(PAD, y, scroll_w - PAD * 2, grp_total_h)
            )
            grp_card.setWantsLayer_(True)
            grp_card.layer().setCornerRadius_(8)
            grp_card.layer().setBackgroundColor_(
                AppKit.NSColor.colorWithRed_green_blue_alpha_(
                    0.0, 0.0, 0.0, 0.0
                ).CGColor()
            )
            grp_card.layer().setBorderWidth_(0.5)
            grp_card.layer().setBorderColor_(
                AppKit.NSColor.colorWithRed_green_blue_alpha_(
                    1.0, 1.0, 1.0, 0.06
                ).CGColor()
            )
            grp_card.layer().setMasksToBounds_(True)
            self._doc_view.addSubview_(grp_card)
            self._subviews.append(grp_card)

            row_y = 0
            for row_idx, entry in enumerate(grp):
                full_text = entry.get("text", "")
                is_long = len(full_text) > PREVIEW_CHARS
                is_exp = global_idx in self._expanded
                row_h = ROW_H_EXP if is_exp else ROW_H

                # Trennlinie zwischen Zeilen
                if row_idx > 0:
                    sep_x = TIME_W + 12
                    sep = _sep_line(
                        NSMakeRect(sep_x, row_y, grp_card.frame().size.width - sep_x, 1)
                    )
                    grp_card.addSubview_(sep)
                    self._subviews.append(sep)

                row = _RowView.alloc().initWithFullText_(full_text)
                row.setFrame_(NSMakeRect(0, row_y, grp_card.frame().size.width, row_h))
                grp_card.addSubview_(row)
                self._subviews.append(row)

                try:
                    time_str = datetime.fromisoformat(entry.get("ts", "")).strftime(
                        "%H:%M"
                    )
                except Exception:
                    time_str = ""

                time_lbl = _label(
                    time_str,
                    NSMakeRect(10, (row_h - 14) / 2, TIME_W, 14),
                    font=AppKit.NSFont.monospacedSystemFontOfSize_weight_(
                        10.5, AppKit.NSFontWeightRegular
                    ),
                    color=_c_ter(),
                )
                row.addSubview_(time_lbl)

                text_x = TIME_W + 12
                text_w = (
                    grp_card.frame().size.width
                    - text_x
                    - 10
                    - (is_long and not is_exp and 30 or 0)
                )

                if is_exp:
                    txt = _label(
                        full_text,
                        NSMakeRect(text_x, 8, text_w, row_h - 16),
                        font=AppKit.NSFont.systemFontOfSize_(FONT_SIZE),
                        color=_c_text(),
                        wrap=True,
                        lines=0,
                    )
                else:
                    txt = _label(
                        full_text,
                        NSMakeRect(text_x, (row_h - 16) / 2, text_w, 16),
                        font=AppKit.NSFont.systemFontOfSize_(FONT_SIZE),
                        color=_c_text(),
                    )
                row.addSubview_(txt)

                # Mehr/Weniger-Button
                if is_long:
                    btn_label = "↑" if is_exp else "↓"
                    btn_h = 18
                    btn_y = 8 if is_exp else (row_h - btn_h) / 2
                    more_btn = AppKit.NSButton.alloc().initWithFrame_(
                        NSMakeRect(grp_card.frame().size.width - 22, btn_y, 18, btn_h)
                    )
                    more_btn.setTitle_(btn_label)
                    more_btn.setBezelStyle_(AppKit.NSBezelStyleInline)
                    more_btn.setFont_(AppKit.NSFont.systemFontOfSize_(11))
                    more_btn.setTag_(global_idx)
                    more_btn.setTarget_(self._controller)
                    more_btn.setAction_("toggleExpand:")
                    row.addSubview_(more_btn)

                row_y += row_h
                global_idx += 1

            y += grp_total_h + 10

        # Mehr-laden-Button
        if has_more:
            remaining = len(self._entries) - self._shown
            n = min(PAGE_SIZE, remaining)
            btn = AppKit.NSButton.alloc().initWithFrame_(
                NSMakeRect(PAD, y + 12, scroll_w - PAD * 2, 28)
            )
            btn.setTitle_(f"↓   {n} weitere anzeigen  ({remaining} verbleibend)")
            btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
            btn.setFont_(AppKit.NSFont.systemFontOfSize_(FONT_SIZE))
            btn.setTarget_(self._controller)
            btn.setAction_("loadMore:")
            self._doc_view.addSubview_(btn)
            self._subviews.append(btn)

    # ──────────────────────────────────────── tab navigation

    def _update_tab_pills(self, active_idx: int) -> None:
        for i, btn in enumerate(self._tab_buttons):
            is_active = i == active_idx
            color = _c_text() if is_active else _c_sub()
            weight = (
                AppKit.NSFontWeightSemibold if is_active else AppKit.NSFontWeightRegular
            )
            attrs = {
                AppKit.NSForegroundColorAttributeName: color,
                AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(
                    12.5, weight
                ),
            }
            title = AppKit.NSAttributedString.alloc().initWithString_attributes_(
                btn.title(), attrs
            )
            btn.setAttributedTitle_(title)
            bg = (
                AppKit.NSColor.colorWithRed_green_blue_alpha_(0.16, 0.16, 0.22, 1.0)
                if is_active
                else AppKit.NSColor.clearColor()
            )
            btn.layer().setBackgroundColor_(bg.CGColor())

    def _switch_tab(self, idx: int) -> None:
        self._active_tab = idx
        self._history_container.setHidden_(idx == 1)
        self._analytics_scroll.setHidden_(idx == 0)
        self._update_tab_pills(idx)
        if idx == 1:
            self._render_analytics()

    # ──────────────────────────────────────── analytics

    def _render_analytics(self) -> None:
        doc = self._analytics_doc
        for sub in list(doc.subviews()):
            sub.removeFromSuperview()

        w = max(doc.frame().size.width, WIN_W)
        analytics = _compute_analytics(self._all_entries)

        p = ANALYTICS_PAD
        g = CARD_GAP
        y = p

        # Zeile 1: WPM + Gesamte Wörter + Streak in einer Reihe
        avail = w - p * 2
        wpm_w = int(avail * 0.32)
        words_w = int(avail * 0.37)
        streak_w = avail - wpm_w - words_w - g * 2
        _build_wpm_card(
            doc,
            p,
            y,
            wpm_w,
            ROW2_H,
            analytics,
            time_saved_period=self._time_saved_period,
            controller=self._controller,
        )
        _build_total_words_card(
            doc,
            p + wpm_w + g,
            y,
            words_w,
            ROW2_H,
            analytics,
            period=self._kpi_period,
            controller=self._controller,
        )
        _build_streak_card(
            doc, p + wpm_w + words_w + g * 2, y, streak_w, ROW2_H, analytics
        )
        y += ROW2_H + g

        # Zeile 3: 4 Mini-Cards
        mini_w = (w - p * 2 - g * 3) / 4
        sessions, avg_per_day = analytics["sessions_30d"]
        acc = analytics["accuracy"]
        acc_str = f"{acc * 100:.1f}%" if acc is not None else "—"
        acc_sub = (
            f"Word Error Rate {(1 - acc) * 100:.1f}%"
            if acc is not None
            else "Noch keine Daten"
        )
        mini_cards = [
            (
                "Ø SITZUNGSDAUER",
                _fmt_duration(analytics["avg_duration_s"]),
                "min pro Diktat",
                False,
            ),
            (
                "SITZUNGEN / 30 TAGE",
                str(sessions),
                f"Ø {avg_per_day} pro Tag",
                False,
            ),
            ("GENAUIGKEIT", acc_str, acc_sub, True),
            (
                "LÄNGSTER TEXT",
                _fmt(analytics["max_session_words"]),
                "Wörter in einer Session",
                False,
            ),
        ]
        for i, (title, val, sub, accent) in enumerate(mini_cards):
            _build_mini_card(
                doc, p + i * (mini_w + g), y, mini_w, ROW3_H, title, val, sub, accent
            )
        y += ROW3_H + g

        # Zeile 4: Verlauf + produktive Tageszeiten
        bottom_card_h = 280
        bottom_w = (w - p * 2 - g) / 2
        _build_wpm_trend_card(doc, p, y, bottom_w, bottom_card_h, analytics)
        _build_productive_hours_card(
            doc,
            p + bottom_w + g,
            y,
            bottom_w,
            bottom_card_h,
            analytics,
            period=self._productive_hours_period,
            controller=self._controller,
        )
        y += bottom_card_h + p

        doc.setFrame_(NSMakeRect(0, 0, w, y))
        self._analytics_scroll.documentView().scrollPoint_(AppKit.NSMakePoint(0, 0))
