"""
Recording/Processing/Download-Overlay: kleines Pill am unteren Bildschirmrand.

Zustände:
  show_recording(get_rms)                   → Echtzeit Balken-Visualizer (130×24)
  show_processing()                         → Rotierender Ring            (24×24, Fade)
  show_downloading(name, pct, dl, tot, eta) → Blue Fill-Balken           (130×24)
  show_initializing(name)                   → ⠋ Initialisiere …          (130×24)
  show_ready()                              → ✓ Modell bereit            (130×24, auto-hide)
  show_copied()                             → ✓ Text in Zwischenablage kopiert (220×24, auto-hide)
  show_sent_with_clipboard_notice()         → Browser-Best-Effort-Hinweis (520×24, auto-hide)
  hide()                                    → ausblenden

Design: Void Signal — near-black, Rose (Aufnahme) + Sky Blue (Info), kühles Off-White.
"""

import math
import random

import AppKit
import objc
from Foundation import (
    NSOperationQueue,
    NSMakeRect,
    NSRunLoopCommonModes,
    NSTimer,
)

from ui.overlay_levels import VisualLevelMapper

_BG = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.04, 0.04, 0.06, 0.93)
_ROSE = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.95, 0.40, 0.55, 1.0)
_VIOLET = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.58, 0.35, 1.0, 1.0)
_BLUE = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.40, 0.80, 1.0, 1.0)
_BLUE_FILL = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.40, 0.80, 1.0, 0.88)
_TEXT = AppKit.NSColor.colorWithRed_green_blue_alpha_(0.87, 0.90, 0.95, 1.0)
_SPIN = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

_NUM_BARS = 9
_BAR_W = 4
_BAR_GAP = 3


def _on_main(fn):
    NSOperationQueue.mainQueue().addOperationWithBlock_(fn)


def _timer(interval, target, selector, repeats=True):
    timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
        interval, target, selector, None, repeats
    )
    AppKit.NSRunLoop.mainRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
    return timer


# ── Balken-Visualizer ──────────────────────────────────────────────────────────
class BarVisualizerView(AppKit.NSView):
    """Musik-Equalizer Balken — Amplitude folgt Mikrofon-Pegel."""

    def initWithFrame_(self, frame):
        self = objc.super(BarVisualizerView, self).initWithFrame_(frame)
        if self is None:
            return None
        self._amplitude = 0.0
        self._get_rms = None
        self._glow_view = None
        self._level_mapper = VisualLevelMapper()
        self._phases = [random.uniform(0, 2 * math.pi) for _ in range(_NUM_BARS)]
        self._freqs = [
            0.10 + 0.018 * i + random.uniform(-0.008, 0.008) for i in range(_NUM_BARS)
        ]
        mid = (_NUM_BARS - 1) / 2.0
        self._weights = [
            0.55 + 0.45 * math.exp(-0.5 * ((i - mid) / (mid * 0.65)) ** 2)
            for i in range(_NUM_BARS)
        ]
        return self

    def setGetRms_(self, fn):
        self._get_rms = fn

    def setGlowView_(self, view):
        self._glow_view = view

    def tick_(self, _timer):
        for i in range(_NUM_BARS):
            self._phases[i] += self._freqs[i]
        if self._get_rms:
            try:
                rms = float(self._get_rms())
                raw = self._level_mapper.map(rms)
                alpha = 0.35 if raw > self._amplitude else 0.10
                self._amplitude = alpha * raw + (1 - alpha) * self._amplitude
            except Exception as e:
                print(f"[Overlay] RMS-Abfrage fehlgeschlagen: {e}")
        elif self._amplitude > 0.0:
            self._amplitude *= 0.92
        if self._glow_view is not None:
            opacity = 0.20 + 0.75 * self._amplitude
            radius = 12.0 + 14.0 * self._amplitude
            self._glow_view.setGlow_radius_opacity_(_VIOLET, radius, opacity)
        self.setNeedsDisplay_(True)
        self.displayIfNeeded()

    def drawRect_(self, rect):
        w = self.bounds().size.width
        h = self.bounds().size.height

        AppKit.NSColor.clearColor().set()
        AppKit.NSRectFill(rect)

        total_w = _NUM_BARS * _BAR_W + (_NUM_BARS - 1) * _BAR_GAP
        start_x = (w - total_w) / 2.0
        min_bar_h = float(_BAR_W)  # Mindesthöhe = Breite → perfekter Kreis
        max_bar_h = h - 4.0  # 2px Abstand oben und unten
        amp = max(0.12, self._amplitude)

        for i in range(_NUM_BARS):
            factor = 0.5 + 0.5 * abs(math.sin(self._phases[i]))
            bar_h = (
                min_bar_h + (max_bar_h - min_bar_h) * amp * self._weights[i] * factor
            )
            bar_h = max(min_bar_h, min(max_bar_h, bar_h))
            x = start_x + i * (_BAR_W + _BAR_GAP)
            y = (h - bar_h) / 2.0
            opacity = 0.55 + 0.45 * self._weights[i]
            _VIOLET.colorWithAlphaComponent_(opacity).setFill()
            path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                NSMakeRect(x, y, _BAR_W, bar_h), _BAR_W / 2.0, _BAR_W / 2.0
            )
            path.fill()


