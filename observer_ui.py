"""GTK port of the Longyuan Observer desktop application.

The window layout, menu wording and the debug template rendering follow the
original Borland C++ Builder program; the form definitions and string literals
were recovered from the shipped EXE.
"""

from ipaddress import IPv4Address
import math
import os
from pathlib import Path
import struct
import subprocess
import random
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from observer_data import load_debug, load_device, load_fault, load_parameters, load_scope  # noqa: E402
import fault_codes  # noqa: E402
from observer_ftp import (FaultClient, FaultError, ftp_settings, load_settings,  # noqa: E402
                          remember_ftp, save_settings)
from observer_link import (CommandTemplate, diagnose_network, discover_devices,  # noqa: E402
                           list_discovery_interfaces, parse_hex_text, read_variables,
                           send_command)
from observer_wave import (CHANNEL_COLORS, WaveChannel, WaveData, WavePlot,  # noqa: E402
                           fmt_value, wave_from_fault, wave_from_scope)
from profiles import PROFILES, device_file, profile_dir, profiles_for, side_of  # noqa: E402

# Only one UDP socket on port 8090 may exist at a time, exactly like the original.
NET = threading.Lock()

APP_NAME = "Observer"
APP_VERSION = "1.5.3"
CYCLE = 800
ASSETS = Path(__file__).resolve().parent / "assets"

# ---------------------------------------------------------------- design tokens
# One spacing scale, one radius scale, one neutral palette (Apple HIG style:
# generous whitespace, quiet borders, a single blue accent).
SPACE = 4          # 4 / 8 / 12 / 16 / 20 / 24
RADIUS_SM = 6
RADIUS_MD = 10
RADIUS_PILL = 999
INK = "#1d1d1f"
INK_SOFT = "#6e6e73"
INK_MUTED = "#86868b"
ACCENT = "#0a6cff"
ACCENT_SOFT = "#eaf2ff"
SURFACE = "#ffffff"
CANVAS = "#f5f5f7"
HAIRLINE = "#e5e5ea"

STYLES = b"""
@define-color ink #1d1d1f;
@define-color ink-soft #6e6e73;
@define-color ink-muted #86868b;
@define-color accent #0a6cff;
@define-color accent-soft #eaf2ff;
@define-color surface #ffffff;
@define-color canvas #f5f5f7;
@define-color hairline #e5e5ea;

window { background-color: @canvas; color: @ink; font-size: 13px; }
menubar { background-color: @surface; border-bottom: 1px solid @hairline; padding: 2px 8px; }
menubar > menuitem { padding: 6px 12px; border-radius: 4px; color: @ink; }
menubar > menuitem:hover { background-color: @canvas; color: @ink; }
menu { background-color: @surface; border: 1px solid @hairline; border-radius: 8px;
  padding: 5px; }
menu menuitem { padding: 6px 14px; border-radius: 4px; color: @ink; }
/* The theme greys hovered items to white; keep the label readable. */
menu menuitem:hover { background-color: @accent-soft; color: @ink; }
menu menuitem:disabled { color: @ink-muted; }
menu separator { margin: 4px 8px; }
separator { background-color: @hairline; min-height: 1px; }

treeview.view { background-color: @surface; color: @ink; }
treeview.view:hover { background-color: #f2f2f7; }
treeview.view:selected, treeview.view:selected:focus { background-color: @accent-soft; color: #0b4fb3; }
/* Table headers are a strip, not a row of buttons. */
treeview header { background-color: @surface; border: none; }
treeview header button { background-image: none; background-color: @surface;
  border: none; border-bottom: 1px solid @hairline; border-radius: 0; box-shadow: none;
  padding: 8px 10px; color: @ink-soft; font-weight: 600; font-size: 12px; }
treeview header button:hover { background-color: @canvas; }
treeview header button:active { background-color: @canvas; box-shadow: none; }

.mdi-area { background-color: #ececf0; }
.mdi-title { background-image: none; background-color: @surface;
  border: 1px solid @hairline; border-bottom: none;
  border-top-left-radius: 10px; border-top-right-radius: 10px; }
.mdi-title-active { background-image: none; background-color: @surface;
  border: 1px solid #cfd9ea; border-bottom: none;
  border-top-left-radius: 10px; border-top-right-radius: 10px; }
.mdi-body { background-color: @surface; border: 1px solid #d8d8e0;
  border-radius: 0 0 12px 12px; box-shadow: 0 2px 6px rgba(16, 24, 40, 0.10); }
.mdi-title label { color: @ink; font-weight: 600; font-size: 13px; }
/* The close glyph is an EventBox, not a GtkButton: the theme draws a rounded
   frame around buttons, and the title bar has to stay flat. A quiet square
   appears under the pointer, the way Windows' caption buttons do. */
.mdi-close { background-color: transparent; border: none; border-radius: 4px; }
.mdi-close:hover { background-color: #e6e6eb; }
.mdi-close:active { background-color: #d9d9df; }
.mdi-close label { color: @ink-soft; font-size: 13px; }
.status { background-color: @surface; border-top: 1px solid @hairline; padding: 2px 8px; }
.status label { color: @ink-soft; font-size: 12px; }

button { background-image: none; background-color: @surface; border: 1px solid @hairline;
  border-radius: 8px; padding: 6px 14px; color: @ink; }
button:hover { background-color: #f2f2f7; border-color: #d6d6dc; }
button:active, button:checked { background-color: @accent-soft; border-color: #b6d2ff; color: #0b4fb3; }
button:disabled { color: @ink-muted; background-color: #fafafa; border-color: #efeff2; }
entry { border-radius: 8px; border: 1px solid @hairline; padding: 6px 10px; background-color: @surface; }
entry:focus { border-color: #9ec3ff; box-shadow: 0 0 0 3px @accent-soft; }
combobox button { border-radius: 8px; padding: 5px 10px; }
checkbutton { padding: 2px 0; }
scrollbar slider { background-color: #d2d2d7; border-radius: 999px; min-width: 8px; min-height: 8px; }
scrollbar slider:hover { background-color: #b4b4bb; }

.card { background-color: @surface; border: 1px solid @hairline; border-radius: 12px; padding: 12px 14px; }
.card-title { color: @ink-soft; font-size: 12px; font-weight: 700; }
.card-note { color: @ink-muted; font-size: 11px; }
.toolbar { background-color: @surface; border-bottom: 1px solid @hairline; padding: 8px 12px; }
.footer { color: @ink-soft; font-size: 12px; padding: 6px 12px;
  border-top: 1px solid @hairline; background-color: @surface; }
.pill { background-color: @accent-soft; color: #0b4fb3; border-radius: 999px;
  padding: 2px 10px; font-weight: 600; font-size: 12px; }
.pill.recording { background-color: #fdecea; color: #b3261e; }
.hint { color: @ink-muted; font-size: 12px; }
.value { color: @ink; font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-weight: 600; font-size: 13px; }
.action { padding: 4px 12px; font-size: 12px; border-radius: 7px; }
.send { background-color: @accent-soft; border-color: #b6d2ff; color: #0b4fb3;
  font-weight: 600; font-size: 12px; padding: 4px 12px; border-radius: 8px; }
/* An entry and the button beside it must end up exactly the same height. */
.compact { padding-top: 0; padding-bottom: 0; }
/* The fault list is read standing up on the turbine floor: larger type. */
.fault-list { font-size: 14px; }
.linked > button { border-radius: 0; }
.linked > button:first-child { border-radius: 8px 0 0 8px; }
.linked > button:last-child { border-radius: 0 8px 8px 0; }
.section-title { color: @ink; font-size: 14px; font-weight: 700; }

/* sidebar */
.sidebar { background-color: @surface; }
treeview.sidebar.view { padding: 0 6px 0 6px; }
treeview.sidebar.view:selected { background-color: @accent-soft; color: #0b4fb3; }

.channel-list row { border-radius: 8px; padding: 2px 0; }
.channel-list row:selected { background-color: @accent-soft; }
.channel-list row:hover { background-color: #f5f5f7; }
"""


# Column layout of the original TListForm grid (ColCount = 10).
COLUMNS = ("序号", "名称", "地址", "数值", "单位", "说明", "类型", "Q位", "最小值", "最大值")
COL_WIDTHS = (48, 190, 68, 104, 44, 300, 54, 40, 84, 84)
COL_ADDRESS = 2
COL_VALUE = 3
COL_UNIT = 4
COL_HINT = 5

TYPE_LABELS = {"float": "浮点", "signed": "有符号", "unsigned": "无符号", "bit": "位"}


def fmt_number(value):
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return ""
    return "{:.10g}".format(value)


def decode_value(raw, item, family):
    """Decode one raw word the same way the original Observer does."""
    kind = item.get("type")
    qbit = int(item.get("qbit", 0) or 0)
    if kind == "float":
        if family != 32:
            return None
        value = struct.unpack("<f", struct.pack("<I", raw & 0xFFFFFFFF))[0]
        return value if math.isfinite(value) else None
    if kind == "bit":
        return 1 if 0 <= qbit < family and raw & (1 << qbit) else 0
    if kind == "signed":
        value = raw & ((1 << family) - 1)
        if value & (1 << (family - 1)):
            value -= 1 << family
        return value / float(1 << qbit) if qbit else value
    return raw / float(1 << qbit) if qbit else raw


