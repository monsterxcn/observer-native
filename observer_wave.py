"""Waveform model and the plot widget shared by the scope and fault windows.

The look follows the original Observer recorder window: dark plot, light grid,
one colour per channel, trigger cursor and a channel list at the right.
"""

import math

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, Gtk, Pango, PangoCairo  # noqa: E402

# Trace colours, chosen to stay legible on the white plot: the original order
# (green, yellow, blue, red, magenta, cyan) darkened for a light background.
CHANNEL_COLORS = (
    (0.06, 0.55, 0.32), (0.78, 0.55, 0.02), (0.10, 0.42, 0.86), (0.82, 0.20, 0.20),
    (0.60, 0.25, 0.82), (0.00, 0.55, 0.62), (0.88, 0.42, 0.05), (0.35, 0.43, 0.55),
    (0.10, 0.60, 0.35), (0.84, 0.30, 0.55),
)

BACKGROUND = (1.0, 1.0, 1.0)
GRID = (0.941, 0.953, 0.969)
GRID_STRONG = (0.882, 0.902, 0.929)
BORDER = (0.851, 0.878, 0.918)
TEXT = (0.420, 0.478, 0.557)
TRIGGER = (0.925, 0.600, 0.090)
CURSOR = (0.231, 0.510, 0.965)

LEFT_GUTTER = 74
RIGHT_GUTTER = 12
TOP_GUTTER = 16
BOTTOM_GUTTER = 30


def fmt_value(value):
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return ""
    if abs(value) >= 100000:
        return "{:.6g}".format(value)
    if abs(value) >= 1:
        return "{:.3f}".format(value).rstrip("0").rstrip(".")
    return "{:.6g}".format(value)


def nice_gain(span):
    """A round per-division value for a six division grid.

    Only 1/2/5 steps are used, so every grid line lands on a number ending in
    1, 2 or 5 — the way the original recorder labels its axis.
    """
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / 6.0
    power = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for step in (1, 2, 5, 10):
        if raw <= step * power:
            return step * power
    return 10 * power


class WaveChannel:
    """One trace: samples plus its presentation."""

    def __init__(self, name, samples, color, unit="", digital=False, qbit=0):
        self.name = name
        self.samples = list(samples)
        self.color = color
        self.unit = unit or ""
        self.digital = digital
        self.visible = True
        self.gain = None       # value per division; None = derived from data
        self.zoom = 1.0        # per-channel vertical magnification

    def range(self):
        if not self.samples:
            return 0.0, 1.0
        low, high = min(self.samples), max(self.samples)
        if low == high:
            low, high = low - 0.5, high + 0.5
        return low, high

    def span(self):
        """Half-height of the axis: 0 stays in the middle of the grid."""
        low, high = self.range()
        return max(abs(low), abs(high), 1e-9)

    def division(self):
        if self.gain:
            return self.gain
        # Six divisions with zero in the middle means three above and three
        # below, so the half range is what has to fit.
        return nice_gain(2.0 * self.span())

    def scaled(self, value, zoom=1.0):
        """Value around zero, magnified by ``zoom``, in grid divisions from the middle."""
        return value / self.division() * max(self.zoom, 1e-6) * zoom + 3.0


class WaveData:
    """A recording or a live capture."""

    def __init__(self, title, channels, trigger=None, code=None, when=None,
                 divider=None, address=None):
        self.title = title
        self.channels = channels
        self.trigger = trigger
        self.code = code
        self.when = when
        self.divider = divider
        self.address = address

    @property
    def points(self):
        return max((len(channel.samples) for channel in self.channels), default=0)

    def analog(self):
        return [(index, channel) for index, channel in enumerate(self.channels) if not channel.digital]

    def digital(self):
        return [(index, channel) for index, channel in enumerate(self.channels) if channel.digital]


def draw_text(context, text, x, y, size=9, color=TEXT, align="left"):
    layout = PangoCairo.create_layout(context)
    layout.set_text(text, -1)
    layout.set_font_description(Pango.FontDescription("Sans {}".format(size)))
    width, height = layout.get_pixel_size()
    if align == "right":
        x -= width
    elif align == "center":
        x -= width / 2.0
    context.set_source_rgb(*color)
    context.move_to(x, y - height / 2.0)
    PangoCairo.show_layout(context, layout)
    return width