# ── Rotierender Ring ───────────────────────────────────────────────────────────
_SPEED_NORMAL = 10.0  # Grad pro Tick (30 fps → ~300°/s)
_SPEED_BURST = 26.0  # Burst-Geschwindigkeit beim Flash
_SPEED_DECAY = 0.9  # Abbremskoeffizient pro Tick (multiplikativ)


class RotatingRingView(AppKit.NSView):
    """Drehender Arc-Ring — Processing-Indikator. Farbe per setColor_ änderbar."""

    def initWithFrame_(self, frame):
        self = objc.super(RotatingRingView, self).initWithFrame_(frame)
        if self is None:
            return None
        self._angle = 90.0
        self._color = _BLUE
        self._speed = _SPEED_NORMAL
        return self

    def setColor_(self, color):
        self._color = color
        self.setNeedsDisplay_(True)

    def setColorAnimated_(self, color):
        """Rose-Flash: sofortiger Farbsnap + Drehzahl-Burst."""
        self._color = color
        self._speed = _SPEED_BURST
        self.setNeedsDisplay_(True)

    def tick_(self, _timer):
        self._angle = (self._angle + self._speed) % 360.0
        # Geschwindigkeit exponentiell auf Normal abbremsen
        if self._speed > _SPEED_NORMAL:
            self._speed = max(_SPEED_NORMAL, self._speed * _SPEED_DECAY)
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        w = self.bounds().size.width
        h = self.bounds().size.height
        cx = w / 2.0
        cy = h / 2.0
        r = min(w, h) / 2.0 - 2.0
        sw = 2.0

        AppKit.NSColor.clearColor().set()
        AppKit.NSRectFill(rect)

        # Hintergrund-Ring (dezent)
        self._color.colorWithAlphaComponent_(0.15).setStroke()
        bg = AppKit.NSBezierPath.bezierPathWithOvalInRect_(
            NSMakeRect(cx - r, cy - r, r * 2, r * 2)
        )
        bg.setLineWidth_(sw)
        bg.stroke()

        # Rotierender Arc (270°)
        self._color.setStroke()
        arc = AppKit.NSBezierPath.bezierPath()
        arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
            AppKit.NSMakePoint(cx, cy), r, self._angle, self._angle + 270.0
        )
        arc.setLineWidth_(sw)
        arc.setLineCapStyle_(AppKit.NSLineCapStyleRound)
        arc.stroke()


# ── Glow-Pill ─────────────────────────────────────────────────────────────────
class GlowPillView(AppKit.NSView):
    """Füllt das gesamte Fenster (inkl. Glow-Padding), zeichnet Pill + Glow via NSShadow."""

    def initWithFrame_(self, frame):
        self = objc.super(GlowPillView, self).initWithFrame_(frame)
        if self is None:
            return None
        self._glow_color = _VIOLET
        self._glow_radius = 0.0
        self._glow_opacity = 0.0
        return self

    def setGlow_radius_opacity_(self, color, radius, opacity):
        self._glow_color = color
        self._glow_radius = radius
        self._glow_opacity = opacity
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        AppKit.NSColor.clearColor().set()
        AppKit.NSRectFill(rect)

        bounds = self.bounds()
        pad = RecordingOverlay._GLOW_PAD
        r = RecordingOverlay._RADIUS
        pill = NSMakeRect(
            pad,
            pad,
            bounds.size.width - 2 * pad,
            bounds.size.height - 2 * pad,
        )
        path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            pill, r, r
        )

        AppKit.NSGraphicsContext.saveGraphicsState()
        if self._glow_opacity > 0.0 and self._glow_color is not None:
            shadow = AppKit.NSShadow.alloc().init()
            shadow.setShadowColor_(
                self._glow_color.colorWithAlphaComponent_(self._glow_opacity)
            )
            shadow.setShadowBlurRadius_(self._glow_radius)
            shadow.setShadowOffset_(AppKit.NSMakeSize(0, 0))
            shadow.set()
        _BG.setFill()
        path.fill()
        AppKit.NSGraphicsContext.restoreGraphicsState()