def format_value(raw, item, family, scale=1.0, hex_mode=False):
    if raw is None:
        return ""
    if hex_mode:
        return "0x{:0{}X}".format(raw, family // 4)
    value = decode_value(raw, item, family)
    if value is None:
        return "0x{:0{}X}".format(raw, family // 4)
    if scale != 1.0:
        value *= scale
    return fmt_number(value)


def draw_text(context, text, x, y, size=11, align="left"):
    """Draw UI text through Pango so CJK glyphs fall back correctly."""
    layout = PangoCairo.create_layout(context)
    layout.set_text(text, -1)
    layout.set_font_description(Pango.FontDescription("Sans {}".format(size)))
    width, height = layout.get_pixel_size()
    if align == "right":
        x -= width
    elif align == "center":
        x -= width / 2
    context.move_to(x, y - height / 2)
    PangoCairo.show_layout(context, layout)
    return width


def fmt_display(value):
    """Seven significant digits: full precision of a 32 bit float, no noise."""
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return ""
    return "{:.7g}".format(value)


def range_text(item):
    low, high = item.get("min", ""), item.get("max", "")
    return (fmt_number(low) if isinstance(low, (int, float)) else str(low or ""),
            fmt_number(high) if isinstance(high, (int, float)) else str(high or ""))


def _sibling_description(description):
    """afe_v2.0 <-> inu_v2.0: the two sides of one physical converter."""
    description = str(description)
    if description.lower().startswith("inu_"):
        return "afe_" + description[4:]
    if description.lower().startswith("afe_"):
        return "inu_" + description[4:]
    return description


def profile_label(key):
    for profile in PROFILES:
        if profile.key == key:
            return "{}（{}）".format(profile.label, profile.release)
    return key


# ---------------------------------------------------------------- icons

def make_icon(kind, size=16):
    """Draw the tree icons (gateway / AFE / INU) at any size.

    Everything below is laid out on a 16x16 grid; a larger icon only scales
    that grid, so the shapes stay identical from the tree to the about window.
    """
    import cairo
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    context = cairo.Context(surface)
    if size != 16:
        context.scale(size / 16.0, size / 16.0)
    context.set_line_width(1)
    if kind == "gateway":
        context.set_source_rgb(0.24, 0.30, 0.38)
        context.rectangle(1.5, 3.5, 13, 9)
        context.fill()
        context.set_source_rgb(0.55, 0.75, 0.95)
        context.rectangle(2.5, 4.5, 11, 7)
        context.fill()
        context.set_source_rgb(0.24, 0.30, 0.38)
        context.rectangle(5, 13, 6, 2)
        context.fill()
        context.set_source_rgb(0.42, 0.72, 0.98)
        context.rectangle(8.5, 6, 4, 3)
        context.fill()
    else:
        color = (0.16, 0.55, 0.86) if kind == "afe" else (0.82, 0.45, 0.10)
        context.set_source_rgb(0.25, 0.27, 0.30)
        context.rectangle(1.5, 2.5, 13, 11)
        context.fill()
        context.set_source_rgb(*color)
        context.rectangle(2.5, 3.5, 11, 9)
        context.fill()
        context.set_source_rgb(1, 1, 1)
        context.rectangle(4, 5.5, 8, 1.2)
        context.rectangle(4, 8, 8, 1.2)
        context.rectangle(4, 10.5, 5, 1.2)
        context.fill()
    surface.flush()
    return Gdk.pixbuf_get_from_surface(surface, 0, 0, 16, 16)


# ---------------------------------------------------------------- MDI

class MdiChild(Gtk.Box):
    """A moveable, resizable child window of the emulated MDI desktop."""

    def __init__(self, desktop, title, width=760, height=460):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.desktop = desktop
        self.title = title
        self.device_key = None
        self.maximized = False
        self.removed = False
        self._drag = None
        self._drag_pending = None
        self._drag_timer = None
        self._resize = None
        self._edge = None
        self._edge_pending = None
        self._edge_timer = None
        self.styled_active = None
        self.min_width = 260
        self.min_height = 160
        self.set_size_request(width, height)

        self.header = Gtk.EventBox()
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        bar.set_border_width(2)
        self.caption = Gtk.Label(label=title, xalign=0)
        self.caption.set_ellipsize(Pango.EllipsizeMode.END)
        bar.pack_start(self.caption, True, True, 4)
        # An EventBox, not a GtkButton: the theme paints a rounded frame around
        # buttons, and the caption bar must show nothing but the glyph.
        close = Gtk.EventBox()
        close.get_style_context().add_class("mdi-close")
        close.set_tooltip_text("关闭")
        close.add(Gtk.Label(label="✕"))
        # An EventBox ignores CSS padding when it measures itself, so the hit
        # target has to be set here.
        close.set_size_request(34, 24)
        close.set_margin_top(2)
        close.set_margin_bottom(2)
        close.set_margin_end(4)
        close.add_events(Gdk.EventMask.BUTTON_PRESS_MASK |
                         Gdk.EventMask.ENTER_NOTIFY_MASK |
                         Gdk.EventMask.LEAVE_NOTIFY_MASK)
        close.connect("button-press-event", self._close_press)
        bar.pack_end(close, False, False, 0)
        self.header.add(bar)
        self.header.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.header.connect("button-press-event", self._press)
        self.header.connect("motion-notify-event", self._motion)
        self.header.connect("button-release-event", self._release)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.body.get_style_context().add_class("mdi-body")

        # resize grip at the bottom right corner
        self.grip = Gtk.EventBox()
        self.grip.set_size_request(14, 14)
        self.grip.connect("draw", self._draw_grip)
        self.grip.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.grip.connect("button-press-event", self._grip_press)
        self.grip.connect("motion-notify-event", self._grip_motion)
        self.grip.connect("button-release-event", self._grip_release)
        grip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        grip_row.pack_end(self.grip, False, False, 0)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        inner.pack_start(self.header, False, False, 0)
        inner.pack_start(self.body, True, True, 0)
        inner.pack_end(grip_row, False, False, 0)
        self.overlay = Gtk.Overlay()
        self.overlay.add(inner)
        self.pack_start(self.overlay, True, True, 0)
        self._build_edges()

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._focus)
        self.connect("realize", lambda _w: self._style(True))

    def _build_edges(self):
        """Thin strips on all four edges and corners: drag an edge to resize."""
        specs = (
            ("n", Gtk.Align.FILL, Gtk.Align.START, -1, 4, "n-resize"),
            ("s", Gtk.Align.FILL, Gtk.Align.END, -1, 4, "s-resize"),
            ("w", Gtk.Align.START, Gtk.Align.FILL, 4, -1, "w-resize"),
            ("e", Gtk.Align.END, Gtk.Align.FILL, 4, -1, "e-resize"),
            ("nw", Gtk.Align.START, Gtk.Align.START, 12, 12, "nw-resize"),
            ("ne", Gtk.Align.END, Gtk.Align.START, 12, 12, "ne-resize"),
            ("sw", Gtk.Align.START, Gtk.Align.END, 12, 12, "sw-resize"),
            ("se", Gtk.Align.END, Gtk.Align.END, 12, 12, "se-resize"),
        )
        for edge, halign, valign, width, height, cursor in specs:
            strip = Gtk.EventBox()
            strip.set_halign(halign)
            strip.set_valign(valign)
            strip.set_size_request(width, height)
            strip.add_events(Gdk.EventMask.BUTTON_PRESS_MASK |
                             Gdk.EventMask.BUTTON1_MOTION_MASK)
            strip.connect("realize", lambda widget, name=cursor: self._set_cursor(widget, name))
            strip.connect("button-press-event",
                          lambda widget, event, side=edge: self._edge_press(side, widget, event))
            strip.connect("motion-notify-event", self._edge_motion)
            strip.connect("button-release-event", self._edge_release)
            self.overlay.add_overlay(strip)
            strip.show()

    @staticmethod
    def _set_cursor(widget, name):
        window = widget.get_window()
        if window is None:
            return
        try:
            cursor = Gdk.Cursor.new_from_name(widget.get_display(), name)
        except (TypeError, GLib.Error):
            return
        window.set_cursor(cursor)

    def _edge_press(self, edge, _widget, event):
        if event.button != 1 or self.maximized:
            return False
        self.desktop.raise_child(self)
        left, top = self.desktop.position_of(self)
        self._edge = (edge, event.x_root, event.y_root, left, top,
                      self.get_allocated_width(), self.get_allocated_height())
        return True

    def _edge_motion(self, _widget, event):
        if self._edge is None:
            return False
        edge, x0, y0, left, top, width, height = self._edge
        dx = int(round(event.x_root - x0))
        dy = int(round(event.y_root - y0))
        x, y, new_width, new_height = left, top, width, height
        if "e" in edge:
            new_width = max(self.min_width, width + dx)
        if "w" in edge:
            new_width = max(self.min_width, width - dx)
            x = left + width - new_width
        if "s" in edge:
            new_height = max(self.min_height, height + dy)
        if "n" in edge:
            new_height = max(self.min_height, height - dy)
            y = top + height - new_height
        # A pointer moves far faster than the window tree can be laid out again.
        # Coalesce the intermediate positions into ~60 updates a second; without
        # this every motion event re-allocated the whole desktop, which is what
        # made dragging a window feel like a slideshow.
        self._edge_pending = (x, y, new_width, new_height)
        if self._edge_timer is None:
            self._edge_timer = GLib.timeout_add(16, self._apply_edge)
        return True

    def _apply_edge(self):
        self._edge_timer = None
        pending, self._edge_pending = self._edge_pending, None
        if pending is not None and not self.removed:
            self.desktop.set_child_geometry(self, *pending)
        return False

    def _edge_release(self, _widget, _event):
        if self._edge_timer is not None:
            GLib.source_remove(self._edge_timer)
            self._edge_timer = None
        self._apply_edge()
        self._edge = None
        return False

    def _close_press(self, _widget, event):
        if event.button == 1:
            self.close()
            return True
        return False

    def _style(self, active):
        context = self.header.get_style_context()
        for name in ("mdi-title", "mdi-title-active"):
            context.remove_class(name)
        context.add_class("mdi-title-active" if active else "mdi-title")

    def set_content(self, widget):
        self.body.pack_start(widget, True, True, 0)
        widget.show_all()

    def _focus(self, _widget, _event):
        self.desktop.raise_child(self)
        return False

    def _draw_grip(self, widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(0.52, 0.55, 0.60)
        for offset in (4, 8, 12):
            context.move_to(width - offset + 2, height - 2)
            context.line_to(width - 2, height - offset + 2)
        context.set_line_width(1)
        context.stroke()
        return False

    def _press(self, _widget, event):
        self.desktop.raise_child(self)
        if event.type == Gdk.EventType._2BUTTON_PRESS and event.button == 1:
            self.toggle_maximize()
            return True
        if event.button == 1 and not self.maximized:
            left, top = self.desktop.position_of(self)
            self._drag = (event.x_root, event.y_root, left, top)
            return True
        return False

    def _motion(self, _widget, event):
        if self._drag is None:
            return False
        x0, y0, left, top = self._drag
        self._drag_pending = (int(left + event.x_root - x0), int(top + event.y_root - y0))
        # Moving a window re-lays out the whole desktop; 60 updates a second is
        # smooth to the eye and leaves the main loop room to breathe.
        if self._drag_timer is None:
            self._drag_timer = GLib.timeout_add(16, self._apply_drag)
        return True

    def _apply_drag(self):
        self._drag_timer = None
        pending, self._drag_pending = self._drag_pending, None
        if pending is not None and not self.removed:
            self.desktop.move_child(self, *pending)
        return False

    def _release(self, _widget, _event):
        if self._drag_timer is not None:
            GLib.source_remove(self._drag_timer)
            self._drag_timer = None
        self._apply_drag()
        self._drag = None
        return False

    def _grip_press(self, _widget, event):
        if event.button == 1:
            width, height = self.get_size_request()
            self._resize = (event.x_root, event.y_root, width, height)
            return True
        return False

    def _grip_motion(self, _widget, event):
        if self._resize is None:
            return False
        x0, y0, width, height = self._resize
        width = max(int(width + event.x_root - x0), 260)
        height = max(int(height + event.y_root - y0), 160)
        self.desktop.resize_child(self, width, height)
        return True

    def _grip_release(self, _widget, _event):
        self._resize = None
        return False

    def toggle_maximize(self):
        self.maximized = not self.maximized
        self.desktop.maximize_child(self)
        self.caption.set_text(("[最大化] " if self.maximized else "") + self.title)

    def close(self):
        if self.removed:
            return
        self.removed = True
        self.desktop.remove_child(self)
        self.destroy()


class MdiDesktop(Gtk.EventBox):
    def __init__(self):
        Gtk.EventBox.__init__(self)
        self.get_style_context().add_class("mdi-area")
        self.fixed = Gtk.Fixed()
        self.add(self.fixed)
        self.children = []
        self.coords = {}
        self.active = None
        self.cascade = 0
        self.connect("size-allocate", self._resized)

    def _resized(self, _widget, allocation):
        for child in self.children:
            if child.maximized:
                child.set_size_request(allocation.width, allocation.height)
                self.fixed.move(child, 0, 0)
                self.coords[child] = (0, 0)

    def add_child(self, child):
        allocation = self.get_allocation()
        width, height = child.get_size_request()
        if allocation.width > 200:
            width = min(width, allocation.width - 16)
            height = min(height, allocation.height - 16)
            child.set_size_request(width, height)
        self.children.append(child)
        step = (self.cascade % 7) * 24
        self.cascade += 1
        x = min(6 + step, max(allocation.width - width - 6, 6))
        y = min(6 + step, max(allocation.height - height - 6, 6))
        self.coords[child] = (x, y)
        self.fixed.put(child, x, y)
        child.show_all()
        self.raise_child(child)
        return child

    def raise_child(self, child):
        if self.active is child and self.fixed.get_children()[-1:] == [child]:
            return
        if child in self.coords:
            x, y = self.coords[child]
            self.fixed.remove(child)
            self.fixed.put(child, x, y)
            # The subtree is already realized; re-showing all of it on every
            # click walked thousands of widgets and made the desktop stutter.
        for item in self.children:
            wanted = item is child
            if getattr(item, "styled_active", None) is not wanted:
                item.styled_active = wanted
                item._style(wanted)
        self.active = child

    def position_of(self, child):
        return self.coords.get(child, (0, 0))

    def move_child(self, child, x, y):
        allocation = self.get_allocation()
        x = max(-60, min(x, max(allocation.width - 60, 0)))
        y = max(0, min(y, max(allocation.height - 20, 0)))
        self.coords[child] = (x, y)
        self.fixed.move(child, x, y)

    def resize_child(self, child, width, height):
        child.set_size_request(width, height)

    def set_child_geometry(self, child, x, y, width, height):
        """Place and size a child at once, for edge dragging."""
        child.set_size_request(width, height)
        self.coords[child] = (x, y)
        self.fixed.move(child, x, y)

    def remove_child(self, child):
        if child in self.children:
            self.children.remove(child)
        self.coords.pop(child, None)
        if self.active is child:
            self.active = self.children[-1] if self.children else None
            if self.active is not None:
                self.active._style(True)

    def maximize_child(self, child):
        allocation = self.get_allocation()
        if child.maximized:
            child.set_size_request(allocation.width, allocation.height)
            self.coords[child] = (0, 0)
            self.fixed.move(child, 0, 0)
        else:
            child.set_size_request(760, 460)

    def cascade_windows(self):
        for index, child in enumerate(self.children):
            child.maximized = False
            child.caption.set_text(child.title)
            child.set_size_request(760, 460)
            self.coords[child] = (6 + index * 26, 6 + index * 26)
            self.fixed.move(child, 6 + index * 26, 6 + index * 26)

    def tile_windows(self, horizontal):
        count = len(self.children)
        if not count:
            return
        allocation = self.get_allocation()
        if horizontal:
            height = max(allocation.height // count, 90)
            for index, child in enumerate(self.children):
                child.maximized = False
                child.caption.set_text(child.title)
                child.set_size_request(allocation.width, height)
                self.coords[child] = (0, index * height)
                self.fixed.move(child, 0, index * height)
        else:
            width = max(allocation.width // count, 140)
            for index, child in enumerate(self.children):
                child.maximized = False
                child.caption.set_text(child.title)
                child.set_size_request(width, allocation.height)
                self.coords[child] = (index * width, 0)
                self.fixed.move(child, index * width, 0)

    def show_only(self, keep):
        for child in list(self.children):
            if child is not keep:
                child.close()


# ---------------------------------------------------------------- live link

class Session:
    """One discovered AFE/INU device together with its own .dev definition."""

    def __init__(self, root, device, profile, app):
        self.device = device
        self.gateway = device.gateway
        self.description = device.description
        self.family = device.family
        self.profile = profile
        self.side = side_of(device.description)
        self.path = device_file(root, profile, self.side)
        self.definition = load_device(self.path)
        self.values = {}
        self.error = None
        self.app = app
        self.lock = threading.Lock()
        self.providers = {}
        self.thread = None
        self.stopped = False
        self.items = self.definition.parameters + self.definition.variables
        self.by_name = {}
        for item in self.items:
            self.by_name.setdefault(item["name"], item)

    @property
    def cycle(self):
        try:
            return max(int(self.definition.metadata.get("cycle", 500)), 200)
        except (TypeError, ValueError):
            return 500

    def item_for(self, name):
        return self.by_name.get(name)

    def listen(self, key, provider, listener):
        """Register a view: provider() gives addresses, listener(payload, error) redraws."""
        with self.lock:
            self.providers[key] = (provider, listener)
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def unlisten(self, key):
        with self.lock:
            self.providers.pop(key, None)

    def _loop(self):
        while not self.stopped:
            with self.lock:
                providers = list(self.providers.values())
            addresses = set()
            for provider, _listener in providers:
                try:
                    addresses.update(provider() or ())
                except Exception:
                    pass
            payload, error = None, None
            if addresses:
                try:
                    with NET:
                        payload, _family = read_variables(self.gateway, self.description,
                                                          sorted(addresses), device=self.device)
                except (OSError, ValueError) as exc:
                    error = str(exc)
            GLib.idle_add(self._apply, payload, error, providers)
            time.sleep(max(self.cycle, 300) / 1000.0)

    def _apply(self, payload, error, providers):
        if payload:
            self.values.update(payload)
        self.error = error
        for _provider, listener in providers:
            try:
                listener(payload, error)
            except Exception:
                pass
        return False


# ---------------------------------------------------------------- dialogs

class AdapterDialog(Gtk.Dialog):
    def __init__(self, parent, current):
        Gtk.Dialog.__init__(self, title="网络适配器选择", parent=parent, modal=True)
        self.set_default_size(440, 280)
        self.add_buttons("确认（Enter）", Gtk.ResponseType.OK, "取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.options = {"auto": (None, None)}
        box = self.get_content_area()
        box.set_border_width(8)
        self.list = Gtk.ListBox()
        rows = [("auto", "自动搜索全部可广播网卡")]
        try:
            interfaces = list_discovery_interfaces()
        except OSError as exc:
            interfaces = ()
            rows.append(("error", "无法读取网卡：{}".format(exc)))
        grouped = {}
        for interface in interfaces:
            grouped.setdefault(interface.name, []).append(interface)
        for name in sorted(grouped):
            entries = grouped[name]
            if len(entries) == 1:
                item = entries[0]
                key = "ip:{}:{}".format(name, item.address)
                self.options[key] = (name, str(item.address))
                rows.append((key, "{}  ·  {}".format(name, item.address)))
            else:
                rows.append(("nic:" + name, "{}  ·  全部 {} 个 IPv4 地址".format(name, len(entries))))
                for item in entries:
                    key = "ip:{}:{}".format(name, item.address)
                    self.options[key] = (name, str(item.address))
                    rows.append((key, "      {}".format(item.address)))
        selected = "auto"
        for key, value in self.options.items():
            if value == current:
                selected = key
        for key, text in rows:
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label=text, xalign=0)
            label.set_margin_start(8)
            label.set_margin_top(5)
            label.set_margin_bottom(5)
            row.add(label)
            row.key = key
            self.list.add(row)
            if key == selected:
                self.list.select_row(row)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.list)
        box.pack_start(scroller, True, True, 0)
        self.show_all()

    def choice(self):
        row = self.list.get_selected_row()
        if row is None:
            return (None, None)
        return self.options.get(row.key, (None, None))


def firewall_note():
    """A hint when a local firewall is likely to drop the UDP discovery replies."""
    for command, name in ((["firewall-cmd", "--state"], "firewalld"),
                          (["ufw", "status"], "ufw")):
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=2)
        except (OSError, subprocess.SubprocessError):
            continue
        text = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
        if name == "firewalld" and text == "running":
            return ("本机 firewalld 正在运行。若诊断只发送、收不到回包，可临时执行 "
                    "sudo firewall-cmd --add-port=8090/udp 后重试。")
        if name == "ufw" and "Status: active" in text:
            return ("本机 ufw 正在运行。若诊断只发送、收不到回包，可临时执行 "
                    "sudo ufw allow 8090/udp 后重试。")
    return ""


class DiagnoseDialog(Gtk.Dialog):
    """Send discovery probes and show every answer, for on-site troubleshooting."""

    def __init__(self, parent, app):
        Gtk.Dialog.__init__(self, title="网络诊断", parent=parent, modal=True)
        self.app = app
        self.devices = ()
        self.working = False
        self.set_default_size(780, 600)
        self.add_button("关闭（Close）", Gtk.ResponseType.CLOSE)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(Gtk.Label(label="网关地址", xalign=0), False, False, 0)
        self.target = Gtk.Entry()
        self.target.set_placeholder_text("可留空；已知时填入，例如 10.1.51.154")
        self.target.set_width_chars(22)
        self.target.connect("activate", lambda *_: self.start())
        top.pack_start(self.target, False, False, 0)
        self.start_button = Gtk.Button(label="开始诊断")
        self.start_button.connect("clicked", lambda *_: self.start())
        top.pack_start(self.start_button, False, False, 0)
        self.add_button_widget = Gtk.Button(label="添加为设备")
        self.add_button_widget.set_sensitive(False)
        self.add_button_widget.connect("clicked", lambda *_: self.add_devices())
        top.pack_start(self.add_button_widget, False, False, 0)
        copy = Gtk.Button(label="复制报告")
        copy.connect("clicked", lambda *_: self.copy_report())
        top.pack_start(copy, False, False, 0)
        box.pack_start(top, False, False, 0)

        hint = Gtk.Label(label="广播搜索没有结果时，填入网关地址可以直接单播探测："
                               "诊断会列出每个发往地址与收到的每个报文。", xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(hint, False, False, 0)

        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.view)
        box.pack_start(scroller, True, True, 0)

        note = firewall_note()
        if note:
            label = Gtk.Label(label=note, xalign=0)
            label.set_line_wrap(True)
            label.get_style_context().add_class("hint")
            box.pack_start(label, False, False, 0)
        self.show_all()

    def start(self):
        if self.working:
            return
        self.working = True
        self.start_button.set_sensitive(False)
        self.add_button_widget.set_sensitive(False)
        target = self.target.get_text().strip()
        self.set_text("正在发送搜索请求…\n")

        def work():
            try:
                with NET:
                    lines, devices = diagnose_network(target or None, timeout=2.5)
            except Exception as error:  # the report should never take the window down
                lines, devices = ["诊断失败：{}".format(error)], ()
            GLib.idle_add(self.finish, lines, devices)

        threading.Thread(target=work, daemon=True).start()

    def finish(self, lines, devices):
        self.working = False
        self.start_button.set_sensitive(True)
        self.devices = tuple(devices)
        self.add_button_widget.set_sensitive(bool(devices))
        self.set_text("\n".join(lines) + "\n")
        if devices:
            self.append("\n找到 {} 个设备，可以点“添加为设备”加入左侧设备树。\n".format(len(devices)))
        GLib.idle_add(self._scroll_end)
        return False

    def _scroll_end(self):
        buffer = self.view.get_buffer()
        self.view.scroll_to_iter(buffer.get_end_iter(), 0.0, False, 0, 0)
        return False

    def set_text(self, text):
        self.view.get_buffer().set_text(text)

    def append(self, text):
        buffer = self.view.get_buffer()
        buffer.insert(buffer.get_end_iter(), text)

    def add_devices(self):
        if not self.devices:
            return
        self.app.add_manual_devices(self.devices)
        self.add_button_widget.set_sensitive(False)
        self.append("已添加到设备树。\n")

    def copy_report(self):
        buffer = self.view.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        clipboard.store()


def info_rows(title, rows):
    """A card of label/value rows, the same shape everywhere in the program."""
    box = card(title)
    grid = Gtk.Grid(column_spacing=12, row_spacing=9)
    grid.set_hexpand(True)
    for index, (key, value) in enumerate(rows):
        label = Gtk.Label(label=key, xalign=0)
        label.get_style_context().add_class("hint")
        label.set_size_request(76, -1)
        text = Gtk.Label(label=value, xalign=0)
        text.set_selectable(True)
        text.set_line_wrap(True)
        text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        text.set_max_width_chars(30)
        grid.attach(label, 0, index, 1, 1)
        grid.attach(text, 1, index, 1, 1)
    box.pack_start(grid, False, False, 0)
    return box


class AboutDialog(Gtk.Dialog):
    """About window, rebuilt in the program's own visual language."""

    def __init__(self, parent, version):
        Gtk.Dialog.__init__(self, title="关于", parent=parent, modal=True)
        self.set_resizable(False)
        self.add_button("关闭（Enter）", Gtk.ResponseType.CLOSE)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.set_border_width(24)
        self.get_content_area().pack_start(body, True, True, 0)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        head.pack_start(Gtk.Image.new_from_pixbuf(make_icon("gateway", 52)), False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        name = Gtk.Label(xalign=0)
        name.set_markup("<span size='x-large' weight='bold'>{}</span>".format(APP_NAME))
        titles.pack_start(name, False, False, 0)
        note = Gtk.Label(label="龙源变频器调试程序 · 银河麒麟原生版", xalign=0)
        note.get_style_context().add_class("hint")
        titles.pack_start(note, False, False, 0)
        head.pack_start(titles, True, True, 0)
        pill = Gtk.Label(label=version)
        pill.get_style_context().add_class("pill")
        pill.set_valign(Gtk.Align.START)
        head.pack_end(pill, False, False, 0)
        body.pack_start(head, False, False, 0)

        body.pack_start(info_rows("发布信息", (
            ("授 权", "国电龙源电气有限公司"),
            ("作 者", "苏哲侃"),
            ("版 权", "国电龙源电气有限公司"),
            ("运行平台", "银河麒麟 V10 桌面（x86_64）"),
        )), False, False, 0)

        footer = Gtk.Label(xalign=0)
        footer.set_markup("按原版 Observer 的报文格式与界面布局重写；参数与变量只读，"
                          "写入、校时和网关复位仍由原版程序完成。")
        footer.get_style_context().add_class("card-note")
        footer.set_line_wrap(True)
        body.pack_start(footer, False, False, 0)
        self.show_all()


class InfoDialog(Gtk.Dialog):
    """Device information: what the gateway announced, and what file backs it."""

    def __init__(self, parent, session, device):
        Gtk.Dialog.__init__(self, title="详细信息", parent=parent, modal=True)
        self.set_default_size(660, 330)
        self.add_button("关闭", Gtk.ResponseType.CLOSE)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.set_border_width(20)
        self.get_content_area().pack_start(body, True, True, 0)

        side = "AFE 网侧" if session.side == "afe" else "INU 机侧"
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        head.pack_start(Gtk.Image.new_from_pixbuf(make_icon(session.side, 44)), False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        name = Gtk.Label(xalign=0)
        name.set_markup("<span size='large' weight='bold'>{}</span>".format(session.description))
        titles.pack_start(name, False, False, 0)
        subtitle = Gtk.Label(label="{} · 网关 {} · 序列号 {}".format(
            side, session.gateway, device.serial or "—"), xalign=0)
        subtitle.get_style_context().add_class("hint")
        titles.pack_start(subtitle, False, False, 0)
        head.pack_start(titles, True, True, 0)
        pill = Gtk.Label(label=session.profile.label)
        pill.get_style_context().add_class("pill")
        pill.set_valign(Gtk.Align.START)
        head.pack_end(pill, False, False, 0)
        body.pack_start(head, False, False, 0)

        columns = Gtk.Grid(column_spacing=14, row_spacing=14)
        columns.set_column_homogeneous(True)
        columns.set_valign(Gtk.Align.START)
        columns.attach(info_rows("设备", (
            ("设备名称", session.description),
            ("设备说明", session.description),
            ("网关地址", session.gateway),
            ("网关版本", device.firmware or "—"),
            ("序列号", device.serial or "—"),
            ("数据宽度", "{} 位".format(session.family)),
        )), 0, 0, 1, 1)
        columns.attach(info_rows("设备定义", (
            ("机 型", session.profile.label),
            ("版本", session.profile.release),
            ("定义文件", session.path.name),
            ("参数个数", str(len(session.definition.parameters))),
            ("变量个数", str(len(session.definition.variables))),
            ("所在目录", "{}/devices".format(session.path.parent.parent.name)),
        )), 1, 0, 1, 1)
        body.pack_start(columns, False, False, 0)

        footer = Gtk.Label(label="机型由「其它 → 2 MW 机型对应…」切换，切换后本页与故障手册同步更新。",
                           xalign=0)
        footer.get_style_context().add_class("card-note")
        footer.set_line_wrap(True)
        body.pack_start(footer, False, False, 0)
        self.show_all()


class TextDialog(Gtk.Dialog):
    def __init__(self, parent, title, text, width=640, height=380):
        Gtk.Dialog.__init__(self, title=title, parent=parent, modal=True)
        self.set_default_size(width, height)
        self.add_buttons("关闭", Gtk.ResponseType.CLOSE)
        view = Gtk.TextView(editable=False, cursor_visible=False)
        view.get_buffer().set_text(text)
        scroller = Gtk.ScrolledWindow()
        scroller.add(view)
        self.get_content_area().pack_start(scroller, True, True, 0)
        self.show_all()


class ModelDialog(Gtk.Dialog):
    """Pick the 二期/三期 2 MW definition when both share the same version."""

    def __init__(self, parent, description, choices, current):
        Gtk.Dialog.__init__(self, title="机型对应", parent=parent, modal=True)
        self.add_buttons("确定", Gtk.ResponseType.OK, "取消", Gtk.ResponseType.CANCEL)
        box = self.get_content_area()
        box.set_border_width(12)
        box.add(Gtk.Label(label="{} 同时存在于以下机型，请选择现场对应的设备定义：".format(description), xalign=0))
        self.combo = Gtk.ComboBoxText()
        for profile in choices:
            self.combo.append(profile.key, "{}（{}）".format(profile.label, profile.release))
        self.combo.set_active_id(current.key if current else choices[0].key)
        box.pack_start(self.combo, False, False, 6)
        self.show_all()

    def key(self):
        return self.combo.get_active_id()


# ---------------------------------------------------------------- grids

class ItemGrid(Gtk.Box):
    """Grid shared by the variable, parameter, all and custom list windows."""

    def __init__(self):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.store = Gtk.ListStore(int, str, str, str, str, str, str, str, str, str, int)
        self.view = Gtk.TreeView(model=self.store)
        self.view.set_enable_search(False)
        self.view.get_selection().set_mode(Gtk.SelectionMode.BROWSE)
        for index, title in enumerate(COLUMNS):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            column.set_min_width(36)
            column.set_fixed_width(COL_WIDTHS[index])
            self.view.append_column(column)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.view)
        self.pack_start(scroller, True, True, 0)
        self.view.connect("button-press-event", self._menu)
        self.menu = Gtk.Menu()
        normal = Gtk.MenuItem(label="标准显示（Normal）")
        normal.connect("activate", lambda _i: self.set_hex(False))
        hexa = Gtk.MenuItem(label="16进制显示（Hex）")
        hexa.connect("activate", lambda _i: self.set_hex(True))
        self.menu.append(normal)
        self.menu.append(hexa)
        self.menu.show_all()
        self.items = []
        self.hex_mode = False
        self.family = 32
        self.hex_handler = None

    def set_hex(self, enabled):
        self.hex_mode = enabled
        if self.hex_handler:
            self.hex_handler()

    def _menu(self, view, event):
        if event.button != 3:
            return False
        path = view.get_path_at_pos(int(event.x), int(event.y))
        if path:
            view.get_selection().select_path(path[0])
        self.menu.popup_at_pointer(event)
        return True

    def fill(self, items):
        self.items = list(items)
        self.store.clear()
        for index, item in enumerate(self.items):
            low, high = range_text(item)
            address = item["address"]
            self.store.append((index + 1, item.get("name", ""), "0x{:04X}".format(address), "",
                               item.get("unit", ""), item.get("hint", ""),
                               TYPE_LABELS.get(item.get("type", ""), item.get("type", "")),
                               str(item.get("qbit", "")), low, high, address))

    def address_at(self, path):
        try:
            return self.store[path][10]
        except (ValueError, TypeError):
            return None

    def selected_item(self):
        model, row = self.view.get_selection().get_selected()
        if row is None:
            return None
        index = self.store[row][0] - 1
        return self.items[index] if 0 <= index < len(self.items) else None


# ---------------------------------------------------------------- list window

class ListWindow(MdiChild):
    def __init__(self, app, session, kind, items=None):
        titles = {"var": "变量列表", "par": "参数列表", "all": "所有列表", "custom": "自定义列表"}
        self.app = app
        self.session = session
        self.kind = kind
        self.values = {}
        self.timer = None
        self.all_items = list(items) if items is not None else (
            session.definition.parameters if kind == "par"
            else session.definition.variables if kind == "var"
            else session.definition.parameters + session.definition.variables)
        title = "{} : {}/{}".format(titles.get(kind, "列表"), session.gateway, session.description)
        MdiChild.__init__(self, app.desktop, title, 980, 520)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("搜索:")
        self.search.set_margin_top(2)
        self.search.set_margin_bottom(2)
        self.search.set_margin_start(4)
        self.search.set_margin_end(4)
        self.search.connect("search-changed", lambda _e: self.apply_filter())
        content.pack_start(self.search, False, False, 0)
        self.grid = ItemGrid()
        self.grid.family = session.family
        self.grid.hex_handler = self.apply_values
        content.pack_start(self.grid, True, True, 0)
        self.set_content(content)

        self.apply_filter()
        self.grid.view.connect("row-activated", self._activated)
        self.key = "list-{}".format(id(self))
        self.finished_once = False
        session.listen(self.key, self.addresses, self._values)

    def apply_filter(self):
        text = self.search.get_text().strip().casefold()
        visible = []
        for item in self.all_items:
            haystack = " ".join(str(item.get(key, "")) for key in ("name", "hint", "unit")).casefold()
            if text and text not in haystack and text not in "0x{:04x}".format(item["address"]):
                continue
            visible.append(item)
        self.grid.fill(visible)
        self.apply_values()

    def apply_values(self):
        for row in self.grid.store:
            item = self.grid.items[row[0] - 1]
            row[COL_VALUE] = format_value(self.values.get(item["address"]), item,
                                          self.session.family, hex_mode=self.grid.hex_mode)

    def addresses(self):
        if self.kind == "par" and self.finished_once:
            return ()
        return [item["address"] for item in self.grid.items]

    def _values(self, payload, error):
        if self.removed:
            return
        if payload:
            self.values.update(payload)
            self.apply_values()
            self.finished_once = True
        if error:
            self.app.show_message(error)

    def _activated(self, _view, path, _column):
        item = self.grid.selected_item() or self.grid.items[int(path.to_string())]
        session = self.session
        if self.kind in ("var", "all", "custom") and item in session.definition.variables:
            scope = self.app.open_scope(session.gateway, session.description)
            if scope is not None:
                scope.add_channel(session, item)

    def close(self):
        self.session.unlisten(self.key)
        MdiChild.close(self)

    def export_par(self, path):
        lines = ["[device]", "name=" + self.session.description]
        for item in self.all_items:
            raw = self.values.get(item["address"])
            if raw is None:
                continue
            lines.extend(["[par]", "name=" + item.get("name", ""),
                          "value=" + format_value(raw, item, self.session.family)])
            if item.get("unit"):
                lines.append("unit=" + item["unit"])
            if item.get("hint"):
                lines.append("hint=" + item["hint"])
        Path(path).write_text("\r\n".join(lines) + "\r\n", encoding="gb18030")


# ---------------------------------------------------------------- file windows

class ParFileWindow(MdiChild):
    def __init__(self, app, path):
        snapshot = load_parameters(path)
        store = Gtk.ListStore(str, str, str, str)
        for item in snapshot.parameters:
            store.append((item.get("name", ""), item.get("value", ""),
                          item.get("unit", ""), item.get("hint", "")))
        view = Gtk.TreeView(model=store)
        for index, title in enumerate(("参数名称", "值", "单位", "说明")):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            column.set_fixed_width((200, 190, 60, 360)[index])
            view.append_column(column)
        scroller = Gtk.ScrolledWindow()
        scroller.add(view)
        MdiChild.__init__(self, app.desktop, "保存的参数列表 : " + path.name, 760, 470)
        self.set_content(scroller)


# ---------------------------------------------------------------- debug window

# ---------------------------------------------------------------- modern views
#
# The three windows below replace the first port's plain drawings:
#
#   DebugWindow       native panel drawn from the DEV definitions (default) or
#                     the original bitmap template, selectable per window;
#   WaveViewer        the recorder layout of the original scope window, shared
#                     by live capture, SCP files and FLT fault records;
#   FaultBrowser      the card's afe/fault and inu/fault folders over FTP with
#                     the fault names and remedies from the site manuals.

def make_swatch(color, size=12):
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    area.set_valign(Gtk.Align.CENTER)

    def draw(widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(*color)
        context.arc(width / 2.0, height / 2.0, min(width, height) / 2.0 - 1, 0, 2 * math.pi)
        context.fill()
        return False

    area.connect("draw", draw)
    return area


class Led(Gtk.DrawingArea):
    """A small status lamp, drawn instead of using an image."""

    def __init__(self, size=12):
        Gtk.DrawingArea.__init__(self)
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.active = False
        self.connect("draw", self._draw)

    def set_active(self, active):
        active = bool(active)
        if active != self.active:
            self.active = active
            self.queue_draw()

    def _draw(self, widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        radius = min(width, height) / 2.0 - 1.5
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        if self.active:
            context.set_source_rgba(0.15, 0.75, 0.35, 0.25)
            context.arc(width / 2.0, height / 2.0, radius + 2.5, 0, 2 * math.pi)
            context.fill()
            context.set_source_rgb(0.16, 0.76, 0.36)
        else:
            context.set_source_rgb(0.80, 0.83, 0.87)
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        context.fill()
        context.set_line_width(1)
        context.set_source_rgba(0.0, 0.0, 0.0, 0.18)
        context.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        context.stroke()
        return False


def card(title, subtitle=""):
    """A white rounded card with a small heading; padding comes from the CSS."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.get_style_context().add_class("card")
    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    label = Gtk.Label(label=title, xalign=0)
    label.get_style_context().add_class("card-title")
    head.pack_start(label, False, False, 0)
    if subtitle:
        note = Gtk.Label(label=subtitle, xalign=0)
        note.get_style_context().add_class("hint")
        head.pack_start(note, False, False, 0)
    box.pack_start(head, False, False, 0)
    return box


def field_row(label, value, width=150):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    name = Gtk.Label(label=label, xalign=0)
    name.set_size_request(width, -1)
    name.get_style_context().add_class("hint")
    text = Gtk.Label(label=value, xalign=0)
    text.set_selectable(True)
    text.set_line_wrap(True)
    text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    # Wrap inside the fixed side column instead of widening it.
    text.set_max_width_chars(18)
    row.pack_start(name, False, False, 0)
    row.pack_start(text, True, True, 0)
    return row, text


# ---------------------------------------------------------------- debug window

def hex_bytes(data):
    return " ".join("{:02X}".format(byte) for byte in data)


def load_command_frames():
    """Command frame layouts learned from captured original command frames."""
    frames = load_settings().get("command_frames", {})
    result = {}
    if not isinstance(frames, dict):
        return result
    for key, value in frames.items():
        try:
            result[str(key)] = CommandTemplate.from_setting(value)
        except ValueError:
            continue
    return result


def save_command_frame(device, template):
    data = load_settings()
    frames = data.get("command_frames")
    if not isinstance(frames, dict):
        frames = {}
    frames[str(device)] = template.as_setting()
    data["command_frames"] = frames
    save_settings(data)


class CommandFrameDialog(Gtk.Dialog):
    """Learn the command frame layout from one captured original frame."""

    def __init__(self, parent, device, address):
        Gtk.Dialog.__init__(self, title="命令帧校准 : {}".format(device),
                            parent=parent, modal=True)
        self.device = device
        self.template = None
        self.set_default_size(760, 560)
        self.add_button("关闭（Close）", Gtk.ResponseType.CLOSE)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        intro = Gtk.Label(xalign=0)
        intro.set_line_wrap(True)
        intro.set_text(
            "读数据用的协议已经按现场抓包逐字节核对过；原版程序按下操作按钮时发出的写命令帧，"
            "目前还没有抓包依据。猜测的格式可能被设备当成别的命令执行，所以这里不猜。\n\n"
            "做法：在运行原版程序的电脑上执行 capture\\Capture-Observer.cmd 抓包，"
            "在机组允许调试的状态下点一次与下面地址对应的按钮，然后在 Wireshark 里选中那一帧，"
            "右键 Copy → as Hex Dump，粘贴到下面。程序只学习帧的结构，之后每个按钮只替换"
            "序号、命令地址和数值。每个机型（网侧、机侧）各校准一次即可。")
        box.pack_start(intro, False, False, 0)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(Gtk.Label(label="命令地址", xalign=0), False, False, 0)
        self.address_entry = Gtk.Entry()
        self.address_entry.set_width_chars(10)
        self.address_entry.set_text("0x{:04X}".format(address))
        top.pack_start(self.address_entry, False, False, 0)
        top.pack_start(Gtk.Label(label="数值宽度", xalign=0), False, False, 0)
        self.size_combo = Gtk.ComboBoxText()
        self.size_combo.append("2", "2 字节")
        self.size_combo.append("4", "4 字节")
        self.size_combo.set_active_id("2")
        top.pack_start(self.size_combo, False, False, 0)
        learn = Gtk.Button(label="学习并保存")
        learn.connect("clicked", lambda _b: self.learn())
        top.pack_start(learn, False, False, 0)
        box.pack_start(top, False, False, 0)

        caption = Gtk.Label(label="命令报文（十六进制，可直接粘贴 Wireshark 的 Hex Dump）", xalign=0)
        caption.get_style_context().add_class("hint")
        box.pack_start(caption, False, False, 0)
        self.view = Gtk.TextView()
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.view)
        box.pack_start(scroller, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        self.saved = load_command_frames().get(device)
        if self.saved is not None:
            self.status.set_text("已保存的布局：帧长 {} 字节，命令地址在第 {} 字节，数值 {} 字节。"
                                 .format(self.saved.length, self.saved.address_offset + 1,
                                         self.saved.value_size))
        self.show_all()

    def text(self):
        buffer = self.view.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def learn(self):
        try:
            data = parse_hex_text(self.text())
            address = int(self.address_entry.get_text().strip(), 16)
            size = int(self.size_combo.get_active_id() or 2)
            template = CommandTemplate.learn(data, address, size)
        except (TypeError, ValueError) as error:
            self.status.set_text("无法学习：{}".format(error))
            return
        try:
            save_command_frame(self.device, template)
        except OSError as error:
            self.status.set_text("无法保存设置：{}".format(error))
            return
        self.template = template
        self.status.set_text(
            "已保存：帧长 {} 字节，命令地址在第 {} 字节，数值 {} 字节。\n"
            "现在可以回到调试界面按下命令按钮，程序只替换序号、地址和数值。"
            .format(template.length, template.address_offset + 1, template.value_size))


class CommandConfirmDialog(Gtk.Dialog):
    """Show the exact frame that will be sent to a running converter."""

    def __init__(self, parent, label, device, address, value, template):
        Gtk.Dialog.__init__(self, title="下发命令 : {}".format(label), parent=parent, modal=True)
        self.set_default_size(620, 300)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("发送（Send）", Gtk.ResponseType.OK)
        self.packet = template.build(0, address, value)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        rows = (("命令", label), ("目标设备", device), ("命令地址", "0x{:04X}".format(address)),
                ("下发数值", str(value)), ("帧长度", "{} 字节".format(template.length)))
        for row, (name, text) in enumerate(rows):
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            value_label = Gtk.Label(label=text, xalign=0)
            value_label.get_style_context().add_class("value")
            grid.attach(value_label, 1, row, 1, 1)
        box.pack_start(grid, False, False, 0)

        frame = Gtk.Label(label=hex_bytes(self.packet), xalign=0)
        frame.set_line_wrap(True)
        frame.set_selectable(True)
        frame.get_style_context().add_class("value")
        box.pack_start(frame, False, False, 0)

        warning = Gtk.Label(xalign=0)
        warning.set_line_wrap(True)
        warning.set_text("这是对变频器实际下发的命令帧，请确认机组处于允许调试的状态。"
                         "序号在发送时随机生成，其余字节与校准学到的布局一致。")
        warning.get_style_context().add_class("hint")
        box.pack_start(warning, False, False, 0)
        self.show_all()


class DebugWindow(MdiChild):
    """Live debug screen: a drawn panel plus the original bitmap layout."""

    def __init__(self, app, gateway, description, layout_path):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.layout_path = Path(layout_path)
        self.layout = load_debug(self.layout_path)
        self.image = None
        self.refresh_timer = None
        self.registrations = {}
        self.rows = []
        self.leds = []
        self.hints = {}
        self.device_titles = {}
        if self.layout.image and self.layout.image.is_file():
            try:
                self.image = GdkPixbuf.Pixbuf.new_from_file(str(self.layout.image))
            except GLib.Error:
                self.image = None
        self.diagram = DiagramView(self)
        self.schematic = SchematicView(self)
        self.panel = self.build_panel()
        self.diagram_page = SplitColumns(328)
        self.diagram_page.pack_start(self.diagram, True, True, 0)
        self.diagram_page.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL),
                                     False, False, 0)
        self.diagram_page.pack_start(self.build_side_panel(), False, False, 0)
        stack = Gtk.Stack()
        stack.add_named(self.diagram_page, "diagram")
        stack.add_named(self.schematic, "schematic")
        stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack = stack

        title = "调试界面 : {}/{}".format(gateway, description)
        MdiChild.__init__(self, app.desktop, title, 978, 690)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.get_style_context().add_class("toolbar")
        self.view_buttons = []
        for label, name in (("电路图", "diagram"), ("原版图片", "schematic")):
            button = Gtk.ToggleButton(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.connect("toggled", self._switch_view, name)
            header.pack_start(button, False, False, 0)
            self.view_buttons.append((name, button))
        badge = Gtk.Label(label="参数只读")
        badge.get_style_context().add_class("pill")
        header.pack_end(badge, False, False, 6)
        self.clock = Gtk.Label(label="")
        self.clock.get_style_context().add_class("hint")
        header.pack_end(self.clock, False, False, 8)
        self.view_buttons[0][1].set_active(True)
        self.set_content(wrap_window(header, stack))

        self.refresh_timer = GLib.timeout_add(700, self.refresh)
        self.sync_sessions()

    # -- views -----------------------------------------------------------
    def _switch_view(self, button, name):
        if not button.get_active():
            return
        for other, widget in self.view_buttons:
            if other != name and widget.get_active():
                widget.set_active(False)
        self.stack.set_visible_child_name(name)
        if name == "schematic":
            self.schematic.queue_draw()
        elif name == "diagram":
            self.diagram.area.queue_draw()

    def build_panel(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        outer.set_border_width(12)
        columns = {}
        order = []
        for item in self.layout.items:
            device = item["device"].lower()
            if device not in columns:
                columns[device] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
                outer.pack_start(columns[device], True, True, 0)
                order.append(device)
        if len(order) == 1:
            outer.pack_start(Gtk.Box(), True, False, 0)
        for device in order:
            source = self.session_for(device)
            hint = self.description_for(device)
            box = card(hint, device)
            grid = Gtk.Grid(column_spacing=10, row_spacing=6)
            grid.set_hexpand(True)
            row = 0
            for item in self.layout.items:
                if item["device"].lower() != device:
                    continue
                kind = item["class"]
                if kind == "edit":
                    name, unit = self.label_for(device, item)
                    label = Gtk.Label(label=name, xalign=0)
                    label.set_ellipsize(Pango.EllipsizeMode.END)
                    label.set_tooltip_text(name)
                    value = Gtk.Label(label="—", xalign=1)
                    value.get_style_context().add_class("value")
                    value.set_size_request(96, -1)
                    suffix = Gtk.Label(label=unit, xalign=0)
                    suffix.get_style_context().add_class("hint")
                    grid.attach(label, 0, row, 1, 1)
                    grid.attach(value, 1, row, 1, 1)
                    grid.attach(suffix, 2, row, 1, 1)
                    self.rows.append((device, item, value))
                    row += 1
                elif kind == "lamp":
                    name, _unit = self.label_for(device, item)
                    led = Led()
                    label = Gtk.Label(label=name, xalign=0)
                    label.set_ellipsize(Pango.EllipsizeMode.END)
                    label.set_tooltip_text(name)
                    line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    line.pack_start(led, False, False, 0)
                    line.pack_start(label, True, True, 0)
                    grid.attach(line, 0, row, 3, 1)
                    self.leds.append((device, item, led))
                    row += 1
            box.pack_start(grid, False, False, 0)
            columns[device].pack_start(box, False, False, 0)
            actions = [item for item in self.layout.items
                       if item["device"].lower() == device and item["class"] in ("button", "inputbutton")]
            if actions:
                buttons = card("手动操作", "首次使用先校准命令帧")
                flow = Gtk.FlowBox()
                flow.set_selection_mode(Gtk.SelectionMode.NONE)
                flow.set_max_children_per_line(3)
                flow.set_column_spacing(6)
                flow.set_row_spacing(6)
                for item in actions:
                    text = item.get("text") or item.get("name", "")
                    button = Gtk.Button(label=text)
                    button.set_tooltip_text("下发“{}”；首次使用需要先校准命令帧".format(text))
                    button.connect("clicked", lambda _b, it=item: self.run_command(it))
                    flow.add(button)
                buttons.pack_start(flow, False, False, 0)
                columns[device].pack_start(buttons, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(outer)
        return scroller

    # -- side panel -------------------------------------------------------
    def build_side_panel(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.set_border_width(12)
        panel.pack_start(self.build_actions_card(), False, False, 0)
        panel.pack_start(self.build_power_card(), False, False, 0)
        panel.pack_start(self.build_mode_card(), False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(panel)
        scroller.set_size_request(328, -1)
        # Keep the operation column at 328 px however wide the window gets: the
        # extra width belongs to the diagram.
        try:
            scroller.set_propagate_natural_width(False)
            scroller.set_propagate_natural_height(True)
        except AttributeError:
            pass
        # A floating scrollbar would sit on top of the cards' right gutter and
        # make the column look flush with the window edge.
        try:
            scroller.set_overlay_scrolling(False)
        except AttributeError:
            pass
        return scroller

    def side_row(self, box, label):
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name = Gtk.Label(label=label, xalign=0)
        name.get_style_context().add_class("hint")
        value = Gtk.Label(label="—", xalign=1)
        value.get_style_context().add_class("value")
        line.pack_start(name, False, False, 0)
        line.pack_end(value, True, True, 0)
        box.pack_start(line, False, False, 0)
        return value

    @staticmethod
    def button_text(item):
        text = item.get("text") or item.get("name", "")
        # the V15 layout ships the caption with a typo: 机侧合框段
        return "机侧合框断" if text == "机侧合框段" else text

    def command_item(self, text):
        """The layout item behind one caption, if this model has it."""
        for item in self.layout.items:
            if item["class"] not in ("button", "inputbutton"):
                continue
            if self.button_text(item) == text:
                return item
        return None

    def command_button(self, item):
        text = self.button_text(item)
        button = Gtk.Button(label=text)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.get_style_context().add_class("action")
        button.set_tooltip_text("下发“{}”；首次使用需要先校准命令帧".format(text))
        button.connect("clicked", lambda _b, it=item: self.run_command(it))
        return button

    def build_actions_card(self):
        """The original 手动操作 buttons: one column per side, the rotor pair below."""
        box = card("手动操作")
        groups, order, tail = {}, [], []
        for item in self.layout.items:
            kind = item["class"]
            if kind not in ("button", "inputbutton"):
                continue
            if kind == "inputbutton":
                continue                      # 功率控制 owns the given values
            if str(item.get("name", "")) == "ParTQControlMode":
                continue                      # 控制方式 owns the mode buttons
            text = self.button_text(item)
            if text.startswith("机侧合框") or text.startswith("机侧循环"):
                tail.append(item)
                continue
            device = item["device"].lower()
            if device not in groups:
                groups[device] = []
                order.append(device)
            groups[device].append(item)
        # One grid with two equal columns, so the rotor pair at the bottom is
        # exactly as wide as the buttons above it.
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        rows = max((len(groups[device]) for device in order), default=0)
        for column, device in enumerate(order):
            for row, item in enumerate(groups[device]):
                button = self.command_button(item)
                button.set_hexpand(True)
                grid.attach(button, column, row, 1, 1)
        for column, item in enumerate(tail[:2]):
            button = self.command_button(item)
            button.set_hexpand(True)
            grid.attach(button, column, rows, 1, 1)
        box.pack_start(grid, False, False, 0)
        return box

    def build_power_card(self):
        """转矩给定 / 无功给定 with the value typed next to the button, as in 1.5."""
        box = card("功率控制")
        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.side_entries = {}
        row = 0
        for label, unit in (("转矩给定", "N·m"), ("无功给定", "kVar")):
            item = self.command_item(label)
            name = Gtk.Label(label=label, xalign=0)
            name.get_style_context().add_class("hint")
            name.set_size_request(56, -1)
            entry = Gtk.Entry()
            entry.set_alignment(1.0)
            entry.set_width_chars(5)
            entry.set_max_width_chars(8)
            entry.set_hexpand(True)
            entry.set_size_request(-1, 30)
            entry.get_style_context().add_class("value")
            entry.get_style_context().add_class("compact")
            entry.set_tooltip_text("输入{}后点“下发”".format(label))
            suffix = Gtk.Label(label=unit, xalign=0)
            suffix.get_style_context().add_class("hint")
            suffix.set_size_request(30, -1)
            send = Gtk.Button(label="下发")
            send.get_style_context().add_class("send")
            send.get_style_context().add_class("compact")
            send.set_relief(Gtk.ReliefStyle.NONE)
            send.set_size_request(-1, 30)
            send.set_valign(Gtk.Align.CENTER)
            send.connect("clicked", lambda _b, it=item, e=entry: self.send_entry(it, e))
            entry.connect("activate", lambda _e, it=item, en=entry: self.send_entry(it, en))
            entry.connect("insert-text", lambda widget, *_: setattr(widget, "typed", True))
            entry.connect("focus-out-event",
                          lambda widget, _e: (setattr(widget, "typed", False), self.update_side_values(), False)[-1])
            grid.attach(name, 0, row, 1, 1)
            grid.attach(entry, 1, row, 1, 1)
            grid.attach(suffix, 2, row, 1, 1)
            grid.attach(send, 3, row, 1, 1)
            self.side_entries[label] = (entry, item)
            row += 1
        box.pack_start(grid, False, False, 0)
        return box

    def build_mode_card(self):
        box = card("控制方式")
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        line.get_style_context().add_class("linked")
        self.mode_buttons = {}
        self._syncing_mode = False
        for text in ("本地控制", "远程控制"):
            item = self.command_item(text)
            button = Gtk.ToggleButton(label=text)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.connect("clicked", lambda _b, it=item: self.send_mode(it))
            line.pack_start(button, True, True, 0)
            self.mode_buttons[text] = button
        box.pack_start(line, False, False, 0)
        return box

    # -- send helpers -----------------------------------------------------
    def resolve_command(self, item):
        """Address of a layout button: a hex name, or a parameter name (ParTQControlMode)."""
        device = str(item.get("device", "")).lower()
        name = str(item.get("name", ""))
        try:
            return device, int(name, 16)
        except ValueError:
            pass
        found = self._find_item(self.session_for(device), name)
        if found is None:
            self.app.show_message("“{}”在当前机型里找不到对应参数。".format(self.button_text(item)))
            return device, None
        return device, int(found.get("address"))

    def dispatch_command(self, device, address, label, value):
        template = load_command_frames().get(device)
        if template is None:
            self.app.show_message("“{}”还不能下发：请先点“工具→命令帧校准…”。".format(label))
            self.open_frame_dialog(device)
            template = load_command_frames().get(device)
            if template is None:
                return
        dialog = CommandConfirmDialog(self.app, label, device, address, value, template)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self.send_and_report(label, address, value, template)

    def send_entry(self, item, entry):
        if item is None:
            self.app.show_message("当前机型没有这个给定值。")
            return
        text = entry.get_text().strip().replace("，", "")
        try:
            value = int(round(float(text)))
        except ValueError:
            self.app.show_message("“{}”需要一个数字。".format(self.button_text(item)))
            return
        if not -32768 <= value <= 65535:
            self.app.show_message("下发数值超出 16 位范围。")
            return
        device, address = self.resolve_command(item)
        if address is None:
            return
        entry.typed = False
        self.dispatch_command(device, address, self.button_text(item), value & 0xFFFF)

    def send_mode(self, item):
        if getattr(self, "_syncing_mode", False):
            return
        if item is None:
            self.app.show_message("当前机型没有“控制方式”按钮。")
            return
        device, address = self.resolve_command(item)
        if address is None:
            return
        try:
            value = int(str(item.get("value", "1")))
        except ValueError:
            value = 1
        self.dispatch_command(device, address, self.button_text(item), value & 0xFFFF)

    def update_side_values(self):
        wanted = (("转矩给定", "inu", ["mpr_torque_ref"], ("转矩", "给定")),
                  ("无功给定", "inu", ["Q_given", "Q_givenMonitor"], ("无功", "给定")))
        for label, kind, names, keywords in wanted:
            pair = getattr(self, "side_entries", {}).get(label)
            if pair is None:
                continue
            entry, _item = pair
            if entry.has_focus() or getattr(entry, "typed", False):
                continue
            value, _unit, _item = self.diagram.value(kind, names, keywords)
            text = "" if value is None else self.diagram.brief(value)
            if entry.get_text() != text:
                entry.set_text(text)
        buttons = getattr(self, "mode_buttons", None)
        if buttons:
            value, _unit, _item = self.diagram.value("inu", ["ParTQControlMode"], ("控制", "方式"))
            self._syncing_mode = True
            try:
                for text, button in buttons.items():
                    if value is None:
                        active = False
                    else:
                        active = (text == "远程控制") == (int(round(value)) != 0)
                    if button.get_active() != active:
                        button.set_active(active)
            finally:
                self._syncing_mode = False

    def open_frame_dialog(self, device):
        address = 0
        for item in self.layout.items:
            if item["device"].lower() == device and item["class"] in ("button", "inputbutton"):
                try:
                    address = int(str(item.get("name", "0")), 16)
                except ValueError:
                    address = 0
                break
        dialog = CommandFrameDialog(self.app, device, address)
        dialog.run()
        dialog.destroy()

    def run_command(self, item):
        device = item.get("device", "").lower()
        try:
            address = int(str(item.get("name", "")), 16)
        except ValueError:
            self.app.show_message("“{}”没有可用的命令地址。".format(item.get("text", "")))
            return
        label = item.get("text") or item.get("name")
        if item.get("class") == "inputbutton":
            value = self.ask_value(device, address, label)
            if value is None:
                return
        else:
            try:
                value = int(str(item.get("value", "1")))
            except ValueError:
                value = 1
        self.dispatch_command(device, address, label, value)

    def ask_value(self, device, address, label):
        """The original inputbutton writes the number typed next to it."""
        dialog = Gtk.Dialog(title="{} : {}".format(label, device), parent=self.app, modal=True)
        dialog.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        dialog.add_button("确定（OK）", Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        line.pack_start(Gtk.Label(label="下发数值", xalign=0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_width_chars(12)
        session = self.session_for(device)
        found = self._find_item(session, "0x{:04X}".format(address))
        current = "0"
        if session is not None and found is not None:
            raw = session.values.get(found["address"])
            if raw is not None:
                decoded = decode_value(raw, found, session.family)
                if decoded is not None:
                    current = DiagramView.brief(decoded * float(found.get("scale", 1) or 1))
        entry.set_text(current)
        line.pack_start(entry, False, False, 0)
        box.pack_start(line, False, False, 0)
        hint = Gtk.Label(label="按原版程序写入同一个命令地址，数值为整数（-32768…65535）。", xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(hint, False, False, 0)
        entry.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        dialog.show_all()
        result = None
        if dialog.run() == Gtk.ResponseType.OK:
            try:
                result = int(float(entry.get_text().strip().replace("，", "")))
            except ValueError:
                result = None
        dialog.destroy()
        if result is None:
            return None
        if not -32768 <= result <= 65535:
            self.app.show_message("下发数值超出 16 位范围。")
            return None
        return result & 0xFFFF

    def send_and_report(self, label, address, value, template):
        packet = template.build(random.randrange(65536), address, value)
        self.app.show_message("正在下发“{}”…".format(label))

        def work():
            try:
                with NET:
                    reply = send_command(self.gateway, packet, timeout=1.5)
            except Exception as error:  # never take the window down on a send error
                reply, error_text = None, str(error)
            else:
                error_text = None
            GLib.idle_add(self.report, label, address, packet, reply, error_text)

        threading.Thread(target=work, daemon=True).start()

    def report(self, label, address, packet, reply, error):
        if error:
            text = ("“{}”（0x{:04X}）下发失败：{}\n\n发送帧：{}"
                    .format(label, address, error, hex_bytes(packet)))
        elif reply is None:
            text = ("“{}”（0x{:04X}）已发送，但 1.5 秒内没有收到设备回应。\n\n发送帧：{}\n"
                    "请核对命令帧是否与原版抓包一致，或网关地址是否正确。"
                    .format(label, address, hex_bytes(packet)))
        else:
            text = ("“{}”（0x{:04X}）已发送。\n\n发送帧：{}\n\n设备回应（{} 字节）：\n{}"
                    .format(label, address, hex_bytes(packet), len(reply), hex_bytes(reply)))
        self.app.show_message(text.splitlines()[0])
        dialog = Gtk.MessageDialog(parent=self.app, modal=True,
                                   message_type=Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.CLOSE, text="命令下发")
        dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()
        return False

    def description_for(self, device):
        titles = {"afe": "网侧 AFE", "inu": "机侧 INU"}
        return titles.get(device.split("_", 1)[0], device)

    def label_for(self, device, item):
        session = self.session_for(device)
        name = item.get("name", "")
        found = self._find_item(session, name)
        if found is not None:
            return (found.get("hint") or found.get("name") or name,
                    found.get("unit") or "")
        return (item.get("text") or name, "")

    @staticmethod
    def _find_item(session, name):
        if session is None:
            return None
        found = session.item_for(name)
        if found is not None:
            return found
        if name.lower().startswith("0x"):
            try:
                address = int(name, 16)
            except ValueError:
                return None
            for candidate in session.items:
                if candidate["address"] == address:
                    return candidate
        return None

    # -- data ------------------------------------------------------------
    def session_for(self, description):
        description = description.lower()
        session = self.app.sessions.get((self.gateway, description))
        if session is None:
            # the AFE and INU definitions of one gateway are shown together
            for device in self.app.devices:
                if device.gateway == self.gateway and device.description == description:
                    session = self.app.session_for(device)
                    break
        return session

    def sync_sessions(self):
        if self.removed:
            return False
        for description in sorted({item["device"].lower() for item in self.layout.items}):
            session = self.session_for(description)
            if session is None or description in self.registrations:
                continue
            key = "debug-{}".format(id(self))
            session.listen(key, lambda d=description: self.addresses_for(d),
                           lambda payload, error: self._values(payload, error))
            self.registrations[description] = (session, key)
        return True

    def rebind(self):
        """Follow the new Session objects after the 2 MW model choice changed."""
        for description, (session, key) in list(self.registrations.items()):
            current = self.session_for(description)
            if current is session:
                continue
            try:
                session.unlisten(key)
            except Exception:
                pass
            del self.registrations[description]
        self.sync_sessions()
        self.refresh()
        if hasattr(self, "diagram"):
            self.diagram.area.queue_draw()
        if hasattr(self, "schematic"):
            self.schematic.queue_draw()
        return False

    def addresses_for(self, description):
        session = self.session_for(description)
        if session is None:
            return ()
        result = []
        for item in self.layout.items:
            if item["class"] not in ("edit", "lamp") or item["device"].lower() != description:
                continue
            found = self._find_item(session, item["name"])
            if found is not None:
                result.append(found["address"])
        return result

    def _values(self, _payload, error):
        if self.removed:
            return
        self.refresh()
        if error:
            self.app.show_message(error)

    def refresh(self):
        if self.removed:
            return False
        for device, item, label in self.rows:
            session = self.session_for(device)
            found = self._find_item(session, item.get("name", ""))
            text = "—"
            if session is not None and found is not None:
                raw = session.values.get(found["address"])
                if raw is not None:
                    value = decode_value(raw, found, session.family)
                    if value is not None:
                        text = fmt_display(value * float(item.get("scale", 1) or 1))
            if label.get_text() != text:
                label.set_text(text)
                label.set_tooltip_text(text)
                size = 13 if len(text) <= 8 else 11 if len(text) <= 11 else 9
                attributes = Pango.AttrList()
                attributes.insert(Pango.attr_size_new(size * Pango.SCALE))
                label.set_attributes(attributes)
        for device, item, led in self.leds:
            session = self.session_for(device)
            found = self._find_item(session, item.get("name", ""))
            on = False
            if session is not None and found is not None:
                raw = session.values.get(found["address"])
                if raw is not None:
                    on = bool(decode_value(raw, found, session.family))
            if item.get("reversed"):
                on = not on
            led.set_active(on)
        self.clock.set_text(time.strftime("%H:%M:%S"))
        self.update_side_values()
        visible = self.stack.get_visible_child_name()
        if visible == "schematic":
            self.schematic.queue_draw()
        elif visible == "diagram":
            self.diagram.area.queue_draw()
        return True

    def close(self):
        if self.refresh_timer:
            GLib.source_remove(self.refresh_timer)
            self.refresh_timer = None
        for session, key in self.registrations.values():
            session.unlisten(key)
        self.registrations.clear()
        MdiChild.close(self)


# ---------------------------------------------------------------- diagram

DIAGRAM_WIDTH = 652
DIAGRAM_HEIGHT = 530


class DiagramView(Gtk.ScrolledWindow):
    """The converter's single-line diagram, drawn with cairo.

    The structure follows the original 调试界面: the grid feeds the stator through
    the grid contactor, and the rotor through the frame breaker, the main
    contactor, the AFE, the DC bus and the INU. Every measured value sits next to
    the element it belongs to instead of in a plain list.
    """

    INK = (0.13, 0.17, 0.23)
    MUTED = (0.42, 0.48, 0.56)
    LINE = (0.36, 0.42, 0.51)
    BORDER = (0.84, 0.87, 0.92)
    PANEL = (0.975, 0.982, 0.994)
    GREEN = (0.10, 0.62, 0.30)
    RED = (0.84, 0.20, 0.20)
    GREY = (0.76, 0.79, 0.84)

    def __init__(self, window):
        Gtk.ScrolledWindow.__init__(self)
        self.window = window
        # The scene scales to whatever the panel leaves, so never scroll it.
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
        self.area = Gtk.DrawingArea()
        # A small minimum only: the scene scales to whatever the panel leaves.
        # Asking for the full 652x530 minimum pushed the operation column past
        # the window edge, which clipped the cards' right gutter.
        self.area.set_size_request(240, 200)
        self.area.set_hexpand(True)
        self.area.set_vexpand(True)
        self.area.connect("draw", self.draw)
        self.add(self.area)

    # -- live values -----------------------------------------------------
    def _device(self, kind):
        for item in self.window.layout.items:
            device = item["device"].lower()
            if device.startswith(kind + "_"):
                return device
        return None

    def _session(self, kind):
        device = self._device(kind)
        return self.window.session_for(device) if device else None

    def _kinds(self):
        result = []
        for item in self.window.layout.items:
            kind = item["device"].lower().split("_", 1)[0]
            if kind not in result:
                result.append(kind)
        return result

    def _scale(self, kind, name):
        device = self._device(kind)
        for item in self.window.layout.items:
            if item["device"].lower() == device and item.get("name") == name:
                try:
                    return float(item.get("scale", 1) or 1)
                except (TypeError, ValueError):
                    return 1.0
        return 1.0

    def value(self, kind, names, keywords=()):
        """(value, unit, item) of the first matching variable, None when absent."""
        session = self._session(kind)
        if session is None:
            return None, "", None
        found = None
        for name in names:
            found = self.window._find_item(session, name)
            if found is not None:
                break
        if found is None and keywords:
            for candidate in session.items:
                text = "{} {}".format(candidate.get("name", ""), candidate.get("hint", "")).lower()
                if all(word.lower() in text for word in keywords):
                    found = candidate
                    break
        if found is None:
            return None, "", None
        unit = found.get("unit") or ""
        raw = session.values.get(found["address"])
        if raw is None:
            return None, unit, found
        result = decode_value(raw, found, session.family)
        if result is None:
            return None, unit, found
        return result * self._scale(kind, found["name"]), unit, found

    def value_any(self, names, keywords=()):
        fallback = None
        for kind in self._kinds():
            value, unit, item = self.value(kind, names, keywords)
            if item is None:
                continue
            if value is not None:
                return value, unit, item, kind
            if fallback is None:
                fallback = (value, unit, item, kind)
        if fallback is not None:
            return fallback
        return None, "", None, None

    def lamp_any(self, names, keywords=()):
        value, _unit, item, kind = self.value_any(names, keywords)
        return self._lamp_from(value, item, kind)

    def _lamp_from(self, value, item, kind):
        if item is None or value is None:
            return None
        # The diagram has one lamp per switch, so it shows the state itself; the
        # layout's `reversed` only selects which bitmap lamp lights.
        return bool(value)

    # -- small drawing helpers -------------------------------------------
    @staticmethod
    def text(context, x, y, value, size=12, bold=False, color=(0.13, 0.17, 0.23), anchor="start"):
        layout = PangoCairo.create_layout(context)
        font = Pango.FontDescription()
        font.set_family("Sans")
        # Absolute size = pixels. Points grow with the font map's DPI, which made
        # the values overflow their boxes on the Kylin desktop.
        font.set_absolute_size(int(round(size * Pango.SCALE)))
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_text(str(value), -1)
        width, height = layout.get_pixel_size()
        if anchor == "center":
            x -= width / 2.0
        elif anchor == "end":
            x -= width
        context.move_to(x, y)
        context.set_source_rgb(*color)
        PangoCairo.show_layout(context, layout)
        # Leave no open subpath: a later arc() would otherwise join up to the
        # last piece of text.
        context.new_path()
        return width, height

    @staticmethod
    def round_rect(context, x, y, width, height, radius=6):
        context.new_sub_path()
        context.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        context.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        context.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        context.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        context.close_path()

    @staticmethod
    def brief(value):
        """Short, readable value for a diagram tag; the list view keeps full precision."""
        if value is None:
            return "—"
        if isinstance(value, int):
            return str(value)
        if not math.isfinite(value):
            return "—"
        size = abs(value)
        if size >= 1000:
            return "{:.0f}".format(value)
        if size >= 100:
            return "{:.1f}".format(value)
        if size >= 10:
            return "{:.2f}".format(value)
        return "{:.3f}".format(value)

    @staticmethod
    def readout(value, unit=""):
        if value is None:
            return "—"
        text = DiagramView.brief(value)
        return "{} {}".format(text, unit) if unit else text

    @staticmethod
    def pair(high, low, unit=""):
        if high is None and low is None:
            return "—"
        text = "{} / {}".format(DiagramView.brief(high) if high is not None else "—",
                                DiagramView.brief(low) if low is not None else "—")
        return "{} {}".format(text, unit) if unit else text

    def text_width(self, context, value, size=12, bold=False):
        layout = PangoCairo.create_layout(context)
        font = Pango.FontDescription()
        font.set_family("Sans")
        # Absolute size = pixels. Points grow with the font map's DPI, which made
        # the values overflow their boxes on the Kylin desktop.
        font.set_absolute_size(int(round(size * Pango.SCALE)))
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_text(str(value), -1)
        return layout.get_pixel_size()[0]

    def fit_size(self, context, value, size, width, bold=True):
        """Largest of four sizes that keeps the value inside the box."""
        for candidate in (size, size - 1, size - 2, size - 3):
            if self.text_width(context, value, candidate, bold) <= width:
                return candidate
        return size - 4

    def ellipsis(self, context, value, size, width, bold=False):
        text = str(value)
        while text and self.text_width(context, text + "…", size, bold) > width:
            text = text[:-1]
        return text + "…" if text else ""

    # -- values -----------------------------------------------------------
    @staticmethod
    def unit_text(unit):
        """The definition files spell reactive power 'kvar'; the panel shows kVar."""
        text = str(unit or "").strip()
        return "kVar" if text.lower() == "kvar" else text

    @staticmethod
    def integer(value):
        """Status words are bit maps, never fractions."""
        if value is None:
            return "—"
        try:
            return str(int(round(float(value))))
        except (TypeError, ValueError):
            return "—"

    @staticmethod
    def temp(value):
        """Temperatures read to one decimal; two decimal places overflow the card."""
        if value is None:
            return "—"
        try:
            return "{:.1f}".format(float(value))
        except (TypeError, ValueError):
            return "—"

    @staticmethod
    def span(low, high, unit=""):
        """最低 and 最高 on one line, the way the original shows them."""
        unit = DiagramView.unit_text(unit)
        if low is None and high is None:
            return "—"
        text = "最低 {}　最高 {}".format(DiagramView.temp(low), DiagramView.temp(high))
        return "{} {}".format(text, unit) if unit else text

    def chip(self, context, x, y, width, label, value, unit="", alert=False, height=40):
        """A value box: the unit rides on the label line, the value gets its own."""
        self.round_rect(context, x, y, width, height, 6)
        context.set_source_rgb(1, 1, 1)
        context.fill_preserve()
        context.set_line_width(1)
        context.set_source_rgb(*(self.RED if alert else self.BORDER))
        context.stroke()
        unit = self.unit_text(unit)
        unit_width = 0
        if unit:
            unit_width = self.text_width(context, unit, 9) + 6
            self.text(context, x + width - 8, y + 5, unit, 9, color=self.MUTED, anchor="end")
        room = width - 16 - unit_width
        if self.text_width(context, label, 9) > room:
            label = self.ellipsis(context, label, 9, max(14, room))
        self.text(context, x + 8, y + 5, label, 9, color=self.MUTED)
        size = self.fit_size(context, value, 15, width - 16)
        self.text(context, x + 8, y + height - 21, value, size, bold=True,
                  color=(self.RED if alert else self.INK))

    def card(self, context, x, y, width, height, title, note=""):
        self.round_rect(context, x, y, width, height, 9)
        context.set_source_rgb(*self.PANEL)
        context.fill_preserve()
        context.set_line_width(1)
        context.set_source_rgb(*self.BORDER)
        context.stroke()
        self.text(context, x + 14, y + 9, title, 11, bold=True, color=(0.31, 0.37, 0.45))
        if note:
            self.text(context, x + width - 14, y + 11, note, 9, color=self.MUTED, anchor="end")
        context.set_line_width(1)
        context.set_source_rgb(*self.BORDER)
        context.move_to(x + 14, y + 30)
        context.line_to(x + width - 14, y + 30)
        context.stroke()

    def row(self, context, x, y, width, label, value, lamp=None):
        label_width, _height = self.text(context, x, y, label, 10, color=self.MUTED)
        if lamp is not None:
            self.lamp_dot(context, x + label_width + 10, y + 6, lamp)
        room = width - label_width - 18
        size = 12
        while size > 9 and self.text_width(context, value, size, True) > room:
            size -= 1
        value = self.ellipsis(context, value, size, room, True) if room < 30 else value
        self.text(context, x + width, y - 1, value, size, bold=True, color=self.INK, anchor="end")

    def lamp_dot(self, context, cx, cy, on, radius=5):
        if on:
            context.set_source_rgba(self.GREEN[0], self.GREEN[1], self.GREEN[2], 0.22)
            context.arc(cx, cy, radius + 3, 0, 2 * math.pi)
            context.fill()
            context.set_source_rgb(*self.GREEN)
        else:
            context.set_source_rgb(*self.GREY)
        context.arc(cx, cy, radius, 0, 2 * math.pi)
        context.fill()

    def switch(self, context, x1, x2, y, closed, breaker=False):
        if breaker:
            context.set_line_width(1)
            context.set_source_rgb(*self.BORDER)
            context.rectangle(x1 - 9, y - 17, x2 - x1 + 18, 34)
            context.stroke()
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(x1, y)
        context.line_to(x2, y if closed else y - 10)
        context.stroke()
        for x in (x1, x2):
            context.set_source_rgb(*self.LINE)
            context.arc(x, y, 3, 0, 2 * math.pi)
            context.fill()

    def ac_source(self, context, cx, cy, radius):
        context.set_line_width(1.6)
        context.set_source_rgb(*self.LINE)
        context.arc(cx, cy, radius, 0, 2 * math.pi)
        context.stroke()
        context.new_path()
        span = radius - 5
        for index in range(21):
            step = index / 20.0
            x = cx - span + step * 2 * span
            y = cy + 3.2 * math.sin(step * 2 * math.pi)
            if index == 0:
                context.move_to(x, y)
            else:
                context.line_to(x, y)
        context.set_line_width(1.2)
        context.stroke()

    def igbt(self, context, cx, cy):
        """Standard IGBT: gate bar, body bar, collector and emitter with an arrow."""
        context.set_line_width(1.5)
        context.set_source_rgb(0.36, 0.42, 0.51)
        context.set_line_cap(1)  # round
        context.move_to(cx - 18, cy)
        context.line_to(cx - 6, cy)
        context.move_to(cx - 6, cy - 12)
        context.line_to(cx - 6, cy + 12)
        context.move_to(cx + 1, cy - 12)
        context.line_to(cx + 1, cy + 12)
        context.move_to(cx + 1, cy - 8)
        context.line_to(cx + 10, cy - 8)
        context.line_to(cx + 10, cy - 22)
        context.move_to(cx + 1, cy + 8)
        context.line_to(cx + 10, cy + 8)
        context.line_to(cx + 10, cy + 22)
        context.stroke()
        context.new_path()
        context.move_to(cx + 10, cy + 8)
        context.line_to(cx + 3, cy + 4)
        context.line_to(cx + 3, cy + 12)
        context.close_path()
        context.fill()
        context.set_line_cap(0)

    def block(self, context, x, y, width, height, title, kind, fault_names, fault_keywords):
        self.round_rect(context, x, y, width, height, 8)
        context.set_source_rgb(0.972, 0.978, 0.990)
        context.fill_preserve()
        context.set_line_width(1.2)
        context.set_source_rgb(0.72, 0.78, 0.86)
        context.stroke()
        cx = x + width / 2.0
        size = self.fit_size(context, title, 9, width - 16, bold=True)
        self.text(context, cx, y + 9, title, size, bold=True, color=(0.31, 0.37, 0.45),
                  anchor="center")
        self.igbt(context, cx, y + 43)
        value, _unit, item = self.value(kind, fault_names, fault_keywords)
        fault = None
        if item is not None and value is not None:
            fault = int(round(value))
        if fault is None:
            text, color, on = "故障 —", self.MUTED, None
        elif fault:
            text, color, on = "故障 0x{:04X}".format(fault), self.RED, True
        else:
            text, color, on = "正常", self.GREEN, False
        bold = fault is not None and fault != 0
        text_width = self.text_width(context, text, 9, bold)
        left = cx - (4 + 4 + 5 + text_width) / 2.0
        top = y + 74
        _width, line_height = self.text(context, left + 4 + 4 + 5, top, text, 9, bold=bold,
                                        color=color)
        # Centre the lamp on the text box, not on its top edge.
        self.lamp_dot(context, left + 4, top + line_height / 2.0, on, radius=4)

    # -- circuit drawing --------------------------------------------------
    PHASE = ((0.86, 0.62, 0.04), (0.10, 0.60, 0.30), (0.80, 0.20, 0.20))  # 黄 / 绿 / 红

    def phase_line(self, context, points, color, width=1.8):
        context.set_source_rgb(*color)
        context.set_line_width(width)
        moved = False
        for x, y in points:
            if not moved:
                context.move_to(x, y)
                moved = True
            else:
                context.line_to(x, y)
        context.stroke()

    def phase_bus(self, context, x1, x2, ys, width=1.8):
        for color, y in zip(self.PHASE, ys):
            self.phase_line(context, ((x1, y), (x2, y)), color, width)

    def phase_dot(self, context, cx, cy, color, radius=3):
        context.set_source_rgb(*color)
        context.arc(cx, cy, radius, 0, 2 * math.pi)
        context.fill()

    def route(self, context, points, color, width=1.8, radius=6.0):
        """Polyline with rounded corners, used for the tap and rotor runs."""
        context.set_source_rgb(*color)
        context.set_line_width(width)
        context.move_to(points[0][0], points[0][1])
        for index in range(1, len(points) - 1):
            x0, y0 = points[index - 1]
            x1, y1 = points[index]
            x2, y2 = points[index + 1]
            v1 = (x1 - x0, y1 - y0)
            v2 = (x2 - x1, y2 - y1)
            n1 = math.hypot(v1[0], v1[1])
            n2 = math.hypot(v2[0], v2[1])
            if not n1 or not n2:
                continue
            bend = min(radius, n1 / 2.0, n2 / 2.0)
            ax, ay = x1 - v1[0] / n1 * bend, y1 - v1[1] / n1 * bend
            bx, by = x1 + v2[0] / n2 * bend, y1 + v2[1] / n2 * bend
            context.line_to(ax, ay)
            context.curve_to(ax + (x1 - ax) * 2 / 3.0, ay + (y1 - ay) * 2 / 3.0,
                             bx + (x1 - bx) * 2 / 3.0, by + (y1 - by) * 2 / 3.0,
                             bx, by)
        context.line_to(points[-1][0], points[-1][1])
        context.stroke()

    def pole_switch(self, context, x, ys, closed, breaker=False):
        """Three-pole breaker/contactor centred on the middle phase."""
        for color, y in zip(self.PHASE, ys):
            context.set_source_rgb(*color)
            context.set_line_width(2.4)
            context.set_line_cap(1)
            context.move_to(x + 2, y)
            context.line_to(x + 26, y if closed else y - 9)
            context.stroke()
            context.set_line_cap(0)
            for dx in (x, x + 28):
                self.phase_dot(context, dx, y, color, 2.6)
        middle = ys[1]
        context.set_line_width(1)
        context.set_source_rgb(*(self.LINE if not breaker else (0.45, 0.51, 0.58)))
        context.set_dash([] if breaker else [3, 3])
        context.move_to(x - 6, min(ys) - 4)
        context.line_to(x - 6, max(ys) + 4)
        context.stroke()
        context.set_dash([])

    def switch_caption(self, context, cx, top, label, state, lamp_y):
        """Label above the element, lamp and wording centred below it."""
        self.text(context, cx, top, label, 9, bold=True, color=(0.29, 0.33, 0.39), anchor="center")
        text = "—" if state is None else ("闭合" if state else "断开")
        text_width = self.text_width(context, text, 8)
        left = cx - (8 + 5 + text_width) / 2.0
        self.lamp_dot(context, left + 4, lamp_y, state, radius=3.5)
        self.text(context, left + 13, lamp_y - 8, text, 8, color=self.MUTED)

    def capacitor(self, context, x1, x2, cy):
        context.set_line_width(2)
        context.set_source_rgb(0.30, 0.36, 0.44)
        context.move_to(x1 + 4, cy - 3)
        context.line_to(x2 - 4, cy - 3)
        context.move_to(x1 + 4, cy + 3)
        context.line_to(x2 - 4, cy + 3)
        context.stroke()

    def dc_bus(self, context, xp, xn, top, bottom, plate=396):
        """+ and − rails joined by one series capacitor."""
        context.set_line_width(2.4)
        context.set_source_rgb(0.78, 0.24, 0.20)
        context.move_to(xp, top)
        context.line_to(xn, top)
        context.stroke()
        context.set_source_rgb(0.15, 0.38, 0.72)
        context.move_to(xp, bottom)
        context.line_to(xn, bottom)
        context.stroke()
        context.set_line_width(2)
        context.set_source_rgb(0.30, 0.36, 0.44)
        context.move_to(plate, top)
        context.line_to(plate, top + 18)
        context.move_to(plate - 13, top + 18)
        context.line_to(plate + 13, top + 18)
        context.move_to(plate - 13, top + 25)
        context.line_to(plate + 13, top + 25)
        context.move_to(plate, top + 25)
        context.line_to(plate, bottom)
        context.stroke()

    def generator(self, context, cx, cy, radius):
        # stator ring with three coil groups
        context.set_source_rgb(0.972, 0.984, 0.996)
        context.arc(cx, cy, radius, 0, 2 * math.pi)
        context.fill_preserve()
        context.set_line_width(1.6)
        context.set_source_rgb(0.58, 0.66, 0.76)
        context.stroke()
        context.set_line_width(3)
        for index, color in enumerate(self.PHASE):
            start = math.radians(150 + index * 40)
            context.set_source_rgb(*color)
            context.arc(cx, cy, radius - 9, start, start + 0.5)
            context.stroke()
        # rotor with winding bars
        inner = radius - 20
        context.set_source_rgb(0.992, 0.945, 0.878)
        context.arc(cx, cy, inner, 0, 2 * math.pi)
        context.fill_preserve()
        context.set_line_width(1.3)
        context.set_source_rgb(0.75, 0.54, 0.27)
        context.stroke()
        context.set_line_width(1.6)
        context.set_source_rgb(0.69, 0.46, 0.18)
        for offset in (-7, 0, 7):
            context.move_to(cx + offset, cy - inner + 8)
            context.line_to(cx + offset, cy + inner - 8)
        context.stroke()
        # shaft: it reaches through the stator ring to the rotor circle, so the
        # rod reads as one piece from the slip rings into the machine.
        context.set_source_rgb(0.54, 0.58, 0.64)
        context.rectangle(cx + inner - 2, cy - 3.5, 130, 7)
        context.fill()
        # three slip rings on the shaft, each with its brush
        for index in range(3):
            x = cx + radius + 56 + index * 16
            context.set_source_rgb(1, 1, 1)
            context.arc(x, cy, 7, 0, 2 * math.pi)
            context.fill_preserve()
            context.set_line_width(2)
            context.set_source_rgb(0.35, 0.40, 0.46)
            context.stroke()
            context.set_source_rgb(0.23, 0.26, 0.31)
            context.rectangle(x - 4, cy + 7, 8, 6)
            context.fill()

    # -- scene -----------------------------------------------------------
    def draw(self, widget, context):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(1, 1, 1)
        context.paint()
        if width < 20 or height < 20:
            return False
        scale = min(width / float(DIAGRAM_WIDTH), height / float(DIAGRAM_HEIGHT))
        context.save()
        context.translate((width - DIAGRAM_WIDTH * scale) / 2.0,
                          (height - DIAGRAM_HEIGHT * scale) / 2.0)
        context.scale(scale, scale)
        self.scene(context)
        context.restore()
        return False

    def scene(self, context):
        # ---- geometry ---------------------------------------------------
        ys_up = (96, 106, 116)          # 电网 / 定子支路
        ys_down = (236, 246, 256)       # 主接触器 / 转子支路

        self.text(context, 330, 6, "双馈变流器调试界面", 15, bold=True, anchor="center")

        # ---- 电网 -------------------------------------------------------
        self.ac_source(context, 32, 106, 15)
        self.text(context, 32, 74, "电网", 10, bold=True, anchor="center")
        self.phase_bus(context, 47, 76, ys_up)

        # ---- 框架断路器：电网进来的第一只断路器 -------------------------
        breaker = self.lamp_any(["框断状态位", "框断状态"], ("框断",))
        self.pole_switch(context, 76, ys_up, bool(breaker))
        self.switch_caption(context, 90, 66, "框架断路器", breaker, max(ys_up) + 26)

        # ---- 并网接触器 -> 定子 ------------------------------------------
        self.phase_bus(context, 104, 236, ys_up)
        closed = self.lamp_any(["io_feedback", "StatorBrkOnFlag"], ("并网",))
        self.pole_switch(context, 236, ys_up, bool(closed))
        self.switch_caption(context, 250, 66, "并网接触器", closed, max(ys_up) + 26)
        self.phase_bus(context, 264, 430, ys_up)

        # ---- 母线分出的一路：主接触器 -> 网侧功率单元 --------------------
        for index, color in enumerate(self.PHASE):
            x = 174 - index * 12
            self.phase_dot(context, x, ys_up[index], color)
            # Stop at the contactor: a wire drawn through it would still look
            # connected while the blade is open.
            self.route(context, ((x, ys_up[index]), (x, ys_down[index] - 6),
                                 (x + 6, ys_down[index]), (194, ys_down[index])), color)
        main = self.lamp_any(["主接触器状态位", "主接触器状态"], ("主接触器",))
        self.pole_switch(context, 196, ys_down, bool(main))
        self.phase_bus(context, 226, 244, ys_down)
        self.switch_caption(context, 210, 212, "主接触器", main, max(ys_down) + 26)

        self.block(context, 244, 196, 96, 96, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 452, 196, 96, 96, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))

        # ---- 直流母线：+ / − 两条母排和母线电容 --------------------------
        self.dc_bus(context, 340, 452, 222, 268)
        self.text(context, 346, 200, "+", 11, bold=True, color=(0.78, 0.24, 0.20))
        self.text(context, 346, 270, "−", 11, bold=True, color=(0.15, 0.38, 0.72))
        self.text(context, 414, 236, "母线电容", 8, color=self.MUTED)
        self.text(context, 396, 280, "直流母线", 9, bold=True, color=(0.29, 0.33, 0.39),
                  anchor="center")

        # ---- 发电机 ------------------------------------------------------
        self.generator(context, 470, 106, 42)
        self.text(context, 424, 78, "定子", 8, color=self.MUTED, anchor="end")
        # Between the stator ring and the rotor circle, clear of the winding bars.
        self.text(context, 470, 135, "转子", 8, color=self.MUTED, anchor="center")
        # Below the shaft, left of the first slip ring.
        self.text(context, 552, 126, "滑环", 8, color=self.MUTED, anchor="end")

        # ---- 机侧功率单元 -> 滑环 -> 转子 --------------------------------
        for index, color in enumerate(self.PHASE):
            ring = (600, 584, 568)[index]
            y = ys_down[index]
            self.route(context, ((548, y), (ring - 6, y), (ring, y - 6), (ring, 113)), color)

        # ---- 数值 --------------------------------------------------------
        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 296, 42, 104, "定子电压", self.brief(stator_u), stator_unit, height=36)
        speed, speed_unit, _item = self.value("inu", ["mpr_zhuansu"], ("转速",))
        self.chip(context, 506, 42, 92, "转子转速", self.brief(speed), speed_unit, height=36)

        grid_u, grid_u_unit, _item = self.value("afe", ["npr_uglp_rms"], ("网侧", "电压"))
        power, power_unit, _item = self.value("inu", ["mpr_GridPower"], ("有功",))
        reactive, reactive_unit, _item = self.value("inu", ["mpr_GridRepower"], ("无功",))
        # Equal breathing room to the left edge, the breaker caption above and
        # the phase taps on the right.
        self.chip(context, 22, 158, 104, "电网电压", self.brief(grid_u), grid_u_unit, height=38)
        self.chip(context, 22, 202, 104, "有功", self.brief(power), power_unit, height=38)
        self.chip(context, 22, 246, 104, "无功", self.brief(reactive), reactive_unit, height=38)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 340, 150, 112, "直流母线电压", self.brief(udc), udc_unit, height=36)
        context.set_line_width(1)
        context.set_source_rgb(*self.BORDER)
        context.set_dash([2, 2])
        context.move_to(352, 186)
        context.line_to(352, 222)
        context.stroke()
        context.set_dash([])

        # ---- 两侧电流 ----------------------------------------------------
        afe_d, afe_d_unit, _item = self.value("afe", ["npr_ibdp_flt"], ("d轴",))
        afe_q, afe_q_unit, _item = self.value("afe", ["npr_ibqp_flt"], ("q轴",))
        inu_d, inu_d_unit, _item = self.value("inu", ["mpr_ibdp_flt"], ("d轴",))
        inu_q, inu_q_unit, _item = self.value("inu", ["mpr_ibqp_flt"], ("q轴",))
        self.chip(context, 231, 308, 58, "Id", self.brief(afe_d), afe_d_unit, height=40)
        self.chip(context, 295, 308, 58, "Iq", self.brief(afe_q), afe_q_unit, height=40)
        self.chip(context, 439, 308, 58, "Id", self.brief(inu_d), inu_d_unit, height=40)
        self.chip(context, 503, 308, 58, "Iq", self.brief(inu_q), inu_q_unit, height=40)

        # ---- 系统观测状态量 ----------------------------------------------
        self.card(context, 12, 364, 628, 150, "系统观测状态量", "每 0.7 秒刷新")
        sync = self.lamp_any(["tongbu_ok"], ("同步",))
        theta, theta_unit, _item = self.value("inu", ["mpr_errtheta"], ("相位差",))
        grid_state, _unit, _item = self.value("afe", ["npr_runstatus"], ("网侧", "状态"))
        machine_state, _unit, _item = self.value("inu", ["mpr_status"], ("机侧", "状态"))
        self.row(context, 28, 410, 278, "同步",
                 "—" if sync is None else ("已同步" if sync else "未同步"), lamp=sync)
        self.row(context, 28, 436, 278, "相位差", self.readout(theta, theta_unit))
        self.row(context, 28, 462, 278, "网侧状态", self.integer(grid_state))
        self.row(context, 28, 488, 278, "机侧状态", self.integer(machine_state))

        afe_hi, afe_unit, _item = self.value("afe", ["npr_temphigh"], ("网侧", "温度"))
        afe_lo, _unit, _item = self.value("afe", ["npr_templow"], ("网侧", "温度"))
        inu_hi, inu_unit, _item = self.value("inu", ["mpr_TempH"], ("机侧", "温度"))
        inu_lo, _unit, _item = self.value("inu", ["mpr_TempL"], ("机侧", "温度"))
        grid_f, grid_f_unit, _item = self.value("afe", ["npr_omegag"], ("网侧", "频率"))
        machine_f, machine_f_unit, _item = self.value("inu", ["mpr_omegag"], ("机侧", "频率"))
        self.row(context, 322, 410, 302, "网侧模块温度", self.span(afe_lo, afe_hi, afe_unit))
        self.row(context, 322, 436, 302, "机侧模块温度", self.span(inu_lo, inu_hi, inu_unit))
        self.row(context, 322, 462, 302, "网侧频率", self.readout(grid_f, grid_f_unit))
        self.row(context, 322, 488, 302, "机侧频率", self.readout(machine_f, machine_f_unit))


class SchematicView(Gtk.ScrolledWindow):
    """The original bitmap template, with text fitted to each box."""
    def __init__(self, window):
        Gtk.ScrolledWindow.__init__(self)
        self.window = window
        # The scene scales to whatever the panel leaves, so never scroll it.
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
        # The bitmap is a template, not the window's size: without this the
        # 1170-pixel background image made the debug window open wider than the
        # desktop and pushed the operation column off the right edge.
        self.set_propagate_natural_width(False)
        self.set_propagate_natural_height(False)
        self.set_size_request(240, 200)
        self.canvas = Gtk.DrawingArea()
        image = window.image
        width = image.get_width() if image else 900
        height = image.get_height() if image else 520
        self.canvas.set_size_request(min(width, 320), min(height, 220))
        self.canvas.connect("draw", self.draw)
        self.stage = Gtk.Overlay()
        if image is not None:
            picture = Gtk.Image.new_from_pixbuf(image)
            # Pin the bitmap to the top-left corner: a centred image would slide
            # away from the value boxes when the window is resized.
            picture.set_halign(Gtk.Align.START)
            picture.set_valign(Gtk.Align.START)
            self.stage.add(picture)
        self.canvas.set_halign(Gtk.Align.FILL)
        self.canvas.set_valign(Gtk.Align.FILL)
        self.stage.add_overlay(self.canvas)
        self.add(self.stage)

    def draw(self, widget, context):
        if self.window.image is None:
            context.set_source_rgb(0.94, 0.94, 0.94)
            context.rectangle(0, 0, widget.get_allocated_width(), widget.get_allocated_height())
            context.fill()
        for item in self.window.layout.items:
            self.draw_item(context, item)
        return False

    @staticmethod
    def fit_size(context, text, max_width, start=10.0, minimum=6.0):
        size = start
        while size > minimum:
            layout = PangoCairo.create_layout(context)
            layout.set_text(text, -1)
            layout.set_font_description(Pango.FontDescription("Sans {}".format(size)))
            if layout.get_pixel_size()[0] <= max_width:
                return size
            size -= 0.5
        return minimum

    def draw_item(self, context, item):
        left, top = item["left"], item["top"]
        width, height = item["width"], item["height"]
        kind = item["class"]
        session = self.window.session_for(item["device"].lower())
        found = self.window._find_item(session, item.get("name", ""))
        value = None
        if session is not None and found is not None:
            raw = session.values.get(found["address"])
            if raw is not None:
                value = decode_value(raw, found, session.family)
        if kind == "edit":
            context.set_source_rgb(1, 1, 1)
            self.round(context, left, top, width, height, 2)
            context.fill_preserve()
            context.set_source_rgb(0.55, 0.60, 0.66)
            context.set_line_width(1)
            context.stroke()
            text = "" if value is None else fmt_display(value * float(item.get("scale", 1) or 1))
            if text:
                size = self.fit_size(context, text, width - 5, 10.0, 6.0)
                context.save()
                context.rectangle(left + 1, top + 1, width - 2, height - 2)
                context.clip()
                context.set_source_rgb(0.05, 0.12, 0.22)
                draw_text(context, text, left + width - 3, top + height / 2.0, size, "right")
                context.restore()
        elif kind == "lamp":
            on = bool(value)
            if item.get("reversed"):
                on = not on
            context.set_source_rgb(0.30, 0.34, 0.38)
            self.round(context, left, top, width, height, 2)
            context.fill()
            if on:
                context.set_source_rgb(0.16, 0.78, 0.36)
            else:
                context.set_source_rgb(0.20, 0.23, 0.26)
            self.round(context, left + 1, top + 1, width - 2, height - 2, 2)
            context.fill()
        else:
            context.set_source_rgb(0.93, 0.95, 0.97)
            self.round(context, left, top, width, height, 3)
            context.fill_preserve()
            context.set_source_rgb(0.62, 0.68, 0.74)
            context.stroke()
            context.set_source_rgb(0.15, 0.20, 0.27)
            text = item.get("text", "")
            size = self.fit_size(context, text, width - 6, 10.0, 6.5)
            draw_text(context, text, left + width / 2.0, top + height / 2.0, size, "center")

    @staticmethod
    def round(context, x, y, width, height, radius):
        context.new_sub_path()
        context.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        context.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        context.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        context.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        context.close_path()


def wrap_window(header, content):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    box.pack_start(header, False, False, 0)
    box.pack_start(content, True, True, 0)
    return box


# ---------------------------------------------------------------- wave windows

class SplitColumns(Gtk.Box):
    """Content on the left, a pinned column of ``panel_width`` on the right.

    GtkBox and GtkGrid both let a wide child widen its own column, which moved
    the content around and left a gap at the window edge. Here the side column
    is always given exactly ``panel_width`` and every spare pixel goes to the
    left side, however the window is resized.
    """

    def __init__(self, panel_width=272):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.panel_width = panel_width

    @staticmethod
    def _rect(x, y, width, height):
        # Gdk.Rectangle's constructor ignores its arguments in newer PyGObject.
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), int(width), int(height)
        return rect

    def do_size_allocate(self, allocation):
        # The base class records the widget's own allocation before we place
        # the children by hand.
        Gtk.Box.do_size_allocate(self, allocation)
        children = self.get_children()
        if len(children) != 3 or allocation.width < 320:
            return
        left, separator, panel = children
        panel_width = min(self.panel_width, allocation.width - 120)
        left_width = allocation.width - panel_width - 1
        x, y = allocation.x, allocation.y
        left.size_allocate(self._rect(x, y, left_width, allocation.height))
        separator.size_allocate(self._rect(x + left_width, y, 1, allocation.height))
        panel.size_allocate(self._rect(x + left_width + 1, y, panel_width,
                                       allocation.height))


class WaveViewer(MdiChild):
    """Recorder style window: plot at the left, channel list and ruler at right."""

    def __init__(self, app, title, wave, info=None, footer=None, width=1060, height=620):
        self.app = app
        self.wave = wave
        self.info = info or []
        self.info_values = {}
        self.plot = WavePlot()
        self.plot.set_data(wave)
        self.channel_lists = []
        self.ruler = {}
        self.drawing_button = None
        self.footer_text = footer
        self.value_labels = {}
        if not hasattr(self, "show_values"):
            self.show_values = False
        MdiChild.__init__(self, app.desktop, title, width, height)
        self.set_content(self.build_body())
        self.plot.cursor_listeners.append(self.update_ruler)

    # -- layout ----------------------------------------------------------
    def build_body(self):
        body = SplitColumns(272)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        toolbar = self.build_view_toolbar()
        if toolbar is not None:
            left.pack_start(toolbar, False, False, 0)
        left.pack_start(self.plot, True, True, 0)
        self.footer = Gtk.Label(xalign=0)
        self.footer.get_style_context().add_class("footer")
        self.footer.set_text(self.footer_text or self.default_footer())
        left.pack_start(self.footer, False, False, 0)
        left.set_hexpand(True)
        body.pack_start(left, True, True, 0)
        body.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        panel.set_border_width(12)
        panel.set_size_request(248, -1)
        if self.info:
            block = card("记录", "录波文件")
            for label, value in self.info:
                row, text = field_row(label, value, 66)
                self.info_values[label] = text
                block.pack_start(row, False, False, 0)
            panel.pack_start(block, False, False, 0)
        panel.pack_start(self.channel_block("模拟通道", self.wave.analog()), False, False, 0)
        if self.wave.digital():
            panel.pack_start(self.channel_block("数字通道", self.wave.digital()), False, False, 0)
        panel.pack_start(self.yzoom_block(), False, False, 0)
        panel.pack_start(self.ruler_block(), False, False, 0)
        options = card("显示", "")
        self.drawing_button = Gtk.CheckButton(label="绘图")
        self.drawing_button.set_active(True)
        self.drawing_button.connect("toggled", lambda b: self.plot.set_drawing(b.get_active()))
        options.pack_start(self.drawing_button, False, False, 0)
        axis = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        axis.pack_start(Gtk.Label(label="时间轴", xalign=0), False, False, 0)
        self.time_combo = Gtk.ComboBoxText()
        self.time_combo.append("point", "采样点")
        self.time_combo.append("ms", "时间 (ms)")
        self.time_combo.set_active(0)
        self.time_combo.connect("changed", self._time_changed)
        axis.pack_start(self.time_combo, True, True, 0)
        options.pack_start(axis, False, False, 0)
        panel.pack_start(options, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(panel)
        # Same fixed column on the scope and the fault waveform, whatever the
        # window width: extra width always goes to the plot.
        scroller.set_size_request(272, -1)
        try:
            scroller.set_propagate_natural_width(False)
            scroller.set_propagate_natural_height(True)
            scroller.set_overlay_scrolling(False)
        except AttributeError:
            pass
        body.pack_start(scroller, False, False, 0)
        return body

    def build_view_toolbar(self):
        """Extra toolbar above the plot; only the live scope needs one."""
        return None

    def yzoom_block(self):
        block = card("纵轴", "上下缩放")
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        zoom_out = Gtk.Button(label="−")
        zoom_out.set_tooltip_text("缩小纵轴（Ctrl + 滚轮）")
        zoom_out.connect("clicked", lambda _b: self._zoom_y(1 / 1.25))
        self.zoom_label = Gtk.Label(label="1.0×")
        self.zoom_label.set_size_request(52, -1)
        zoom = Gtk.Button(label="+")
        zoom.set_tooltip_text("放大纵轴（Ctrl + 滚轮）")
        zoom.connect("clicked", lambda _b: self._zoom_y(1.25))
        auto = Gtk.Button(label="自动")
        auto.set_tooltip_text("恢复按数据范围自动分度")
        auto.connect("clicked", lambda _b: self._reset_y())
        line.pack_start(zoom_out, False, False, 0)
        line.pack_start(self.zoom_label, True, True, 0)
        line.pack_start(zoom, False, False, 0)
        line.pack_start(auto, False, False, 0)
        block.pack_start(line, False, False, 0)
        hint = Gtk.Label(label="Ctrl / Shift + 滚轮也可缩放纵轴", xalign=0)
        hint.get_style_context().add_class("hint")
        hint.set_line_wrap(True)
        block.pack_start(hint, False, False, 0)
        return block

    def _zoom_y(self, factor):
        """Magnify the selected channel on its own axis."""
        channel = self.plot.channel_at(self.plot.active)
        if channel is not None and not channel.digital:
            channel.zoom = max(0.05, min(50.0, channel.zoom * factor))
            self.plot.queue_draw()
            self.zoom_label.set_text("{:.2g}×".format(channel.zoom))
            return
        self.plot.zoom_y(factor)
        self.zoom_label.set_text("{:.2g}×".format(self.plot.yzoom))

    def _reset_y(self):
        channel = self.plot.channel_at(self.plot.active)
        if channel is not None and not channel.digital:
            channel.zoom = 1.0
            self.plot.queue_draw()
        self.plot.reset_y()
        self.zoom_label.set_text("1.0×")

    def default_footer(self):
        count = len(self.wave.channels)
        return "{} 个项目　选中 1 个项目　滚轮缩放时间轴 · Ctrl+滚轮缩放纵轴 · 拖动平移 · 双击复位".format(count)

    def channel_block(self, title, channels):
        block = card(title, "{} 个".format(len(channels)))
        listing = Gtk.ListBox()
        listing.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listing.get_style_context().add_class("channel-list")
        for index, channel in channels:
            row = Gtk.ListBoxRow()
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            line.set_border_width(3)
            check = Gtk.CheckButton()
            check.set_active(channel.visible)
            check.set_tooltip_text("显示此通道")
            check.connect("toggled", lambda widget, ch=channel: self._toggle(ch, widget))
            line.pack_start(check, False, False, 0)
            line.pack_start(make_swatch(channel.color), False, False, 0)
            name = Gtk.Label(label=channel.name, xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_tooltip_text(channel.name)
            line.pack_start(name, True, True, 0)
            if not self.show_values:
                gain = Gtk.Label(label=self.gain_text(channel), xalign=1)
                gain.get_style_context().add_class("hint")
                line.pack_end(gain, False, False, 0)
            else:
                value = Gtk.Label(label="—", xalign=1)
                value.get_style_context().add_class("value")
                value.set_size_request(64, -1)
                line.pack_end(value, False, False, 0)
                self.value_labels[getattr(channel, "address", id(channel))] = value
            row.add(line)
            listing.add(row)
            row.channel_index = index
        listing.connect("row-selected", self._channel_selected)
        self.channel_lists.append(listing)
        block.pack_start(listing, False, False, 0)
        return block

    @staticmethod
    def gain_text(channel):
        if channel.digital:
            return ""
        return "{:g}/div".format(channel.division())

    def _toggle(self, channel, widget):
        channel.visible = widget.get_active()
        self.plot.queue_draw()

    def _channel_selected(self, _listing, row):
        if row is not None:
            self.plot.set_active(row.channel_index)
            channel = self.plot.channel_at(row.channel_index)
            if channel is not None and not channel.digital and hasattr(self, "zoom_label"):
                self.zoom_label.set_text("{:.2g}×".format(channel.zoom))

    def ruler_block(self):
        block = card("标尺", "游标读数")
        # X1/Y1 on the left half, X2/Y2 on the right: twice the readings in the
        # same height.
        grid = Gtk.Grid(column_spacing=10, row_spacing=4)
        for row, pair in enumerate((("X1", "X2"), ("Y1", "Y2"), ("ΔX", "ΔY"))):
            for column, key in enumerate(pair):
                label = Gtk.Label(label=key, xalign=0)
                label.get_style_context().add_class("hint")
                label.set_size_request(22, -1)
                value = Gtk.Label(label="—", xalign=0)
                value.get_style_context().add_class("value")
                value.set_hexpand(True)
                grid.attach(label, column * 2, row, 1, 1)
                grid.attach(value, column * 2 + 1, row, 1, 1)
                self.ruler[key] = value
        block.pack_start(grid, False, False, 0)
        return block

    def _time_changed(self, combo):
        self.plot.time_mode = combo.get_active_id() or "point"
        self.plot.queue_draw()

    # -- interaction -----------------------------------------------------
    def update_ruler(self):
        if not self.ruler:
            return
        total = max(self.wave.points - 1, 1)
        channel = self.plot.channel_at(self.plot.active)
        x1 = self.wave.trigger or 0
        x2 = self.plot.cursor if self.plot.cursor is not None else x1

        def sample(index):
            if channel is None or not channel.samples:
                return None
            index = max(0, min(len(channel.samples) - 1, index))
            return channel.samples[index]

        y1, y2 = sample(x1), sample(x2)
        self.ruler["X1"].set_text(str(x1))
        self.ruler["X2"].set_text(str(x2))
        self.ruler["Y1"].set_text(fmt_value(y1))
        self.ruler["Y2"].set_text(fmt_value(y2))
        self.ruler["ΔX"].set_text(str(abs(x2 - x1)))
        self.ruler["ΔY"].set_text(fmt_value(None if y1 is None or y2 is None else y2 - y1))
        self.footer.set_text(self.footer_text or "{} 个通道 · 游标 {}".format(len(self.wave.channels), x2))

    def close(self):
        self.plot.cursor_listeners = []
        MdiChild.close(self)


class ChannelPickerDialog(Gtk.Dialog):
    """Pick the live points the scope should record."""

    def __init__(self, parent, sessions, existing):
        Gtk.Dialog.__init__(self, title="选择录波点", parent=parent, modal=True)
        self.set_default_size(780, 560)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("添加（Add）", Gtk.ResponseType.OK)
        self.sessions = sessions
        self.existing = set(existing)
        self.result = []
        self.entries = []

        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(12)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint = Gtk.Label(label="勾选要录波的变量；两个设备的变量都可以选。", xalign=0)
        hint.get_style_context().add_class("hint")
        head.pack_start(hint, True, True, 0)
        box.pack_start(head, False, False, 0)

        self.search = Gtk.Entry()
        self.search.set_placeholder_text("按名称、说明或地址筛选…")
        self.search.connect("changed", lambda _e: self.fill())
        box.pack_start(self.search, False, False, 0)

        self.store = Gtk.TreeStore(bool, str, str, str, str, str)
        view = Gtk.TreeView(model=self.store)
        view.set_headers_visible(True)
        toggle = Gtk.CellRendererToggle()
        toggle.set_property("xpad", 6)
        toggle.connect("toggled", self._toggled)
        column = Gtk.TreeViewColumn("", toggle, active=0)
        column.set_fixed_width(36)
        view.append_column(column)
        for index, (title, width) in enumerate((("设备", 90), ("名称", 220), ("地址", 80),
                                                ("单位", 60), ("说明", 240)), start=1):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell = Gtk.TreeViewColumn(title, renderer, text=index)
            cell.set_resizable(True)
            cell.set_fixed_width(width)
            view.append_column(cell)
        view.connect("row-activated", self._activated)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(view)
        box.pack_start(scroller, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        for session in sessions:
            label = {"afe": "网侧", "inu": "机侧"}.get(session.side, session.side)
            for item in session.definition.variables:
                self.entries.append((session, item, label))
        self.fill()
        self.show_all()

    def fill(self):
        needle = self.search.get_text().strip().lower()
        self.store.clear()
        shown = 0
        for index, (session, item, label) in enumerate(self.entries):
            name = item.get("name", "")
            hint = item.get("hint", "") or ""
            address = "0x{:04X}".format(item.get("address", 0))
            haystack = "{} {} {} {}".format(name, hint, address, label).lower()
            if needle and needle not in haystack:
                continue
            key = (session.description, item.get("address"))
            self.store.append(None, [key in self.existing, label, hint or name, address,
                                     item.get("unit", ""), name])
            shown += 1
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), shown, len(self.result or self.existing)))

    def _key_at(self, path):
        row = self.store[path]
        for session, item, _label in self.entries:
            if session.description == row[1] and "0x{:04X}".format(item.get("address", 0)) == row[3]:
                return session, item
        return None, None

    def _toggled(self, _renderer, path):
        row = self.store[path]
        row[0] = not row[0]
        selected = [self._key_at(Gtk.TreePath.new_from_string(str(i[0]))) if False else None
                    for i in ()]
        count = sum(1 for item in self.store if item[0])
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), len(self.store), max(count, len(self.existing))))

    def _activated(self, view, path, _column):
        self.store[path][0] = not self.store[path][0]

    def selected(self):
        result = []
        for row in self.store:
            if not row[0]:
                continue
            session, item = self._key_at(row.path)
            if session is not None:
                result.append((session, item))
        return result


class ChannelPickerDialog(Gtk.Dialog):
    """Pick the live points the scope should record."""

    def __init__(self, parent, sessions, existing):
        Gtk.Dialog.__init__(self, title="选择录波点", parent=parent, modal=True)
        self.set_default_size(780, 560)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("添加（Add）", Gtk.ResponseType.OK)
        self.sessions = sessions
        self.existing = set(existing)
        self.entries = []

        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(12)

        hint = Gtk.Label(label="勾选要录波的变量；网侧和机侧的变量都可以选。", xalign=0)
        hint.get_style_context().add_class("hint")
        box.pack_start(hint, False, False, 0)

        self.search = Gtk.Entry()
        self.search.set_placeholder_text("按名称、说明或地址筛选…")
        self.search.connect("changed", lambda _e: self.fill())
        box.pack_start(self.search, False, False, 0)

        self.store = Gtk.TreeStore(bool, str, str, str, str, str)
        view = Gtk.TreeView(model=self.store)
        view.set_headers_visible(True)
        toggle = Gtk.CellRendererToggle()
        toggle.set_property("xpad", 6)
        toggle.connect("toggled", self._toggled)
        column = Gtk.TreeViewColumn("", toggle, active=0)
        column.set_fixed_width(36)
        view.append_column(column)
        for index, (title, width) in enumerate((("设备", 90), ("名称", 220), ("地址", 80),
                                                ("单位", 60), ("说明", 240)), start=1):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell = Gtk.TreeViewColumn(title, renderer, text=index)
            cell.set_resizable(True)
            cell.set_fixed_width(width)
            view.append_column(cell)
        view.connect("row-activated", self._activated)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(view)
        box.pack_start(scroller, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        for session in sessions:
            label = {"afe": "网侧", "inu": "机侧"}.get(session.side, session.side)
            for item in session.definition.variables:
                self.entries.append((session, item, label))
        self.fill()
        self.show_all()

    def fill(self):
        needle = self.search.get_text().strip().lower()
        self.store.clear()
        shown = 0
        for session, item, label in self.entries:
            name = item.get("name", "")
            hint = item.get("hint", "") or ""
            address = "0x{:04X}".format(item.get("address", 0))
            haystack = "{} {} {} {}".format(name, hint, address, label).lower()
            if needle and needle not in haystack:
                continue
            key = (session.description, item.get("address"))
            self.store.append(None, [key in self.existing, label, hint or name, address,
                                     item.get("unit", ""), name])
            shown += 1
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), shown, len(self.existing)))

    def _key_at(self, path):
        # Column 1 is the side label (网侧/机侧), not the description; matching
        # on the description here silently dropped every ticked row.
        row = self.store[path]
        for session, item, label in self.entries:
            if label != row[1]:
                continue
            if "0x{:04X}".format(item.get("address", 0)) != row[3]:
                continue
            if (item.get("hint") or item.get("name")) != row[2]:
                continue
            return session, item
        return None, None

    def _toggled(self, _renderer, path):
        row = self.store[path]
        row[0] = not row[0]
        count = sum(1 for item in self.store if item[0]) + len(self.existing)
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), len(self.store), count))

    def _activated(self, _view, path, _column):
        self.store[path][0] = not self.store[path][0]

    def selected(self):
        result = []
        for row in self.store:
            if not row[0]:
                continue
            session, item = self._key_at(row.path)
            if session is not None:
                result.append((session, item))
        return result


class ScopeWindow(WaveViewer):
    """Live capture: pick points, record, and scale the vertical axis freely."""

    def __init__(self, app, gateway, description):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.length = 1200
        self.channels = []
        self.recording = True
        self.registrations = {}
        self.show_values = True
        wave = WaveData("示波器 : {}/{}".format(gateway, description), [])
        WaveViewer.__init__(self, app, "示波器 : {}/{}".format(gateway, description), wave,
                            width=960, height=600,
                            footer="点“添加通道…”选择要录波的变量。")

    # -- toolbar ---------------------------------------------------------
    def build_view_toolbar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("toolbar")
        self.state_pill = Gtk.Label(label="")
        self.state_pill.get_style_context().add_class("pill")
        bar.pack_start(self.state_pill, False, False, 2)
        self.record_button = Gtk.Button()
        self.record_button.connect("clicked", self.toggle_recording)
        bar.pack_start(self.record_button, False, False, 0)
        add = Gtk.Button(label="添加通道…")
        add.connect("clicked", lambda _b: self.pick_channels())
        bar.pack_start(add, False, False, 0)
        clear = Gtk.Button(label="清空")
        clear.connect("clicked", lambda _b: self.clear_wave())
        bar.pack_start(clear, False, False, 0)
        self.mode_label = Gtk.Label(label="", xalign=1)
        self.mode_label.get_style_context().add_class("hint")
        bar.pack_end(self.mode_label, False, False, 4)
        self.refresh_recording_ui()
        return bar

    def refresh_recording_ui(self):
        if not hasattr(self, "record_button"):
            return
        if self.recording:
            self.record_button.set_label("暂停录波")
            self.state_pill.set_text("● 录波中")
            self.state_pill.get_style_context().add_class("recording")
        else:
            self.record_button.set_label("继续录波")
            self.state_pill.set_text("已暂停")
            self.state_pill.get_style_context().remove_class("recording")
        if hasattr(self, "mode_label"):
            self.mode_label.set_text("{} 个通道 · 采样 {} ms · 保留 {} 点".format(
                len(self.wave.channels), self.cycle_ms(), self.length))

    def cycle_ms(self):
        sessions = self.picker_sessions()
        return max([session.cycle for session in sessions] or [500])

    def toggle_recording(self, *_args):
        self.recording = not self.recording
        self.refresh_recording_ui()

    def clear_wave(self, *_args):
        for channel in self.wave.channels:
            del channel.samples[:]
        self.plot.reset_view()
        self.plot.queue_draw()
        self.update_ruler()

    # -- channels --------------------------------------------------------
    def picker_sessions(self):
        result, seen = [], set()
        for device in self.app.devices:
            if device.gateway != self.gateway or device.description in seen:
                continue
            session = self.app.session_for(device)
            if session is None:
                continue
            seen.add(device.description)
            result.append(session)
        return result

    def pick_channels(self):
        sessions = self.picker_sessions()
        if not sessions:
            self.app.show_message("这个网关还没有可用的设备定义。")
            return
        existing = {(owner.description, item.get("address")) for owner, item in self.channels}
        dialog = ChannelPickerDialog(self.app, sessions, existing)
        response = dialog.run()
        picked = dialog.selected() if response == Gtk.ResponseType.OK else []
        dialog.destroy()
        for session, item in picked:
            self.add_channel(session, item)

    def add_channel(self, session, item):
        if any(existing is item for _session, existing in self.channels):
            return
        if len(self.channels) >= 8:
            self.app.show_message("示波器最多显示 8 个通道。")
            return
        self.channels.append((session, item))
        label = item.get("hint") or item["name"]
        # A signal is digital because the .dev says it is a bit, never because
        # its first samples happen to be 0/1 (转矩给定, 转速 and currents were
        # landing in the digital lanes that way).
        channel = WaveChannel(label, [],
                              CHANNEL_COLORS[len(self.wave.channels) % len(CHANNEL_COLORS)],
                              item.get("unit", ""), digital=(item.get("type") == "bit"))
        channel.address = item["address"]
        self.wave.channels.append(channel)
        self.plot.set_data(self.wave)
        self.rebuild_panel()
        self.footer_text = "{} 个通道　滚轮缩放时间轴 · Ctrl+滚轮缩放纵轴 · 拖动平移 · 双击复位".format(
            len(self.wave.channels))
        self.footer.set_text(self.footer_text)
        self.ensure(session)
        self.refresh_recording_ui()

    def rebuild_panel(self):
        # the viewer built its panel before any channel existed; rebuild it
        body = self.body.get_children()
        if not body:
            return
        old = self.body.get_children()[0]
        self.body.remove(old)
        parent = self.plot.get_parent()
        if parent is not None:
            parent.remove(self.plot)
        self.channel_lists = []
        self.ruler = {}
        self.value_labels = {}
        self.body.pack_start(self.build_body(), True, True, 0)
        self.body.show_all()

    def ensure(self, session):
        if id(session) in self.registrations:
            return
        key = "scope-{}".format(id(self))
        session.listen(key, lambda s=session: self.addresses_for(s),
                       lambda payload, error, s=session: self._values_for(s, payload, error))
        self.registrations[id(session)] = (session, key)

    def rebind(self):
        """Move existing channels onto the new Sessions after a model switch."""
        for session, key in self.registrations.values():
            try:
                session.unlisten(key)
            except Exception:
                pass
        self.registrations = {}
        moved = []
        for session, item in self.channels:
            replacement = None
            for candidate in list(self.app.sessions.values()):
                if candidate.description == session.description:
                    replacement = candidate
                    break
            if replacement is None:
                for device in self.app.devices:
                    if device.description == session.description:
                        replacement = self.app.session_for(device)
                        break
            moved.append((replacement or session, item))
        self.channels = moved
        for session, _item in moved:
            self.ensure(session)
        return False

    def addresses_for(self, session):
        return [item["address"] for owner, item in self.channels if owner is session]

    def _values_for(self, session, payload, _error):
        if not payload or self.removed or not self.recording:
            return
        for owner, item in self.channels:
            if owner is not session:
                continue
            raw = payload.get(item["address"])
            if raw is None:
                continue
            value = decode_value(raw, item, session.family)
            if value is None:
                continue
            channel = None
            for candidate in self.wave.channels:
                if getattr(candidate, "address", None) == item["address"]:
                    channel = candidate
                    break
            if channel is None:
                continue
            channel.samples.append(value)
            if len(channel.samples) > self.length:
                del channel.samples[:len(channel.samples) - self.length]
            label = self.value_labels.get(item["address"])
            if label is not None:
                label.set_text(fmt_value(value))
        self.plot.queue_draw()
        self.update_ruler()

    def close(self):
        for session, key in getattr(self, "registrations", {}).values():
            session.unlisten(key)
        self.registrations.clear()
        WaveViewer.close(self)


class FaultWindow(WaveViewer):
    """One FLT record in the recorder layout, with its manual entry."""

    def __init__(self, app, path, fault, profile_key=None, browser=None, downloaded=False):
        self.app = app
        self.path = Path(path)
        self.fault = fault
        self.browser = browser
        self.profile_key = profile_key or self.guess_profile(fault.device)
        self.entry = self.lookup()
        wave = wave_from_fault(fault, title=self.path.name)
        title = "故障记录 : " + self.path.name
        points = max((len(channel) for channel in fault.samples), default=0)
        divider = fault.sample_divider or 0
        trigger_ms = fault.trigger_index * divider / 1000.0 if divider else None
        info = [
            ("录波时间", fault.timestamp.strftime("%Y-%m-%d %H:%M:%S")),
            ("故障代码", self.code_text()),
            ("采样长度", "{} 点".format(points)),
            ("采样步长", "{:g} μs".format(divider) if divider else "—"),
            ("触发位置", "{} 点{}".format(
                fault.trigger_index,
                "（{:.1f} ms）".format(trigger_ms) if trigger_ms is not None else "")),
        ]
        WaveViewer.__init__(self, app, title, wave, info=info, width=990, height=600)
        if self.entry:
            manual = fault_codes.manual_info(self.entry.get("manual", ""))
            advice = card("故障说明", manual.get("revision", ""))
            name = Gtk.Label(xalign=0)
            name.set_markup('<b>{}</b>'.format(GLib.markup_escape_text(self.entry["name"])))
            name.set_line_wrap(True)
            advice.pack_start(name, False, False, 0)
            text = Gtk.Label(label=self.entry["advice"], xalign=0)
            text.set_line_wrap(True)
            text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            text.set_max_width_chars(26)
            text.get_style_context().add_class("hint")
            advice.pack_start(text, False, False, 0)
            self.panel_extra = advice
            body = self.body.get_children()[0]
            panel = self._panel_box()
            if panel is not None:
                if self.browser is not None:
                    back = Gtk.Button(label="← 返回故障记录")
                    back.set_tooltip_text("回到该网关的故障记录列表")
                    back.connect("clicked", lambda _b: self.back_to_browser())
                    panel.pack_start(back, False, False, 0)
                    panel.reorder_child(back, 0)
                panel.pack_start(advice, False, False, 0)
                panel.reorder_child(advice, 1)
                panel.show_all()
        self.update_ruler()

    def back_to_browser(self):
        browser = self.browser
        if browser is not None and not browser.removed:
            browser.desktop.raise_child(browser)
        self.close()

    def _panel_box(self):
        try:
            body = self.body.get_children()[0]
            scroller = body.get_children()[-1]
            child = scroller.get_child()
            if isinstance(child, Gtk.Viewport):
                child = child.get_child()
            return child
        except (IndexError, AttributeError):
            return None

    def guess_profile(self, device):
        choices = profiles_for(device)
        if not choices:
            return None
        chosen = self.app.model_choice.get(device)
        if chosen:
            for profile in choices:
                if profile.key == chosen:
                    return profile.key
        return choices[0].key

    def lookup(self):
        if self.profile_key:
            entry = fault_codes.describe(self.profile_key, "inu" if self.fault.device.startswith("inu") else "afe",
                                         self.fault.code)
            if entry:
                return entry
        side = "inu" if self.fault.device.startswith("inu") else "afe"
        return fault_codes.describe_any(side, self.fault.code)

    def code_text(self):
        text = "0x{:04X}（{}）".format(self.fault.code, self.fault.code)
        if self.entry:
            text += " " + self.entry["name"]
        return text


class ScopeFileWindow(WaveViewer):
    """A saved SCP capture."""

    def __init__(self, app, path, scope):
        self.path = Path(path)
        self.scope = scope
        wave = wave_from_scope(scope)
        WaveViewer.__init__(self, app, "波形文件 : " + self.path.name, wave,
                            info=[("设备", scope.device), ("通道", str(len(scope.channels)))],
                            width=960, height=560)
        self.update_ruler()


# ---------------------------------------------------------------- fault browser

class FaultBrowserWindow(MdiChild):
    """Card fault records over FTP: list, details, waveform."""

    def __init__(self, app, gateway, description=""):
        self.app = app
        self.host = gateway
        self.description = description or ""
        self.side = side_of(description) if description else "afe"
        self.records = []
        self.detail = None
        self.busy = False
        self.cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "observer-native" / "records"
        title = "故障记录 : {}".format(gateway)
        MdiChild.__init__(self, app.desktop, title, 980, 540)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.get_style_context().add_class("toolbar")
        host = Gtk.Label(label=gateway)
        host.get_style_context().add_class("pill")
        toolbar.pack_start(host, False, False, 4)
        self.side_buttons = []
        group = None
        for side, label in (("afe", "网侧 AFE"), ("inu", "机侧 INU")):
            button = Gtk.RadioButton.new_with_label_from_widget(group, label)
            group = group or button
            button.set_tooltip_text("读取 {}/fault 目录".format(side))
            button.set_active(side == self.side)
            button.connect("toggled", self._side_changed, side)
            toolbar.pack_start(button, False, False, 0)
            self.side_buttons.append((side, button))
        refresh = Gtk.Button(label="刷新")
        refresh.connect("clicked", lambda _b: self.load())
        toolbar.pack_end(refresh, False, False, 2)
        settings = Gtk.Button(label="FTP 设置")
        settings.connect("clicked", lambda _b: self.configure())
        toolbar.pack_end(settings, False, False, 2)
        local = Gtk.Button(label="打开本地记录")
        local.connect("clicked", lambda _b: self.app.open_fault())
        toolbar.pack_end(local, False, False, 2)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_position(520)
        self.model = Gtk.ListStore(str, str, str, object)
        self.view = Gtk.TreeView(model=self.model)
        self.view.get_style_context().add_class("fault-list")
        for index, (column, width) in enumerate((("故障时间", 160), ("故障代码", 90),
                                                 ("故障名称", 240))):
            renderer = Gtk.CellRendererText()
            # Reading the list standing at the turbine: roomier rows.
            renderer.set_property("ypad", 9)
            column_widget = Gtk.TreeViewColumn(column, renderer, text=index)
            column_widget.set_min_width(width)
            self.view.append_column(column_widget)
        self.view.connect("row-activated", lambda *_: self.open_selected())
        self.view.get_selection().connect("changed", lambda _s: self.show_detail())
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.view)
        # The scrollbar takes its own column inside the left pane instead of
        # floating over the table's right edge.
        try:
            scroller.set_overlay_scrolling(False)
        except AttributeError:
            pass
        paned.pack1(scroller, True, False)

        detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        detail.set_border_width(12)
        self.detail_box = detail
        self.detail_labels = {}
        info = card("故障信息")
        for key in ("故障时间", "故障代码", "故障名称", "参考手册"):
            row, value = field_row(key, "—", 72)
            self.detail_labels[key] = value
            info.pack_start(row, False, False, 0)
        detail.pack_start(info, False, False, 0)
        advice = card("处理建议", "")
        self.advice = Gtk.Label(label="选择左侧一条记录查看处理建议。", xalign=0)
        self.advice.set_line_wrap(True)
        self.advice.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.advice.set_max_width_chars(30)
        self.advice.set_valign(Gtk.Align.START)
        self.advice.get_style_context().add_class("hint")
        advice.pack_start(self.advice, False, False, 0)
        detail.pack_start(advice, True, True, 0)
        self.open_button = Gtk.Button(label="查看波形")
        self.open_button.set_sensitive(False)
        self.open_button.connect("clicked", lambda _b: self.open_selected())
        detail.pack_end(self.open_button, False, False, 0)
        paned.pack2(detail, True, True)
        self.paned = paned

        self.status = Gtk.Label(label="准备读取 {}".format(gateway), xalign=0)
        self.status.get_style_context().add_class("footer")
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.pack_start(toolbar, False, False, 0)
        content.pack_start(paned, True, True, 0)
        content.pack_start(self.status, False, False, 0)
        self.set_content(content)
        GLib.timeout_add(200, lambda: self.load() or False)

    # -- listing ---------------------------------------------------------
    def configure(self):
        dialog = FtpSettingsDialog(self.get_toplevel(), self.host)
        if dialog.run() == Gtk.ResponseType.OK:
            dialog.save()
            self.load()
        dialog.destroy()

    def _side_changed(self, button, side):
        if not button.get_active() or side == self.side:
            return
        self.side = side
        self.model.clear()
        self.load()

    def load(self):
        if self.busy:
            return
        self.busy = True
        self.status.set_text("正在连接 {} …".format(self.host))
        side = self.side
        settings = ftp_settings(self.host)

        def work():
            records, error = [], None
            client = FaultClient(self.host, **settings)
            try:
                records = client.list_faults(side)
            except (FaultError, OSError) as exc:
                error = str(exc)
            finally:
                client.close()
            GLib.idle_add(self._loaded, side, records, error)

        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, side, records, error):
        self.busy = False
        if self.removed or side != self.side:
            return False
        self.model.clear()
        self.records = records
        for record in records:
            entry = self.entry_for(record)
            self.model.append([record.when.strftime("%Y-%m-%d %H:%M:%S"),
                               "0x{:04X}".format(record.code),
                               entry["name"] if entry else "手册未收录",
                               record])
        if error:
            self.status.set_text(error)
            self.app.show_message(error)
        elif records:
            self.status.set_text("{} 条记录 · {}".format(len(records), self.side))
            self.view.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
        else:
            self.status.set_text("{} 目录中没有故障记录。".format(self.side))
        return False

    # -- details ---------------------------------------------------------
    def profile_key(self):
        choices = profiles_for(self.description) if self.description else []
        if not choices:
            return None
        chosen = self.app.model_choice.get(self.description)
        for profile in choices:
            if profile.key == chosen:
                return profile.key
        return choices[0].key

    def entry_for(self, record):
        key = self.profile_key()
        if key:
            entry = fault_codes.describe(key, record.side, record.code)
            if entry:
                return entry
        return fault_codes.describe_any(record.side, record.code)

    def selected_record(self):
        model, row = self.view.get_selection().get_selected()
        if row is None:
            return None
        return model[row][3]

    def show_detail(self):
        record = self.selected_record()
        self.open_button.set_sensitive(record is not None)
        if record is None:
            return
        entry = self.entry_for(record)
        self.detail_labels["故障时间"].set_text(record.when.strftime("%Y-%m-%d %H:%M:%S"))
        self.detail_labels["故障代码"].set_text("0x{:04X}（{}）".format(record.code, record.code))
        self.detail_labels["故障名称"].set_text(entry["name"] if entry else "手册未收录")
        manual = fault_codes.manual_info(entry["manual"]) if entry else {}
        self.detail_labels["参考手册"].set_text(manual.get("title", "—"))
        self.advice.set_text(entry["advice"] if entry else "三份故障排查手册中没有此故障代码，请记录文件编号后联系厂家。")

    # -- waveform --------------------------------------------------------
    def definition(self):
        session = self.app.sessions.get((self.host, self.description))
        if session is not None:
            return session.definition
        choices = profiles_for(self.description) if self.description else list(PROFILES)
        profile = None
        chosen = self.app.model_choice.get(self.description) if self.description else None
        for candidate in choices:
            if candidate.key == chosen:
                profile = candidate
        profile = profile or (choices[0] if choices else PROFILES[0])
        try:
            return load_device(device_file(self.app.root, profile, self.side))
        except (OSError, ValueError, KeyError):
            return None

    def open_selected(self):
        record = self.selected_record()
        if record is None or self.busy:
            return
        self.busy = True
        self.status.set_text("正在下载 {} …".format(record.name))
        record = record._replace(side=self.side)
        settings = ftp_settings(self.host)
        folder = self.cache / self.host / self.side
        definition = self.definition()
        profile_key = self.profile_key()

        def work():
            error, path, fault = None, None, None
            client = FaultClient(self.host, **settings)
            try:
                path = client.download(record, folder)
                fault = load_fault(path, definition)
            except (FaultError, OSError, ValueError) as exc:
                error = str(exc)
            finally:
                client.close()
            GLib.idle_add(self._opened, record, path, fault, error, profile_key)

        threading.Thread(target=work, daemon=True).start()

    def _opened(self, record, path, fault, error, profile_key):
        self.busy = False
        if self.removed:
            return False
        if error or fault is None:
            self.status.set_text(error or "波形读取失败")
            self.app.show_message(error or "波形读取失败")
            return False
        self.status.set_text("已打开 {}".format(record.name))
        window = FaultWindow(self.app, path, fault, profile_key=profile_key, browser=self, downloaded=True)
        window.device_key = (self.host, self.description)
        self.app.desktop.add_child(window)
        return False

    def close(self):
        MdiChild.close(self)


class FtpSettingsDialog(Gtk.Dialog):
    """User name, password and port of the card's FTP server."""

    def __init__(self, parent, host):
        Gtk.Dialog.__init__(self, title="FTP 设置 · {}".format(host), parent=parent)
        self.host = host
        self.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)
        self.set_default_size(400, 200)
        current = ftp_settings(host)
        box = self.get_content_area()
        box.set_border_width(12)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.user = Gtk.Entry()
        self.user.set_text(str(current.get("user", "anonymous")))
        self.password = Gtk.Entry()
        self.password.set_visibility(False)
        self.password.set_text(str(current.get("password", "")))
        self.port = Gtk.Entry()
        self.port.set_text(str(current.get("port", 21)))
        for row, (label, widget) in enumerate((("用户名", self.user),
                                               ("密码", self.password),
                                               ("端口", self.port))):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        hint = Gtk.Label(label="存储卡通常允许匿名只读访问；设置保存在本机，仅当前用户可读。",
                         xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(grid, False, False, 0)
        box.pack_start(hint, False, False, 8)
        self.show_all()

    def save(self):
        try:
            port = int(self.port.get_text() or 21)
        except ValueError:
            port = 21
        remember_ftp(self.host, self.user.get_text().strip() or "anonymous",
                     self.password.get_text(), port)


# ---------------------------------------------------------------- main window

class ObserverWindow(Gtk.ApplicationWindow):
    def __init__(self, application, root):
        Gtk.ApplicationWindow.__init__(self, application=application)
        self.set_title("Observer")
        self.set_default_size(1200, 760)
        self.set_size_request(900, 600)
        icon = ASSETS / "observer.ico"
        if icon.is_file():
            try:
                Gtk.Window.set_icon_from_file(self, str(icon))
            except GLib.Error:
                pass
        self.root = Path(root)
        self.sessions = {}
        self.devices = ()
        self.discovered = ()
        self.manual_devices = {}
        self.known_gateways = self.load_known_gateways()
        # The 二期/三期 2 MW choice has to survive a restart: an operator who
        # picked the right definition once should not have to pick it again.
        self.model_choice = dict(load_settings().get("models", {}))
        self.interface = None
        self.local_ip = None
        self.searching = False
        self.search_count = 0
        self.discovery_log = []
        self._rebuilding = False
        self.debug_key = None
        self.auto_debug = None
        self.icons = {"gateway": make_icon("gateway"), "afe": make_icon("afe"), "inu": make_icon("inu")}
        self.actions = {}
        self.selftest_dir = None
        self.selftest_dialog = None
        self.selftest_queue = []

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(page)
        page.pack_start(self.build_menu(), False, False, 0)
        workspace = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        workspace.set_position(232)
        page.pack_start(workspace, True, True, 0)
        workspace.pack1(self.build_tree(), False, False)
        self.desktop = MdiDesktop()
        workspace.pack2(self.desktop, True, True)
        page.pack_start(self.build_status(), False, False, 0)

        self.update_actions()
        self.retry_delay = 1000
        self.retry_timer = None
        # Probe at once: the gateway answers in milliseconds, the user should not
        # have to wait for a timer before the first search leaves the machine.
        GLib.timeout_add(40, self.search)
        GLib.timeout_add_seconds(8, self.auto_search)

    # -- menu scaffolding ------------------------------------------------
    def build_menu(self):
        bar = Gtk.MenuBar()
        search_menu = Gtk.Menu()
        self.search_fields = {"name": True, "address": True, "hint": True}
        for key, label in (("name", "名称（Name）"), ("address", "地址（Address）"), ("hint", "说明（Hint）")):
            entry = Gtk.CheckMenuItem(label=label)
            entry.set_active(True)
            entry.connect("toggled", lambda widget, name=key: self.search_fields.__setitem__(name, widget.get_active()))
            search_menu.append(entry)
        search_root = Gtk.MenuItem(label="搜索（Search）")
        search_root.set_submenu(search_menu)

        spec = (
            ("文件（File）", (
                ("打开（Open）", self.open_file, "<Control>o"),
                ("保存（Save）", self.save_file, "<Control>s"),
                ("-",),
                ("退出（Exit）", lambda *_: self.close(), None))),
            ("编辑（Edit）", (
                search_root,
                ("-",),
                ("全部收起（Collapse All）", lambda *_: self.tree_view.collapse_all(), None),
                ("全部展开（Expand All）", lambda *_: self.tree_view.expand_all(), None))),
            ("设备（Device）", (
                ("所有列表（All List）", lambda *_: self.open_list("all"), None),
                ("参数列表（Parameter List）", lambda *_: self.open_list("par"), None),
                ("变量列表（Variable List）", lambda *_: self.open_list("var"), None),
                ("自定义列表（Custom List）", lambda *_: self.open_list("custom"), None),
                ("-",),
                ("故障记录（Fault Record）", lambda *_: self.open_fault_browser(), None),
                ("详细信息（Information）", lambda *_: self.show_info(), None))),
            ("工具（Tools）", (
                ("调试界面（Debug）", lambda *_: self.open_debug(), None),
                ("命令帧校准…", lambda *_: self.calibrate_frames(), None),
                ("示波器（Scope）", lambda *_: self.open_scope(), None),
                ("-",),
                ("参数对比（Compare）", lambda *_: self.compare_parameters(), None),
                ("下载参数（Download）", lambda *_: self.read_only(), None),
                ("-",),
                ("校时（Adjust）", lambda *_: self.read_only(), None),
                ("网关复位（Reset）", lambda *_: self.read_only(), None))),
            ("窗口（Window）", (
                ("窗口重叠（Cascade）", lambda *_: self.desktop.cascade_windows(), None),
                ("横向平铺（Horizontal）", lambda *_: self.desktop.tile_windows(True), None),
                ("纵向平铺（Vertical）", lambda *_: self.desktop.tile_windows(False), None),
                ("全部最小化（Minimize）", lambda *_: self.desktop.minimize_all(), None),
                ("-",),
                ("只显示此设备窗口（Show Only）", lambda *_: self.show_only_current(), None))),
            ("其它（Other）", (
                ("关于（About）", lambda *_: self.show_about(), None),
                ("网络适配器（Adapter）", lambda *_: self.choose_adapter(), None),
                ("网络诊断（Diagnose）…", lambda *_: self.diagnose_network(), None),
                ("2 MW 机型对应…", lambda *_: self.choose_models(), None),
                ("FTP 设置…", lambda *_: self.configure_ftp(), None))),
        )
        for label, entries in spec:
            root_item = Gtk.MenuItem(label=label)
            menu = Gtk.Menu()
            for entry in entries:
                if isinstance(entry, Gtk.Widget):
                    menu.append(entry)
                    continue
                if entry[0] == "-":
                    menu.append(Gtk.SeparatorMenuItem())
                    continue
                title, callback = entry[0], entry[1]
                item = Gtk.MenuItem(label=title)
                item.connect("activate", callback)
                menu.append(item)
                self.actions[title] = item
            root_item.set_submenu(menu)
            bar.append(root_item)
        # Functions the port does not implement yet stay visible but greyed out,
        # so they cannot be mistaken for working commands.
        for title in ("下载参数（Download）", "校时（Adjust）", "网关复位（Reset）"):
            item = self.actions.get(title)
            if item is not None:
                item.set_sensitive(False)
                item.set_tooltip_text("当前版本暂未实现")
        return bar

    def build_tree(self):
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(228, -1)
        scroller.set_border_width(0)
        scroller.get_style_context().add_class("sidebar")
        self.tree_store = Gtk.TreeStore(GdkPixbuf.Pixbuf, str, str, str)
        self.tree_view = Gtk.TreeView(model=self.tree_store)
        self.tree_view.set_headers_visible(False)
        self.tree_view.get_style_context().add_class("sidebar")
        self.tree_view.set_tooltip_column(3)
        column = Gtk.TreeViewColumn()
        pixbuf = Gtk.CellRendererPixbuf()
        pixbuf.set_property("xpad", 2)
        text = Gtk.CellRendererText()
        text.set_property("xpad", 4)
        text.set_property("ypad", 10)
        column.set_spacing(8)
        column.pack_start(pixbuf, False)
        column.add_attribute(pixbuf, "pixbuf", 0)
        column.pack_start(text, True)
        column.add_attribute(text, "text", 1)
        self.tree_view.append_column(column)
        self.tree_view.connect("row-activated", self._tree_activated)
        self.tree_view.connect("button-press-event", self._tree_menu)
        self.tree_view.get_selection().connect("changed", self._tree_selection_changed)
        scroller.add(self.tree_view)
        return scroller

    def build_status(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("status")
        bar.set_border_width(6)
        self.status = Gtk.Label(label="就绪", xalign=0)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_right = Gtk.Label(label="", xalign=1)
        bar.pack_start(self.status, True, True, 2)
        bar.pack_end(self.status_right, False, False, 4)
        return bar

    # -- helpers ---------------------------------------------------------
    def calibrate_frames(self):
        """Command frames are per device; calibrate them from the open debug window."""
        child = None
        for candidate in reversed(self.desktop.children):
            if isinstance(candidate, DebugWindow):
                child = candidate
                break
        if child is None:
            self.show_message("先打开一个调试界面，再校准命令帧。")
            return
        devices = []
        for item in child.layout.items:
            if item["class"] in ("button", "inputbutton"):
                device = item["device"].lower()
                if device not in devices:
                    devices.append(device)
        for device in devices:
            child.open_frame_dialog(device)

    def show_message(self, text):
        if hasattr(self, "status"):
            self.status.set_text(text)

    def selected_key(self):
        model, row = self.tree_view.get_selection().get_selected()
        if row is None:
            return None
        return model[row][2]

    def selected_device(self):
        key = self.selected_key()
        if not key or not key.startswith("dev:"):
            return None
        gateway, description = key[4:].split("|", 1)
        for device in self.devices:
            if device.gateway == gateway and device.description == description:
                return device
        return None

    def selected_session(self):
        device = self.selected_device()
        if device is None:
            return None
        return self.session_for(device)

    def session_for(self, device):
        key = (device.gateway, device.description)
        session = self.sessions.get(key)
        if session is not None:
            return session
        choices = profiles_for(device.description)
        if not choices:
            self.show_message("{} 没有对应的设备定义。".format(device.description))
            return None
        profile = choices[0]
        chosen = self.model_choice.get(device.description)
        if chosen is not None:
            profile = next((item for item in choices if item.key == chosen), profile)
        session = Session(self.root, device, profile, self)
        self.sessions[key] = session
        return session

    def _tree_selection_changed(self, _selection):
        self.update_actions()
        self._auto_debug()

    def _auto_debug(self):
        """Selecting a converter opens its debug screen, as the original does."""
        if getattr(self, "_rebuilding", False):
            return None
        device = self.selected_device()
        key = (device.gateway, device.description) if device is not None else None
        if key == getattr(self, "debug_key", None):
            return None
        previous = getattr(self, "auto_debug", None)
        self.debug_key = key
        if previous is not None and not previous.removed:
            previous.close()
        self.auto_debug = None
        if key is None:
            return None
        window = self.open_debug(auto=True)
        self.auto_debug = window
        return window

    def update_actions(self):
        has_device = self.selected_device() is not None
        for title in ("所有列表（All List）", "参数列表（Parameter List）", "变量列表（Variable List）",
                      "自定义列表（Custom List）", "调试界面（Debug）", "示波器（Scope）",
                      "详细信息（Information）", "故障记录（Fault Record）"):
            item = self.actions.get(title)
            if item is not None:
                item.set_sensitive(has_device)
        device = self.selected_device()
        if device is not None:
            self.status_right.set_text("{} · {} 位 · {}".format(device.description, device.family,
                                                                (self.local_ip or "自动")))
        else:
            self.status_right.set_text("")

    # -- discovery -------------------------------------------------------
    def auto_search(self):
        if not self.searching:
            # The unicast sweep is what finds a converter that ignores broadcast,
            # but 254 datagrams every eight seconds would be rude on a plant
            # network. Sweep on the first round and then about every two minutes.
            self.search_count += 1
            self.search(sweep=self.search_count % 15 == 1)
        return True

    def retry_search(self):
        self.retry_timer = None
        if not self.searching:
            self.search()
        return False

    def search(self, *_args, sweep=True):
        if self.searching:
            return False
        self.searching = True
        self.show_message("正在搜索变频器…")
        interface, local_ip = self.interface, self.local_ip

        def work():
            trace = []
            devices, error = (), None
            try:
                with NET:
                    devices = discover_devices(timeout=2.5, trace=trace.append,
                                               interface=interface, local_ip=local_ip,
                                               targets=self.known_gateways,
                                               on_device=lambda d: GLib.idle_add(self.device_found, d),
                                               sweep=sweep)
            except (OSError, ValueError) as exc:
                error = str(exc)
            GLib.idle_add(self.search_done, devices, error, trace)

        threading.Thread(target=work, daemon=True).start()
        return False

    def device_found(self, device):
        """A converter answered: show it before the listen window has ended."""
        if device in self.discovered:
            return False
        self.discovered = self.discovered + (device,)
        self.merge_devices()
        self.rebuild_tree()
        self.show_message("发现 {} {}".format(device.gateway, device.description))
        return False

    @staticmethod
    def log_search(devices, error, trace):
        """Keep the last search in a log file; an on-site failure must be explainable."""
        try:
            from observer_ftp import SETTINGS
            path = SETTINGS.parent / "observer.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > 200000:
                path.unlink()
            lines = ["--- {} ---".format(time.strftime("%Y-%m-%d %H:%M:%S"))]
            lines.extend(trace or [])
            if error:
                lines.append("错误：{}".format(error))
            lines.append("结果：{} 个设备".format(len(devices)))
            with path.open("a", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        except OSError:
            pass

    def search_done(self, devices, error, trace):
        self.searching = False
        # Keep what earlier searches found: one missed broadcast must not make a
        # converter disappear from the tree.
        merged = list(devices)
        known = {(device.gateway, device.description) for device in merged}
        for device in self.discovered:
            if (device.gateway, device.description) not in known:
                merged.append(device)
                known.add((device.gateway, device.description))
        self.discovered = tuple(merged)
        self.log_search(devices, error, trace)
        self.discovery_log = trace[-40:]
        self.merge_devices()
        self.rebuild_tree()
        # Retry quickly while nothing has been found yet, then back off.
        if self.retry_timer:
            GLib.source_remove(self.retry_timer)
            self.retry_timer = None
        if self.devices:
            self.retry_delay = 1000
        else:
            self.retry_timer = GLib.timeout_add(self.retry_delay, self.retry_search)
            self.retry_delay = min(self.retry_delay * 2, 8000)
        if devices:
            self.remember_gateways([device.gateway for device in devices])
        if error and not self.devices:
            self.show_message(error)
        elif self.devices:
            count = len({device.gateway for device in self.devices})
            self.show_message("找到 {} 个网关、{} 个设备。".format(count, len(self.devices)))
        else:
            self.show_message("未找到变频器。可用「其它 → 网络诊断…」直接输入网关地址。")
        return False

    def merge_devices(self):
        merged = list(self.discovered)
        known = {(device.gateway, device.description) for device in merged}
        for key in sorted(self.manual_devices):
            if key not in known:
                merged.append(self.manual_devices[key])
        self.devices = tuple(merged)

    @staticmethod
    def load_known_gateways():
        """Gateways found earlier, probed by unicast so a filtered broadcast cannot hide them."""
        values = load_settings().get("gateways", [])
        result = []
        for item in values:
            if not isinstance(item, str):
                continue
            try:
                address = IPv4Address(item.strip())
            except ValueError:
                continue
            if address.is_multicast or address.is_unspecified or int(address) == 0xFFFFFFFF:
                continue
            result.append(str(address))
        return result[:8]

    def remember_gateways(self, gateways):
        known = list(self.known_gateways)
        for gateway in gateways:
            gateway = str(gateway or "")
            if not gateway:
                continue
            if gateway in known:
                known.remove(gateway)
            known.append(gateway)
        self.known_gateways = known[-8:]
        try:
            data = load_settings()
            data["gateways"] = self.known_gateways
            save_settings(data)
        except OSError:
            pass

    def add_manual_devices(self, devices):
        for device in devices:
            self.manual_devices[(device.gateway, device.description)] = device
        self.merge_devices()
        self.rebuild_tree()
        self.remember_gateways([device.gateway for device in devices])
        self.show_message("已添加 {} 个设备。".format(len(devices)))

    def rebuild_tree(self):
        previous = self.selected_key()
        self._rebuilding = True
        self.tree_store.clear()
        gateways = {}
        for device in self.devices:
            parent = gateways.get(device.gateway)
            if parent is None:
                # The original tree names a gateway by its 机位号 (the serial in
                # 详细信息), not by its IP address.
                serial = device.serial or ""
                label = serial if serial else device.gateway
                hint = "{}　{}".format(serial or "机位号未知", device.gateway)
                parent = self.tree_store.append(None, (self.icons["gateway"], label,
                                                       "gw:" + device.gateway, hint))
                gateways[device.gateway] = parent
            label = "{} {}".format("网侧" if device.description.startswith("afe_") else "机侧",
                                   device.description)
            kind = "afe" if device.description.startswith("afe_") else "inu"
            hint = "{}　{}　{}".format(device.gateway, device.description, device.serial or "")
            self.tree_store.append(parent, (self.icons[kind], label,
                                            "dev:{}|{}".format(device.gateway, device.description),
                                            hint))
        self.tree_view.expand_all()
        if previous:
            self.select_key(previous)
        self._rebuilding = False
        self._auto_debug()

    def select_key(self, key):
        def walk(model, path, _iter):
            if model[path][2] == key:
                self.tree_view.get_selection().select_path(path)
                return True
            return False
        self.tree_store.foreach(walk)

    def _tree_activated(self, _view, path, _column):
        key = self.tree_store[path][2]
        if key.startswith("dev:"):
            self.open_list("var")

    def _tree_menu(self, view, event):
        if event.button != 3:
            return False
        path = view.get_path_at_pos(int(event.x), int(event.y))
        if path:
            view.get_selection().select_path(path[0])
        menu = Gtk.Menu()
        for title, callback in (("变量列表", lambda *_: self.open_list("var")),
                                ("参数列表", lambda *_: self.open_list("par")),
                                ("所有列表", lambda *_: self.open_list("all")),
                                ("自定义列表", lambda *_: self.open_list("custom")),
                                ("-", None),
                                ("详细信息", lambda *_: self.show_info()),
                                ("只显示此设备窗口", lambda *_: self.show_only_current()),
                                ("-", None),
                                ("全部收起", lambda *_: self.tree_view.collapse_all()),
                                ("全部展开", lambda *_: self.tree_view.expand_all())):
            if title == "-":
                menu.append(Gtk.SeparatorMenuItem())
                continue
            item = Gtk.MenuItem(label=title)
            item.connect("activate", callback)
            item.set_sensitive(self.selected_device() is not None)
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    # -- windows ---------------------------------------------------------
    def open_list(self, kind):
        session = self.selected_session()
        if session is None:
            return None
        if kind == "custom":
            return CustomListWindow(self, session)
        window = ListWindow(self, session, kind)
        window.device_key = (session.gateway, session.description)
        self.desktop.add_child(window)
        return window

    def open_debug(self, auto=False):
        device = self.selected_device()
        if device is None:
            return None
        session = self.session_for(device)
        if session is None:
            return None
        folder = profile_dir(self.root, session.profile) / "debug"
        layouts = sorted(folder.glob("*.dbg"))
        if not layouts:
            if not auto:
                self.show_message("{} 没有随附调试界面。".format(session.profile.label))
            return None
        preferred = [path for path in layouts if "调试" in path.stem] or layouts
        window = DebugWindow(self, device.gateway, device.description, preferred[0])
        window.device_key = (device.gateway, device.description)
        self.desktop.add_child(window)
        self.last_debug = window
        return window

    def open_scope(self, gateway=None, description=None):
        device = self.selected_device()
        if gateway is None and device is None:
            return None
        gateway = gateway or device.gateway
        description = description or device.description
        window = ScopeWindow(self, gateway, description)
        window.device_key = (gateway, description)
        self.desktop.add_child(window)
        return window

    def open_fault_browser(self):
        """List the card's fault records over FTP for the selected gateway."""
        device = self.selected_device()
        gateway = device.gateway if device else None
        if gateway is None and self.devices:
            gateway = sorted({item.gateway for item in self.devices})[0]
        if gateway is None:
            self.show_message("请先搜索到变频器网关，再打开故障记录。")
            return None
        description = device.description if device else ""
        window = FaultBrowserWindow(self, gateway, description)
        if device is not None:
            window.device_key = (device.gateway, device.description)
        self.desktop.add_child(window)
        return window

    def configure_ftp(self):
        device = self.selected_device()
        host = device.gateway if device else (self.devices[0].gateway if self.devices else None)
        if host is None:
            self.show_message("请先搜索到变频器网关，再设置 FTP。")
            return
        dialog = FtpSettingsDialog(self, host)
        if dialog.run() == Gtk.ResponseType.OK:
            dialog.save()
            self.show_message("FTP 设置已保存 · {}".format(host))
        dialog.destroy()

    def open_fault(self):
        dialog = Gtk.FileChooserDialog(title="打开故障记录", parent=self, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "打开", Gtk.ResponseType.OK)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("故障记录(*.flt)|波形文件(*.scp)|参数列表(*.par)")
        for pattern in ("*.[fF][lL][tT]", "*.[sS][cC][pP]", "*.[pP][aA][rR]"):
            file_filter.add_pattern(pattern)
        dialog.add_filter(file_filter)
        if dialog.run() == Gtk.ResponseType.OK:
            path = Path(dialog.get_filename())
            dialog.destroy()
            self.open_path(path)
        else:
            dialog.destroy()

    def open_file(self):
        dialog = Gtk.FileChooserDialog(title="打开", parent=self, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "打开", Gtk.ResponseType.OK)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("波形文件(*.scp)|故障记录(*.flt)|参数列表(*.par)|调试文件(*.dbg)")
        for pattern in ("*.[sS][cC][pP]", "*.[fF][lL][tT]", "*.[pP][aA][rR]", "*.[dD][bB][gG]"):
            file_filter.add_pattern(pattern)
        dialog.add_filter(file_filter)
        if dialog.run() == Gtk.ResponseType.OK:
            path = Path(dialog.get_filename())
            dialog.destroy()
            self.open_path(path)
        else:
            dialog.destroy()

    def open_path(self, path):
        suffix = path.suffix.lower()
        try:
            if suffix == ".par":
                self.desktop.add_child(ParFileWindow(self, path))
            elif suffix == ".flt":
                fault = load_fault(path)
                self.desktop.add_child(FaultWindow(self, path, fault))
            elif suffix == ".scp":
                scope = load_scope(path)
                self.desktop.add_child(ScopeFileWindow(self, path, scope))
            elif suffix == ".dbg":
                device = self.selected_device()
                if device is None:
                    self.show_message("请先在左侧选择设备，再打开调试界面模板。")
                    return
                window = DebugWindow(self, device.gateway, device.description, path)
                self.desktop.add_child(window)
            else:
                self.show_message("不支持的文件类型")
        except (OSError, ValueError, GLib.Error) as exc:
            self.show_message("读取失败 · {}".format(exc))

    def save_file(self):
        window = self.find_list_window()
        if window is None:
            self.show_message("请先打开一个参数或变量列表。")
            return
        dialog = Gtk.FileChooserDialog(title="保存", parent=self, action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)
        dialog.set_current_name(window.session.description + ".par")
        if dialog.run() == Gtk.ResponseType.OK:
            path = dialog.get_filename()
            dialog.destroy()
            try:
                window.export_par(path)
                self.show_message("已保存 {}".format(Path(path).name))
            except OSError as exc:
                self.show_message("保存失败 · {}".format(exc))
        else:
            dialog.destroy()

    def find_list_window(self):
        for child in self.desktop.children:
            if isinstance(child, ListWindow) and child.kind in ("par", "all", "var"):
                return child
        return None

    def show_info(self):
        device = self.selected_device()
        if device is None:
            return
        session = self.session_for(device)
        if session is None:
            return
        dialog = InfoDialog(self, session, device)
        if self.selftest_dir:
            dialog.show_all()
            self.selftest_dialog = dialog
            return
        dialog.run()
        dialog.destroy()

    def show_only_current(self):
        device = self.selected_device()
        if device is None:
            return
        key = (device.gateway, device.description)
        for child in list(self.desktop.children):
            if getattr(child, "device_key", None) not in (None, key):
                child.close()

    def read_only(self):
        self.show_message("参数写入、校时和网关复位仍未实现（没有抓包依据）。"
                          "调试界面的命令按钮需要先粘贴一帧原版命令报文校准。")

    def compare_parameters(self):
        session = self.selected_session()
        dialog = Gtk.FileChooserDialog(title="参数对比", parent=self, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "打开", Gtk.ResponseType.OK)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("参数列表(*.par)")
        file_filter.add_pattern("*.[pP][aA][rR]")
        dialog.add_filter(file_filter)
        if dialog.run() != Gtk.ResponseType.OK:
            dialog.destroy()
            return
        path = Path(dialog.get_filename())
        dialog.destroy()
        try:
            snapshot = load_parameters(path)
        except (OSError, ValueError) as exc:
            self.show_message("读取失败 · {}".format(exc))
            return
        lines = ["参数对比 : {}".format(path.name), ""]
        if session is None:
            for item in snapshot.parameters:
                lines.append("{} = {} {}".format(item.get("name", ""), item.get("value", ""),
                                                 item.get("unit", "")))
        else:
            values = {item.get("name", ""): item.get("value", "") for item in snapshot.parameters}
            for item in session.definition.parameters:
                name = item.get("name", "")
                if name not in values:
                    lines.append("{}  仅文件中存在".format(name))
                    continue
                raw = session.values.get(item["address"])
                own = format_value(raw, item, session.family) if raw is not None else "-"
                if own != values[name]:
                    lines.append("{}: 装置 {} / 文件 {}".format(name, own, values[name]))
            if len(lines) == 2:
                lines.append("没有差异。")
        TextDialog(self, "参数对比", "\n".join(lines)).run()

    def show_about(self):
        dialog = AboutDialog(self, "V{} 移植版".format(APP_VERSION))
        if self.selftest_dir:
            dialog.show_all()
            self.selftest_dialog = dialog
            return
        dialog.run()
        dialog.destroy()

    def choose_adapter(self):
        dialog = AdapterDialog(self, (self.interface, self.local_ip))
        if dialog.run() == Gtk.ResponseType.OK:
            self.interface, self.local_ip = dialog.choice()
            self.show_message("网络适配器：{}".format(self.local_ip or self.interface or "自动"))
        dialog.destroy()
        self.search()

    def diagnose_network(self):
        dialog = DiagnoseDialog(self, self)
        if self.selftest_dir:
            dialog.show_all()
            self.selftest_dialog = dialog
            return dialog
        dialog.run()
        dialog.destroy()
        return None

    def choose_models(self):
        descriptions = sorted({device.description for device in self.devices
                               if len(profiles_for(device.description)) > 1})
        if not descriptions:
            self.show_message("当前没有需要区分的 2 MW 机型。")
            return
        # Offer the selected converter's own definition first: the afe and inu
        # sides announce separate descriptions, and picking the model for the
        # side on screen is what the operator means.
        selected = self.selected_device()
        if selected is not None and selected.description in descriptions:
            descriptions.remove(selected.description)
            descriptions.insert(0, selected.description)
        description = descriptions[0]
        choices = profiles_for(description)
        current = None
        for profile in choices:
            if profile.key == self.model_choice.get(description, choices[0].key):
                current = profile
        dialog = ModelDialog(self, description, choices, current)
        if dialog.run() == Gtk.ResponseType.OK:
            key = dialog.key()
            if self.model_choice.get(description) != key:
                self.set_model(description, key)
                self.show_message("{} 已切换为 {}".format(description, profile_label(key)))
            else:
                self.show_message("{} 仍使用 {}".format(description, profile_label(key)))
        dialog.destroy()

    def set_model(self, description, key):
        """Store the choice for both sides of the converter and rebuild views.

        afe_v2.0 and inu_v2.0 are the same physical converter; choosing 二期 or
        三期 for one side has to apply to the other, or 详细信息 and the fault
        manual keep showing the model the operator just replaced.
        """
        for name in (description, _sibling_description(description)):
            self.model_choice[name] = key
        data = load_settings()
        data["models"] = dict(self.model_choice)
        try:
            save_settings(data)
        except OSError:
            pass
        self.switch_model(description)
        self.switch_model(_sibling_description(description))

    def switch_model(self, description):
        """Rebuild every open window that reads the device after its .dev changed."""
        for (gateway, name), session in list(self.sessions.items()):
            if name == description:
                session.stopped = True
                self.sessions.pop((gateway, name), None)
        if self.selected_device() is not None:
            self.session_for(self.selected_device())
        for child in list(self.desktop.children):
            rebind = getattr(child, "rebind", None)
            if rebind is None:
                continue
            try:
                rebind()
            except (OSError, ValueError) as error:
                self.show_message("切换机型后无法重建窗口：{}".format(error))
        self.update_actions()


    # -- scripted self test ---------------------------------------------
    def selftest(self, outdir):
        self.selftest_dir = Path(outdir)
        self.selftest_dir.mkdir(parents=True, exist_ok=True)

        def queue(delay, action):
            self.selftest_queue.append((delay, action))

        queue(300, self._st_select_first)
        queue(1200, lambda: self._st_shot("01-主窗口"))
        queue(200, self._st_close_children)
        queue(300, lambda: self.open_list("var"))
        queue(1800, lambda: self._st_shot("02-变量列表"))
        queue(200, self._st_close_children)
        queue(300, self.open_debug)
        queue(2200, lambda: self._st_shot("03-调试界面"))
        queue(300, self._st_schematic)
        queue(1500, lambda: self._st_shot("04-调试界面-原图"))
        queue(200, self._st_close_children)
        queue(300, self._st_open_scope)
        queue(3200, lambda: self._st_shot("05-示波器"))
        queue(200, self._st_close_children)
        queue(300, self._st_fault_browser)
        queue(3000, lambda: self._st_shot("06-故障记录"))
        queue(300, self._st_open_record)
        queue(3200, lambda: self._st_shot("07-故障波形"))
        queue(300, self._st_close_children)
        queue(300, self._st_open_scp)
        queue(1500, lambda: self._st_shot("08-波形文件"))
        queue(300, self._st_close_children)
        queue(300, lambda: self.open_list("par"))
        queue(1600, lambda: self._st_shot("09-参数列表"))
        queue(300, self._st_close_children)
        queue(300, lambda: self.open_list("custom"))
        queue(1200, lambda: self._st_shot("10-自定义列表"))
        queue(300, self.show_about)
        queue(900, lambda: self._st_shot("11-关于", dialog=True))
        queue(900, self.show_info)
        queue(900, lambda: self._st_shot("12-详细信息", dialog=True))
        queue(900, self._st_adapter)
        queue(900, lambda: self._st_shot("13-网络适配器", dialog=True))
        queue(700, self._st_diagnose)
        queue(4200, lambda: self._st_shot("14-网络诊断", dialog=True))
        queue(800, self._st_quit)
        self._st_next()

    def _st_next(self):
        if not self.selftest_queue:
            return False
        delay, action = self.selftest_queue.pop(0)
        GLib.timeout_add(delay, lambda: self._st_run(action))
        return False

    def _st_run(self, action):
        try:
            action()
        except Exception as exc:  # keep the self test going
            print("selftest step failed:", exc, flush=True)
        self._st_next()
        return False

    def _st_select_first(self):
        if len(self.tree_store) == 0:
            print("selftest: no device discovered", flush=True)
            return
        self.tree_view.get_selection().select_path(Gtk.TreePath.new_from_string("0:0"))
        self.update_actions()

    def _st_shot(self, name, dialog=False):
        if dialog:
            window = Gdk.get_default_root_window()
        else:
            window = self.get_window()
        if window is None:
            return
        width, height = window.get_width(), window.get_height()
        pixbuf = Gdk.pixbuf_get_from_window(window, 0, 0, width, height)
        if pixbuf is not None:
            path = self.selftest_dir / (name + ".png")
            pixbuf.savev(str(path), "png", [], [])
            print("selftest shot", path, flush=True)
        if dialog:
            GLib.timeout_add(400, self._st_close_dialog)

    def _st_adapter(self):
        dialog = AdapterDialog(self, (self.interface, self.local_ip))
        dialog.show_all()
        self.selftest_dialog = dialog

    def _st_diagnose(self):
        dialog = DiagnoseDialog(self, self)
        for device in self.discovered:
            dialog.target.set_text(device.gateway)
            break
        dialog.show_all()
        self.selftest_dialog = dialog
        dialog.start()

    def _st_close_dialog(self):
        if self.selftest_dialog is not None:
            self.selftest_dialog.destroy()
            self.selftest_dialog = None
        return False

    def _st_close_children(self):
        for child in list(self.desktop.children):
            child.close()

    def _st_schematic(self):
        window = getattr(self, "last_debug", None)
        if window is None:
            return
        for name, button in window.view_buttons:
            if name == "schematic":
                button.set_active(True)

    def _st_open_scp(self):
        path = next(Path(self.root).rglob("*.scp"), None)
        if path is not None:
            self.open_path(path)

    def _st_fault_browser(self):
        self.selftest_browser = self.open_fault_browser()

    def _st_open_record(self):
        browser = getattr(self, "selftest_browser", None)
        if browser is None:
            return
        browser.view.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
        browser.open_selected()

    def _st_open_scope(self):
        session = self.selected_session()
        if session is None:
            return
        scope = self.open_scope(session.gateway, session.description)
        if scope is None:
            return
        added = 0
        for item in session.definition.variables:
            if added >= 3:
                break
            if item.get("type") == "float" and item.get("unit") and item.get("hint"):
                scope.add_channel(session, item)
                added += 1

    def _st_quit(self):
        Gtk.main_quit() if not self.get_application() else self.get_application().quit()


class CustomListWindow(MdiChild):
    def __init__(self, app, session):
        self.app = app
        self.session = session
        self.target = []
        MdiChild.__init__(self, app.desktop, "自定义列表 : {}/{}".format(session.gateway, session.description),
                          820, 500)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(4)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add = Gtk.Button(label="添加所选 >>")
        add.connect("clicked", lambda _b: self.move_selected(self.source, self.target))
        remove = Gtk.Button(label="<< 移除所选")
        remove.connect("clicked", lambda _b: self.move_selected(self.target, self.source))
        show = Gtk.Button(label="显示")
        show.connect("clicked", lambda _b: self.show_list())
        buttons.pack_start(add, False, False, 0)
        buttons.pack_start(remove, False, False, 0)
        buttons.pack_end(show, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        panes = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.source = ItemGrid()
        self.source.family = session.family
        self.source.fill(session.definition.variables)
        target_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.target_grid = ItemGrid()
        self.target_grid.family = session.family
        target_box.pack_start(Gtk.Label(label="自定义列表", xalign=0), False, False, 2)
        target_box.pack_start(self.target_grid, True, True, 0)
        source_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        source_box.pack_start(Gtk.Label(label="原始列表", xalign=0), False, False, 2)
        source_box.pack_start(self.source, True, True, 0)
        panes.pack1(source_box, True, True)
        panes.pack2(target_box, True, True)
        box.pack_start(panes, True, True, 0)
        self.set_content(box)

    def move_selected(self, source, target):
        item = source.selected_item()
        if item is None or item in target:
            return
        target.append(item)
        if target is self.target:
            self.target_grid.fill(self.target)

    def show_list(self):
        if not self.target:
            return
        window = ListWindow(self.app, self.session, "custom", items=list(self.target))
        self.app.desktop.add_child(window)


def run(root, selftest=None):
    application = Gtk.Application(application_id="cn.longyuan.observer")

    def activate(app):
        provider = Gtk.CssProvider()
        provider.load_from_data(STYLES)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        window = ObserverWindow(app, root)
        window.show_all()
        splash = make_splash()
        if splash is not None:
            splash.show_all()
            GLib.timeout_add(1500, splash.destroy)
        window.present()
        if selftest:
            GLib.timeout_add(3500, lambda: window.selftest(selftest) or False)

    application.connect("activate", activate)
    return application.run([])


def make_splash():
    path = ASSETS / "welcome.jpg"
    if not path.is_file():
        return None
    window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.set_decorated(False)
    window.set_position(Gtk.WindowPosition.CENTER)
    image = Gtk.Image.new_from_file(str(path))
    window.add(image)
    return window


if __name__ == "__main__":
    import sys
    sys.exit(run(Path(__file__).resolve().parent))