class WavePlot(Gtk.DrawingArea):
    """Dark grid plot with zoom, pan and a measurement cursor."""

    def __init__(self):
        Gtk.DrawingArea.__init__(self)
        self.data = None
        self.active = 0
        self.cursor = None
        self.drawing = True
        self.start = 0.0
        self.end = 1.0
        self._drag = None
        self.time_mode = "point"
        self.yzoom = 1.0
        # A minimum, not a fixed width: the right-hand panel must stay visible
        # when the recorder window is not wide enough for both.
        self.set_size_request(420, 300)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK |
                        Gdk.EventMask.SCROLL_MASK)
        self.connect("draw", self.on_draw)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("scroll-event", self.on_scroll)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("notify::allocated-width", lambda *_a: self.queue_draw())
        self.cursor_listeners = []

    # -- model -----------------------------------------------------------
    def set_data(self, data):
        self.data = data
        self.reset_view()
        self.queue_draw()

    def reset_view(self):
        self.start, self.end = 0.0, 1.0
        self.cursor = None

    def grid_fractions(self):
        """Where the vertical grid lines fall, 0..1 across the plot.

        The whole recording fills the axis; the grid phase is shifted so one
        line lands exactly on the fault trigger, the way the original recorder
        lines its cursor up with a division.
        """
        trigger = getattr(self.data, "trigger", None)
        total = max(self.data.points - 1, 1) if self.data is not None else 0
        count = 10
        if trigger and total > 0:
            position = (trigger / float(total) - self.start) / max(self.end - self.start, 1e-9)
            cell = 1.0 / count
            fractions = []
            x = position % cell
            while x <= 1.0 + 1e-9:
                fractions.append(x)
                x += cell
            if fractions:
                return fractions
        return [index / float(count) for index in range(count + 1)]

    def set_active(self, index):
        self.active = index
        self.queue_draw()

    def set_drawing(self, enabled):
        self.drawing = bool(enabled)
        self.queue_draw()

    def zoom_y(self, factor):
        """Vertical zoom around the centre of the grid; >1 magnifies."""
        if self.data is None:
            return
        self.yzoom = max(0.1, min(50.0, self.yzoom * factor))
        self.queue_draw()

    def reset_y(self):
        self.yzoom = 1.0
        self.queue_draw()

    def channel_at(self, index):
        if self.data is None or not 0 <= index < len(self.data.channels):
            return None
        return self.data.channels[index]

    def notify_cursor(self):
        for listener in self.cursor_listeners:
            try:
                listener()
            except Exception:
                pass

    # -- geometry --------------------------------------------------------
    def bounds(self):
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        digital = [index for index, channel in self.data.digital()] if self.data else []
        lanes = len(digital) * 16 if self.drawing else 0
        left = LEFT_GUTTER
        right = width - RIGHT_GUTTER
        top = TOP_GUTTER
        bottom = height - BOTTOM_GUTTER - lanes
        if bottom - top < 60:
            bottom = top + 60
        return left, top, max(right, left + 40), bottom

    def sample_at(self, x):
        left, _top, right, _bottom = self.bounds()
        if self.data is None or right <= left:
            return 0
        fraction = (x - left) / float(right - left)
        fraction = max(0.0, min(1.0, fraction))
        position = self.start + fraction * (self.end - self.start)
        return int(round(position * max(self.data.points - 1, 0)))

    # -- drawing ---------------------------------------------------------
    def on_draw(self, widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(*BACKGROUND)
        context.rectangle(0, 0, width, height)
        context.fill()
        left, top, right, bottom = self.bounds()
        context.set_source_rgb(*BORDER)
        context.set_line_width(1)
        context.rectangle(left + 0.5, top + 0.5, right - left - 1, bottom - top - 1)
        context.stroke()
        self.draw_grid(context, left, top, right, bottom)
        if self.data is None:
            draw_text(context, "没有数据", (left + right) / 2.0, (top + bottom) / 2.0, 11, TEXT, "center")
            return False
        if self.drawing:
            self.draw_traces(context, left, top, right, bottom)
            self.draw_trigger(context, left, top, right, bottom)
        self.draw_time_axis(context, left, top, right, bottom)
        self.draw_cursor(context, left, top, right, bottom)
        self.draw_lanes(context, left, bottom, right, height)
        return False

    def draw_grid(self, context, left, top, right, bottom):
        context.set_line_width(1)
        for fraction in self.grid_fractions():
            x = left + (right - left) * fraction
            context.set_source_rgb(*GRID)
            context.move_to(x, top)
            context.line_to(x, bottom)
            context.stroke()
        for index in range(1, 6):
            y = top + (bottom - top) * index / 6.0
            context.set_source_rgb(*(GRID_STRONG if index == 3 else GRID))
            context.move_to(left, y)
            context.line_to(right, y)
            context.stroke()
        # y labels of the active channel
        channel = self.channel_at(self.active)
        if channel is not None and not channel.digital:
            division = channel.division()
            for index in range(7):
                # Zero sits on the middle line; each step is a round number.
                value = (3 - index) * division / max(channel.zoom * self.yzoom, 1e-6)
                y = top + (bottom - top) * index / 6.0
                draw_text(context, fmt_value(round(value, 6)), left - 8, y, 9,
                          channel.color, "right")
            if channel.unit:
                draw_text(context, channel.unit, 6, top + 8, 9, channel.color, "left")

    def visible_range(self):
        if self.data is None:
            return 0, 0
        total = max(self.data.points - 1, 0)
        return int(self.start * total), int(self.end * total)

    def draw_traces(self, context, left, top, right, bottom):
        first, last = self.visible_range()
        if last <= first:
            total = max(self.data.points - 1, 1)
            first, last = 0, total
        span = float(max(last - first, 1))
        context.save()
        context.rectangle(left + 1, top + 1, right - left - 2, bottom - top - 2)
        context.clip()
        for _index, channel in self.data.analog():
            if not channel.visible or len(channel.samples) < 2:
                continue
            context.set_source_rgba(channel.color[0], channel.color[1], channel.color[2], 0.95)
            context.set_line_width(1.3)
            step = max(1, int(span / max(right - left, 1)) + 1)
            moved = False
            for sample in range(first, min(last, len(channel.samples) - 1) + 1, step):
                value = channel.samples[sample]
                x = left + (right - left) * (sample - first) / span
                y = bottom - (bottom - top) * channel.scaled(value, self.yzoom) / 6.0
                if not moved:
                    context.move_to(x, y)
                    moved = True
                else:
                    context.line_to(x, y)
            if not moved:
                continue
            context.stroke()
        context.restore()

    def draw_trigger(self, context, left, top, right, bottom):
        trigger = self.data.trigger
        if not trigger:
            return
        total = max(self.data.points - 1, 1)
        position = trigger / float(total)
        if not self.start <= position <= self.end:
            return
        x = left + (right - left) * (position - self.start) / max(self.end - self.start, 1e-6)
        context.set_source_rgba(*TRIGGER, 0.9)
        context.set_line_width(1.2)
        context.set_dash([4, 3])
        context.move_to(x, top)
        context.line_to(x, bottom)
        context.stroke()
        context.set_dash([])
        context.move_to(x - 4, top)
        context.line_to(x + 4, top)
        context.line_to(x, top + 6)
        context.close_path()
        context.fill()

    def draw_time_axis(self, context, left, top, right, bottom):
        if self.data is None:
            return
        first, last = self.visible_range()
        previous = None
        # Labels sit on the same grid the trigger is aligned to.
        for fraction in self.grid_fractions():
            if fraction < 0.02 or fraction > 0.98:
                continue
            x = left + (right - left) * fraction
            position = first + int(round((last - first) * fraction))
            if self.time_mode == "ms" and self.data.divider:
                label = "{:.1f}".format(position * self.data.divider / 1000.0)
            else:
                label = "{}".format(position)
            if label != previous:
                draw_text(context, label, x, bottom + 12, 9, TEXT, "center")
            previous = label

    def draw_cursor(self, context, left, top, right, bottom):
        if self.cursor is None or self.data is None:
            return
        total = max(self.data.points - 1, 1)
        position = self.cursor / float(total)
        if not self.start <= position <= self.end:
            return
        x = left + (right - left) * (position - self.start) / max(self.end - self.start, 1e-6)
        context.set_source_rgba(CURSOR[0], CURSOR[1], CURSOR[2], 0.65)
        context.set_line_width(1)
        context.move_to(x, top)
        context.line_to(x, bottom)
        context.stroke()

    def draw_lanes(self, context, left, plot_bottom, right, height):
        if self.data is None or not self.drawing:
            return
        lanes = self.data.digital()
        if not lanes:
            return
        y = plot_bottom + BOTTOM_GUTTER
        for index, channel in lanes:
            if not channel.visible or not channel.samples:
                continue
            label = channel.name
            draw_text(context, label, left - 8, y + 7, 8, channel.color, "right")
            context.set_source_rgba(channel.color[0], channel.color[1], channel.color[2], 0.9)
            context.set_line_width(1.1)
            total = max(self.data.points - 1, 1)
            first, last = self.visible_range()
            step = max(1, int((last - first) / max(right - left, 1)) + 1)
            previous = None
            for sample in range(first, min(last, len(channel.samples) - 1) + 1, step):
                x = left + (right - left) * (sample - first) / max(last - first, 1)
                value = y + (2 if channel.samples[sample] else 12)
                if previous is None:
                    context.move_to(x, value)
                else:
                    context.line_to(x, previous)
                    context.line_to(x, value)
                previous = value
            if previous is not None:
                context.line_to(right, previous)
                context.stroke()
            y += 16

    # -- interaction -----------------------------------------------------
    def on_motion(self, _widget, event):
        if self._drag is not None:
            left, _top, right, _bottom = self.bounds()
            delta = (event.x - self._drag) / float(max(right - left, 1))
            width = self.end - self.start
            shift = -delta * width
            self.start = max(0.0, min(1.0 - width, self.start + shift))
            self.end = self.start + width
            self._drag = event.x
            self.queue_draw()
            return True
        if self.data is None:
            return False
        self.cursor = self.sample_at(event.x)
        self.notify_cursor()
        self.queue_draw()
        return False

    def on_leave(self, *_args):
        if self._drag is None and self.cursor is not None:
            self.cursor = None
            self.notify_cursor()
            self.queue_draw()
        return False

    def on_scroll(self, _widget, event):
        if self.data is None:
            return False
        total = max(self.data.points - 1, 1)
        position = self.sample_at(event.x) / float(total)
        step = getattr(event, "delta_y", 0)
        if step > 0:
            factor = 0.8
        elif step < 0:
            factor = 1.25
        else:
            factor = 0.8 if getattr(event, "direction", 0) == Gdk.ScrollDirection.DOWN else 1.25
        if event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            self.zoom_y(1.0 / factor)
            return True
        width = max(0.02, min(1.0, (self.end - self.start) * factor))
        self.start = max(0.0, min(1.0 - width, position - width * (position - self.start) / max(self.end - self.start, 1e-6)))
        self.end = self.start + width
        self.queue_draw()
        return True

    def on_press(self, _widget, event):
        if event.button == 1:
            self._drag = event.x
            return True
        if event.button == 2:
            self.reset_view()
            self.queue_draw()
        return False

    def on_release(self, _widget, event):
        if event.button == 1:
            if self._drag is not None and abs(event.x - self._drag) < 2:
                self.cursor = self.sample_at(event.x)
                self.notify_cursor()
            self._drag = None
            return True
        return False


def wave_from_scope(scope):
    channels = []
    for index, name in enumerate(scope.channels):
        samples = scope.samples[index] if index < len(scope.samples) else []
        digital = bool(samples) and all(value in (0, 1) for value in samples[:32])
        channels.append(WaveChannel(name, samples, CHANNEL_COLORS[index % len(CHANNEL_COLORS)],
                                    "", digital=digital))
    return WaveData(scope.device, channels)


def wave_from_fault(fault, title=None):
    channels = []
    for index, name in enumerate(fault.channels):
        samples = fault.samples[index] if index < len(fault.samples) else []
        unit = fault.units[index] if index < len(fault.units) else ""
        # Digital channels in a FLT record never carry a unit; an analog trace
        # that happens to start at 0/1 (转矩给定, 转速) must stay analog.
        digital = bool(samples) and not unit and all(value in (0, 1) for value in samples)
        channels.append(WaveChannel(name, samples, CHANNEL_COLORS[index % len(CHANNEL_COLORS)],
                                    unit, digital=digital))
    return WaveData(title or fault.device, channels, trigger=fault.trigger_index,
                    code=fault.code, when=fault.timestamp, divider=fault.sample_divider)