# ── Overlay ────────────────────────────────────────────────────────────────────
class RecordingOverlay:
    _WIDTH = 130
    _WIDTH_COPIED = 220
    _WIDTH_SENT_NOTICE = 520
    _HEIGHT = 24
    _BOTTOM = 64
    _RADIUS = 12
    _GLOW_PAD = 24  # Fenster-Padding damit Shadow außerhalb der Pill sichtbar ist

    def __init__(self):
        self._window = None
        self._glow_view = None
        self._pill_view = None
        self._fill_view = None
        self._label = None
        self._bar_view = None
        self._ring_view = None
        self._current_width = self._WIDTH
        self._spin_idx = 0
        self._spin_timer = None
        self._hide_timer = None
        self._bar_timer = None
        self._ring_timer = None
        self._fade_timer = None
        self._fade_completion = None
        self._fade_step_size = 0.0
        self._fade_direction = 0
        self._shrink_timer = None
        self._shrink_step = 0
        self._shrink_steps = 0
        self._shrink_start = self._WIDTH
        self._spin_text = ""
        self._bloom_timer = None
        self._bloom_t = 0.0
        _on_main(self._build)

    # ──────────────────────────────────────── public API

    def show_recording(self, get_rms=None):
        _on_main(lambda: self._set_recording(get_rms))

    def show_processing(self):
        _on_main(self._set_processing)

    def show_downloading(self, model_name, pct, dl_bytes, total_bytes, eta_s):
        _on_main(
            lambda: self._set_downloading(model_name, pct, dl_bytes, total_bytes, eta_s)
        )

    def show_initializing(self, model_name):
        _on_main(lambda: self._set_initializing(model_name))

    def update_spinner_text(self, text: str):
        _on_main(lambda: self._do_update_spinner_text(text))

    def _do_update_spinner_text(self, text: str):
        if self._spin_timer:
            self._spin_text = text
            self._update_spinner_label()

    def show_ready(self):
        _on_main(self._set_ready)

    def show_copied(self):
        _on_main(self._set_copied)

    def show_sent_with_clipboard_notice(self):
        _on_main(self._set_sent_with_clipboard_notice)

    def show_clipboard_flash(self):
        _on_main(self._set_clipboard_flash)

    def hide(self):
        _on_main(self._hide)

    # ──────────────────────────────────────── build

    def _build(self):
        w, h = self._WIDTH, self._HEIGHT
        pad = self._GLOW_PAD
        frame = self._active_screen_frame()
        x = frame.origin.x + (frame.size.width - w) / 2 - pad
        y = frame.origin.y + self._BOTTOM - pad

        panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, w + 2 * pad, h + 2 * pad),
            AppKit.NSWindowStyleMaskBorderless
            | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered,
            False,
        )
        panel.setLevel_(AppKit.NSFloatingWindowLevel + 1)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(False)
        panel.setIgnoresMouseEvents_(True)
        panel.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorStationary
        )

        content = panel.contentView()
        content.setWantsLayer_(True)
        # Kein Background, kein masksToBounds — nur transparenter Container
        content.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())

        resize_mask = AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable

        # ── GlowPillView (füllt das gesamte Fenster, zeichnet Pill + Glow) ──
        glow = GlowPillView.alloc().initWithFrame_(
            NSMakeRect(0, 0, w + 2 * pad, h + 2 * pad)
        )
        glow.setWantsLayer_(True)
        glow.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())
        glow.setAutoresizingMask_(resize_mask)
        content.addSubview_(glow)
        self._glow_view = glow

        # ── Pill-Layer (clippt Kinder, transparenter Hintergrund) ─────────
        pill = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(pad, pad, w, h))
        pill.setWantsLayer_(True)
        pill.setAutoresizingMask_(resize_mask)
        pill.layer().setCornerRadius_(self._RADIUS)
        pill.layer().setBackgroundColor_(AppKit.NSColor.clearColor().CGColor())
        pill.layer().setMasksToBounds_(True)
        content.addSubview_(pill)
        self._pill_view = pill

        # Fill-View (Fortschrittsbalken — sky blue)
        fill = AppKit.NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 0, h))
        fill.setWantsLayer_(True)
        fill.layer().setBackgroundColor_(_BLUE_FILL.CGColor())
        pill.addSubview_(fill)
        self._fill_view = fill

        # Balken-Visualizer
        bar = BarVisualizerView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
        bar.setHidden_(True)
        pill.addSubview_(bar)
        self._bar_view = bar

        # Rotierender Ring
        ring_size = h - 4
        ring_off = 2
        ring = RotatingRingView.alloc().initWithFrame_(
            NSMakeRect(ring_off, ring_off, ring_size, ring_size)
        )
        ring.setHidden_(True)
        pill.addSubview_(ring)
        self._ring_view = ring

        # Text-Label
        label_h = 16
        label_y = (h - label_h) / 2
        label = AppKit.NSTextField.alloc().initWithFrame_(
            NSMakeRect(0, label_y, w, label_h)
        )
        label.setEditable_(False)
        label.setSelectable_(False)
        label.setBordered_(False)
        label.setDrawsBackground_(False)
        label.setTextColor_(_TEXT)
        label.setFont_(
            AppKit.NSFont.systemFontOfSize_weight_(11.0, AppKit.NSFontWeightMedium)
        )
        label.setAlignment_(AppKit.NSTextAlignmentCenter)
        label.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        pill.addSubview_(label)
        self._label = label
        self._window = panel

    # ──────────────────────────────────────── state setters

    def _set_recording(self, get_rms):
        if not self._window:
            self._build()
        self._cancel_hide_timer()
        self._cancel_fade_timer()
        self._cancel_shrink_timer()
        self._stop_spinner()
        self._stop_ring()
        self._stop_bar_timer()
        self._label.setHidden_(True)
        self._set_fill(0)
        self._resize_and_position(self._WIDTH)
        self._bar_view.setHidden_(False)
        self._bar_view.setGetRms_(get_rms)
        self._bar_view.setGlowView_(self._glow_view)
        self._bar_view._amplitude = 0.0
        self._bar_view._level_mapper.reset()
        self._set_glow(
            _VIOLET, radius=12.0, opacity=0.20
        )  # Startwert — wächst mit Lautstärke
        self._bar_timer = _timer(1 / 30, self._bar_view, "tick:")
        self._window.setLevel_(AppKit.NSFloatingWindowLevel + 1)
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()

    def _set_processing(self):
        if not self._window:
            return
        self._cancel_hide_timer()
        self._stop_spinner()
        self._cancel_fade_timer()

        if self._window.isVisible():
            self._start_shrink_animation()
        else:
            self._stop_bar_timer()
            self._bar_view.setHidden_(True)
            self._label.setHidden_(True)
            self._set_fill(0)
            self._resize_and_position(self._HEIGHT)
            self._show_ring_centered()
            self._set_glow(_BLUE, radius=12.0, opacity=0.55)
            self._window.setAlphaValue_(1.0)
            self._window.orderFrontRegardless()

    def _set_downloading(self, model_name, pct, dl_bytes, total_bytes, eta_s):
        if not self._window:
            return
        self._cancel_hide_timer()
        self._stop_spinner()
        self._stop_bar_timer()
        self._stop_ring()
        self._cancel_fade_timer()
        self._cancel_shrink_timer()
        self._bar_view.setHidden_(True)
        self._label.setHidden_(False)
        self._resize_and_position(self._WIDTH)
        self._set_fill(pct / 100.0)
        dl_mb = dl_bytes / 1_048_576
        tot_mb = total_bytes / 1_048_576
        eta_str = f"~{int(eta_s)}s" if eta_s > 2 else "…"
        pct_str = f"{int(pct)}%"
        size_str = f"{dl_mb:.0f}/{tot_mb:.0f}MB" if tot_mb > 0 else f"{dl_mb:.0f}MB"
        self._set_glow(_BLUE, radius=12.0, opacity=0.50)
        self._label.setStringValue_(f"↓  {pct_str}  {size_str}  {eta_str}")
        if pct > 30:
            self._label.setTextColor_(
                AppKit.NSColor.colorWithRed_green_blue_alpha_(0.04, 0.06, 0.10, 1.0)
            )
        else:
            self._label.setTextColor_(_TEXT)
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()

    def _set_initializing(self, model_name):
        if not self._window:
            return
        self._cancel_hide_timer()
        self._stop_bar_timer()
        self._stop_ring()
        self._cancel_fade_timer()
        self._cancel_shrink_timer()
        self._bar_view.setHidden_(True)
        self._label.setHidden_(False)
        self._label.setTextColor_(_TEXT)
        self._resize_and_position(self._WIDTH)
        self._set_fill(0)
        self._set_glow(_BLUE, radius=10.0, opacity=0.40)
        self._start_spinner("Initialisiere …")

    def _set_ready(self):
        if not self._window:
            return
        self._stop_spinner()
        self._stop_bar_timer()
        self._stop_ring()
        self._cancel_fade_timer()
        self._cancel_shrink_timer()
        self._bar_view.setHidden_(True)
        self._label.setHidden_(False)
        self._label.setTextColor_(_BLUE)
        self._resize_and_position(self._WIDTH)
        self._set_fill(0)
        self._label.setStringValue_("✓  Modell bereit")
        self._set_glow(_BLUE, radius=14.0, opacity=0.65)
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()
        self._hide_timer = _timer(1.5, self, "autoHide:", repeats=False)

    def _set_copied(self):
        # Altes Fenster schließen und frisch aufbauen — vermeidet Zustandsprobleme
        # nach Shrink-/Fade-Animation des Processing-States
        self._hide()
        self._build()
        if not self._window:
            return
        self._label.setHidden_(False)
        self._label.setTextColor_(_BLUE)
        self._resize_and_position(self._WIDTH_COPIED)
        self._label.setStringValue_("✓  Text in Zwischenablage kopiert")
        self._set_glow(_BLUE, radius=14.0, opacity=0.65)
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()
        self._hide_timer = _timer(2.5, self, "autoHide:", repeats=False)

    def _set_sent_with_clipboard_notice(self):
        # Altes Fenster schließen und frisch aufbauen — vermeidet Zustandsprobleme
        # nach Shrink-/Fade-Animation des Processing-States
        self._hide()
        self._build()
        if not self._window:
            return
        self._label.setHidden_(False)
        self._label.setTextColor_(_BLUE)
        self._resize_and_position(self._WIDTH_SENT_NOTICE)
        self._label.setStringValue_(
            "Text gesendet. Falls nichts eingefügt wurde: Text liegt in der Zwischenablage."
        )
        self._set_glow(_BLUE, radius=14.0, opacity=0.65)
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()
        self._hide_timer = _timer(3.5, self, "autoHide:", repeats=False)

    _BLOOM_PEAK_RADIUS = 30.0
    _BLOOM_PEAK_OPACITY = 1.0
    _BLOOM_REST_RADIUS = 14.0
    _BLOOM_REST_OPACITY = 0.60
    _BLOOM_DURATION = 0.70

    def _set_clipboard_flash(self):
        if not self._window:
            return
        self._cancel_hide_timer()
        self._cancel_bloom_timer()
        # Ring: Farbsnap + Drehzahl-Burst
        if self._ring_view and not self._ring_view.isHidden():
            self._ring_view.setColorAnimated_(_ROSE)
        else:
            self._stop_bar_timer()
            self._stop_spinner()
            self._cancel_shrink_timer()
            if self._bar_view:
                self._bar_view.setHidden_(True)
            if self._label:
                self._label.setHidden_(True)
            self._set_fill(0)
            self._resize_and_position(self._HEIGHT)
            self._show_ring_centered()
            self._ring_view.setColorAnimated_(_ROSE)
            self._window.setAlphaValue_(1.0)
            self._window.orderFrontRegardless()
        # Glow-Bloom: peak → ruhiger Rose-Glow
        self._set_glow(
            _ROSE, radius=self._BLOOM_PEAK_RADIUS, opacity=self._BLOOM_PEAK_OPACITY
        )
        self._bloom_t = 0.0
        self._bloom_timer = _timer(1 / 30, self, "tickBloom:")
        self._hide_timer = _timer(1.5, self, "autoHide:", repeats=False)

    def tickBloom_(self, timer):
        step = (1 / 30) / self._BLOOM_DURATION
        self._bloom_t = min(1.0, self._bloom_t + step)
        # ease-out cubic: schnell nach vorne, weich landen
        t = 1.0 - (1.0 - self._bloom_t) ** 3
        radius = (
            self._BLOOM_PEAK_RADIUS
            + (self._BLOOM_REST_RADIUS - self._BLOOM_PEAK_RADIUS) * t
        )
        opacity = (
            self._BLOOM_PEAK_OPACITY
            + (self._BLOOM_REST_OPACITY - self._BLOOM_PEAK_OPACITY) * t
        )
        self._set_glow(_ROSE, radius=radius, opacity=opacity)
        if self._bloom_t >= 1.0:
            timer.invalidate()
            self._bloom_timer = None

    def _cancel_bloom_timer(self):
        if self._bloom_timer:
            self._bloom_timer.invalidate()
            self._bloom_timer = None

    def autoHide_(self, _):
        self._hide_timer = None
        self._hide()

    def _hide(self):
        if not self._window:
            return
        self._stop_spinner()
        self._stop_bar_timer()
        self._stop_ring()
        self._cancel_hide_timer()
        self._cancel_fade_timer()
        self._cancel_shrink_timer()
        self._cancel_bloom_timer()
        self._window.close()
        self._window = None
        self._glow_view = None
        self._pill_view = None
        self._fill_view = None
        self._bar_view = None
        self._ring_view = None
        self._label = None

    # ──────────────────────────────────────── fade helpers

    def _fade_out_then(self, completion, duration: float = 0.12):
        self._cancel_fade_timer()
        self._window.setAlphaValue_(1.0)
        steps = max(1, int(duration * 30))
        self._fade_step_size = 1.0 / steps
        self._fade_direction = -1
        self._fade_completion = completion
        self._fade_timer = _timer(1 / 30, self, "tickFade:")

    def _fade_in(self, duration: float = 0.10):
        self._cancel_fade_timer()
        self._window.setAlphaValue_(0.0)
        self._window.orderFrontRegardless()
        steps = max(1, int(duration * 30))
        self._fade_step_size = 1.0 / steps
        self._fade_direction = 1
        self._fade_completion = None
        self._fade_timer = _timer(1 / 30, self, "tickFade:")

    def tickFade_(self, _):
        current = self._window.alphaValue()
        new_alpha = max(
            0.0, min(1.0, current + self._fade_direction * self._fade_step_size)
        )
        self._window.setAlphaValue_(new_alpha)
        if self._fade_direction == -1 and new_alpha <= 0.0:
            self._cancel_fade_timer()
            cb = self._fade_completion
            self._fade_completion = None
            if cb:
                cb()
        elif self._fade_direction == 1 and new_alpha >= 1.0:
            self._cancel_fade_timer()

    def _cancel_hide_timer(self):
        if self._hide_timer:
            self._hide_timer.invalidate()
            self._hide_timer = None

    def _cancel_fade_timer(self):
        if self._fade_timer:
            self._fade_timer.invalidate()
            self._fade_timer = None

    # ──────────────────────────────────────── shrink animation

    _SHRINK_DURATION = 0.24
    _SHRINK_FPS = 60

    def _start_shrink_animation(self):
        self._cancel_shrink_timer()
        self._shrink_start = self._current_width
        self._shrink_step = 0
        self._shrink_steps = max(1, int(self._SHRINK_DURATION * self._SHRINK_FPS))
        self._shrink_timer = _timer(1 / self._SHRINK_FPS, self, "tickShrink:")

    def tickShrink_(self, timer):
        self._shrink_step += 1
        t = self._shrink_step / self._shrink_steps
        t_ease = 1 - (1 - t) ** 3
        end_w = self._HEIGHT
        w = int(self._shrink_start + (end_w - self._shrink_start) * t_ease)
        w = max(end_w, w)
        pad = self._GLOW_PAD
        frame = self._active_screen_frame()
        x = frame.origin.x + (frame.size.width - w) / 2 - pad
        y = frame.origin.y + self._BOTTOM - pad
        self._window.setFrame_display_(
            NSMakeRect(x, y, w + 2 * pad, self._HEIGHT + 2 * pad), False
        )
        self._current_width = w
        bar_alpha = max(0.0, 1.0 - t / 0.5)
        self._bar_view.setAlphaValue_(bar_alpha)

        if self._shrink_step >= self._shrink_steps:
            timer.invalidate()
            self._shrink_timer = None
            self._stop_bar_timer()
            self._bar_view.setHidden_(True)
            self._bar_view.setAlphaValue_(1.0)
            self._label.setHidden_(True)
            self._set_fill(0)
            self._resize_and_position(end_w)
            self._show_ring_centered()
            self._set_glow(_BLUE, radius=12.0, opacity=0.55)
            self._fade_in(duration=0.10)

    def _cancel_shrink_timer(self):
        if self._shrink_timer:
            self._shrink_timer.invalidate()
            self._shrink_timer = None
            if self._bar_view:
                self._bar_view.setAlphaValue_(1.0)

    def _show_ring_centered(self):
        size = self._HEIGHT - 4
        off = 2
        self._ring_view.setFrame_(NSMakeRect(off, off, size, size))
        self._ring_view.setColor_(_BLUE)
        self._ring_view.setHidden_(False)
        if self._ring_timer is None:
            self._ring_timer = _timer(1 / 30, self._ring_view, "tick:")

    # ──────────────────────────────────────── layout helpers

    def _resize_and_position(self, w: int):
        pad = self._GLOW_PAD
        frame = self._active_screen_frame()
        x = frame.origin.x + (frame.size.width - w) / 2 - pad
        y = frame.origin.y + self._BOTTOM - pad
        self._window.setFrame_display_(
            NSMakeRect(x, y, w + 2 * pad, self._HEIGHT + 2 * pad), False
        )
        self._current_width = w

    def _active_screen_frame(self):
        mouse = AppKit.NSEvent.mouseLocation()
        for screen in AppKit.NSScreen.screens():
            if AppKit.NSPointInRect(mouse, screen.frame()):
                return screen.frame()
        return AppKit.NSScreen.mainScreen().frame()

    def _reposition(self):
        pad = self._GLOW_PAD
        frame = self._active_screen_frame()
        x = frame.origin.x + (frame.size.width - self._current_width) / 2 - pad
        y = frame.origin.y + self._BOTTOM - pad
        self._window.setFrameOrigin_(AppKit.NSMakePoint(x, y))

    def _set_fill(self, fraction):
        if self._fill_view:
            w = max(0.0, min(1.0, fraction)) * self._current_width
            self._fill_view.setFrame_(NSMakeRect(0, 0, w, self._HEIGHT))

    # ──────────────────────────────────────── spinner helpers (Text)

    def _start_spinner(self, text):
        self._spin_text = text
        self._spin_idx = 0
        self._update_spinner_label()
        self._reposition()
        self._window.setAlphaValue_(1.0)
        self._window.orderFrontRegardless()
        if self._spin_timer is None:
            self._spin_timer = _timer(0.1, self, "tickSpinner:")

    def tickSpinner_(self, _):
        self._spin_idx = (self._spin_idx + 1) % len(_SPIN)
        self._update_spinner_label()

    def _update_spinner_label(self):
        if self._label:
            self._label.setStringValue_(f"{_SPIN[self._spin_idx]}  {self._spin_text}")

    def _stop_spinner(self):
        if self._spin_timer:
            self._spin_timer.invalidate()
            self._spin_timer = None

    # ──────────────────────────────────────── glow helper

    def _set_glow(self, color, radius: float = 16.0, opacity: float = 0.75):
        if not self._glow_view:
            return
        self._glow_view.setGlow_radius_opacity_(color, radius, opacity)

    # ──────────────────────────────────────── bar / ring timer helpers

    def _stop_bar_timer(self):
        if self._bar_timer:
            self._bar_timer.invalidate()
            self._bar_timer = None

    def _stop_ring(self):
        if self._ring_timer:
            self._ring_timer.invalidate()
            self._ring_timer = None
        if self._ring_view and not self._ring_view.isHidden():
            self._ring_view.setHidden_(True)
