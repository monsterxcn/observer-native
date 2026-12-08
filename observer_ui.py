"""GTK port of the Longyuan Observer desktop application.

The window layout, menu wording and the debug template rendering follow the
original Borland C++ Builder program; the form definitions and string literals
were recovered from the shipped EXE.
"""

from ipaddress import IPv4Address
import cairo
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import random
import threading
import time
from urllib.parse import quote

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from observer_data import (load_debug, load_device, load_fault, load_parameters,  # noqa: E402
                           load_scope, write_scope)
import fault_codes  # noqa: E402
import observer_log  # noqa: E402
from observer_ftp import (FaultClient, FaultError, ftp_settings, load_settings,  # noqa: E402
                          recording_dir, remember_ftp, remember_recording_dir,
                          save_settings)
from observer_link import (NET, SYSTEM_CLOCK, SYSTEM_GATEWAY_RESET, clock_words, diagnose_network,
                           discover_devices, gateway_clock, list_discovery_interfaces,
                           parse_clock, read_variables, write_request, write_variables)
from observer_scope import (announced_section, capture_block, live_section,
                            load_config as load_scope_config, sd_section)  # noqa: E402
from observer_wave import (CHANNEL_COLORS, WaveChannel, WaveData, WavePlot,  # noqa: E402
                           fmt_value, wave_from_fault, wave_from_scope)
from profiles import PROFILES, device_file, profile_dir, profiles_for, side_of  # noqa: E402

APP_NAME = "Observer"
APP_VERSION = "1.8.8"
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
/* The body paints the rounded frame. Every pane inside it is transparent, so
   the bottom corners stay round instead of being squared off by the last
   treeview, scroller or footer strip. */
.mdi-body box, .mdi-body paned, .mdi-body stack, .mdi-body viewport,
.mdi-body scrolledwindow, .mdi-body treeview.view, .mdi-body frame,
.mdi-body grid { background-color: transparent; }
.mdi-body .card, .mdi-body .pill, .mdi-body .mdi-close { background-color: @surface; }
.mdi-body .pill { background-color: @accent-soft; }
/* A footer label paints its own rectangle, which squared off the body's
   rounded bottom corners on the recorder and fault windows. */
.mdi-body .footer { background-color: transparent; }
/* A splitter is a hairline, not a painted grey column between the panes. */
paned > separator { background-color: @hairline; min-width: 1px; min-height: 1px;
  box-shadow: none; }
paned { background-color: @surface; }
/* Only the window the operator is working in carries the strong caption; the
   rest stay regular weight, the way Windows' MDI children behave. */
.mdi-title label { color: @ink-soft; font-weight: 400; font-size: 13px; }
.mdi-title-active label { color: @ink; font-weight: 600; }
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
combobox { border-radius: 8px; }
/* The theme squares the left corners of a combo when it sits next to a label;
   spell all four out. */
combobox button { border-radius: 8px 8px 8px 8px; padding: 5px 10px; }
checkbutton { padding: 2px 0; }
/* One scrollbar everywhere: a thin handle on the pane it belongs to. A painted
   trough turned into a grey column that ate the neighbouring pane's space. */
scrollbar { background-color: transparent; border: none; }
scrollbar trough { background-color: transparent; border: none; box-shadow: none; }
scrollbar slider { background-color: #ceced5; border-radius: 999px;
  margin: 2px 3px; }
/* Orientation matters: the old shared min-height made every horizontal
   scrollbar 24 px tall. */
scrollbar.vertical slider { min-width: 6px; min-height: 24px; }
scrollbar.horizontal slider { min-height: 6px; min-width: 24px; margin: 3px 2px; }
scrollbar slider:hover { background-color: #a9a9b2; }
scrollbar slider:active { background-color: #8e8e98; }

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
/* The theme turns selected labels white; on the pale blue selection that made
   the channel name disappear. Keep the selected row in ink. */
.channel-list row:selected label { color: @ink; }
.channel-list row:selected .hint { color: #3d6db5; }
.channel-list row:selected .value { color: #0b4fb3; }

/* Tool dialogs: one white page, the same as the MDI windows. */
.tool-dialog { background-color: @surface; }
.tool-dialog box { background-color: transparent; }
.adapter-list row { border-radius: 8px; }
.adapter-list row:selected { background-color: @accent-soft; }
.adapter-list row:selected label { color: #0b4fb3; }
.adapter-list row:hover { background-color: #f5f5f7; }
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


def window_title(kind, serial, gateway, description=None):
    """'调试界面 : XZ28 10.1.50.65/afe_v3.15'.

    The 机位号 (the serial the gateway announces, XZ28 on the turbine) goes in
    front of the IP: on site the operator knows the machine by its position,
    not by the address the gateway happened to get.
    """
    prefix = "{} ".format(serial) if serial else ""
    if description:
        return "{} : {}{}/{}".format(kind, prefix, gateway, description)
    return "{} : {}{}".format(kind, prefix, gateway)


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


def gpu_text():
    """The DRM driver and PCI id of the first card, for a bug report."""
    try:
        for path in sorted(Path("/sys/class/drm").glob("card*/device/uevent")):
            fields = {}
            for line in path.read_text(errors="replace").splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    fields[key] = value
            driver = fields.get("DRIVER", "")
            ident = fields.get("PCI_ID", "")
            if driver or ident:
                return "{} {}".format(driver, ident).strip()
    except OSError:
        pass
    return "—"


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
        # A frame with its own GdkWindow, shaped to a rounded rectangle. The
        # top corners used to be CSS-rounded while the bottom two were two
        # 13-pixel mask squares painted in the desktop colour; over the Kylin
        # wallpaper those squares read as grey blocks. Shaping clips every
        # child, so all four corners are smooth and nothing is painted over
        # the wallpaper.
        self.frame = Gtk.EventBox()
        self.frame.set_visible_window(False)
        self.frame.add(self.overlay)
        self.pack_start(self.frame, True, True, 0)
        self.frame.connect("realize", lambda _w: self._apply_shape())
        self.connect("size-allocate", lambda *_args: self._apply_shape())
        self._build_edges()

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._focus)
        # Every child used to paint itself active as soon as it was realized,
        # which left several bold captions in the desktop at once.
        self.connect("realize", lambda _w: self._style(self.desktop.active is self))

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

    def _apply_shape(self):
        """Clip the frame and every child window to one rounded rectangle.

        Shaping the frame window is what rounds the bottom corners without
        painting masks over the wallpaper: every view inside draws into that
        window, so one cairo region clips them all.

        The 调试界面 was the exception. Its left column is a GtkScrolledWindow
        (the drawn circuit), and a scrolled window owns a GdkWindow of its
        own; on the Kylin desktop the parent's shape did not reach that child
        window, so it painted a square corner over the body's bottom-left
        radius while the other windows looked right. Shaping each child window
        with the same region, translated into its own coordinates, closes that
        gap for every page.
        """
        window = self.frame.get_window() if hasattr(self, "frame") else None
        if window is None:
            return
        width = self.frame.get_allocated_width()
        height = self.frame.get_allocated_height()
        if width <= 24 or height <= 24:
            return
        surface = cairo.ImageSurface(cairo.FORMAT_A1, width, height)
        context = cairo.Context(surface)
        radius = 12.0
        context.new_path()
        context.arc(radius, radius, radius, math.pi, 1.5 * math.pi)
        context.arc(width - radius, radius, radius, 1.5 * math.pi, 2 * math.pi)
        context.arc(width - radius, height - radius, radius, 0, 0.5 * math.pi)
        context.arc(radius, height - radius, radius, 0.5 * math.pi, math.pi)
        context.close_path()
        context.fill()
        region = Gdk.cairo_region_create_from_surface(surface)
        window.shape_combine_region(region, 0, 0)
        try:
            okay, frame_x, frame_y = window.get_origin()
        except (TypeError, ValueError):
            return
        if not okay:
            return
        for widget in self._windowed_widgets(self.frame):
            child = widget.get_window()
            if child is None or child is window:
                continue
            try:
                okay, child_x, child_y = child.get_origin()
            except (TypeError, ValueError):
                continue
            if not okay:
                continue
            child.shape_combine_region(region, frame_x - child_x, frame_y - child_y)

    @staticmethod
    def _windowed_widgets(widget):
        """Every descendant that owns a GdkWindow (scrolled views do)."""
        stack = list(widget.get_children())
        while stack:
            child = stack.pop()
            try:
                has_window = child.get_has_window()
            except AttributeError:
                has_window = False
            if has_window and child.get_window() is not None:
                yield child
            if isinstance(child, Gtk.Container):
                stack.extend(child.get_children())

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
        self._last_error = None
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
            # Log a read failure when it starts (or changes), not every 500 ms:
            # an unplugged gateway would otherwise fill the whole log file.
            if error != self._last_error:
                self._last_error = error
                if error:
                    observer_log.warning("读取 {} 失败 · {}".format(
                        self.description, error), tag="link")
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

# 关于, 详细信息, 网络适配器和网络诊断 share one page size: the operator moves
# between them while standing at the cabinet and they should not jump around.
DIALOG_SIZE = (700, 520)


class PageFrame(Gtk.Box):
    """Header, page and footer, the same shape as the MDI windows.

    Before this the four tool dialogs each had their own padding, background
    and title treatment, and looked like four different programs next to the
    debug and recorder screens.
    """

    def __init__(self, title, subtitle="", icon=None, pill=""):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, spacing=0)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        head.set_border_width(18)
        # No leading icon: the system title bar already identifies the window,
        # and a 40-pixel glyph beside every heading read as decoration.
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        name = Gtk.Label(xalign=0)
        name.set_markup("<span size='large' weight='bold'>{}</span>".format(
            GLib.markup_escape_text(title)))
        titles.pack_start(name, False, False, 0)
        if subtitle:
            note = Gtk.Label(label=subtitle, xalign=0)
            note.get_style_context().add_class("hint")
            note.set_line_wrap(True)
            titles.pack_start(note, False, False, 0)
        head.pack_start(titles, True, True, 0)
        if pill:
            label = Gtk.Label(label=pill)
            label.get_style_context().add_class("pill")
            label.set_valign(Gtk.Align.START)
            head.pack_end(label, False, False, 0)
        self.pack_start(head, False, False, 0)
        self.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.body.set_border_width(18)
        self.pack_start(self.body, True, True, 0)

        self.footer = Gtk.Label(xalign=0)
        self.footer.get_style_context().add_class("footer")
        self.footer.set_line_wrap(True)
        self.pack_start(self.footer, False, False, 0)

    def add(self, widget, expand=False):
        self.body.pack_start(widget, expand, expand, 0)

    def note(self, text):
        self.footer.set_text(text or "")


def page_dialog(dialog):
    """Put one PageFrame in a dialog and give it the shared size."""
    dialog.set_default_size(*DIALOG_SIZE)
    dialog.get_style_context().add_class("tool-dialog")
    page = PageFrame(*dialog.page_spec)
    dialog.get_content_area().pack_start(page, True, True, 0)
    return page


class AdapterDialog(Gtk.Dialog):
    def __init__(self, parent, current):
        Gtk.Dialog.__init__(self, title="网络适配器选择", parent=parent, modal=True)
        self.page_spec = ("网络适配器",
                          "选择搜索变频器时使用的网卡；一台机器有多个网段时按地址分别列出。",
                          "gateway")
        self.options = {"auto": (None, None)}
        self.list = Gtk.ListBox()
        self.list.get_style_context().add_class("adapter-list")
        self.list.set_activate_on_single_click(False)
        self.list.set_tooltip_text("单击选择网卡，双击立即使用所选网卡重新搜索")
        self.list.connect("row-activated", lambda *_: self.response(Gtk.ResponseType.OK))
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
            label.set_margin_start(10)
            label.set_margin_end(10)
            label.set_margin_top(7)
            label.set_margin_bottom(7)
            row.add(label)
            row.key = key
            self.list.add(row)
            if key == selected:
                self.list.select_row(row)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.list)
        scroller.get_style_context().add_class("card")
        scroller.set_size_request(-1, 320)
        page = page_dialog(self)
        page.add(scroller, True)
        page.note("确认后立即用所选网卡重新搜索一次。")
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
        self.page_spec = ("网络诊断",
                          "逐条列出每个发往地址与收到的报文；广播搜索没有结果时可填网关地址单播探测。",
                          "gateway")
        page = page_dialog(self)

        controls = card("探测目标", "留空则广播，并扫描本机各网段")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(Gtk.Label(label="网关地址", xalign=0), False, False, 0)
        self.target = Gtk.Entry()
        self.target.set_placeholder_text("可留空；已知时填入，例如 10.1.51.154")
        self.target.set_width_chars(22)
        self.target.connect("activate", lambda *_: self.start())
        top.pack_start(self.target, True, True, 0)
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
        controls.pack_start(top, False, False, 0)
        page.add(controls)

        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.view.set_left_margin(10)
        self.view.set_right_margin(10)
        self.view.set_top_margin(8)
        self.view.set_bottom_margin(8)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.view)
        scroller.get_style_context().add_class("card")
        page.add(scroller, True)

        note = firewall_note()
        page.note(note or "诊断只读：发送搜索报文并显示回包，不会向变频器写入任何设置。")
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


def dedupe_devices(*groups):
    """Devices from several discovery rounds, one row per gateway and side.

    A gateway answers both the broadcast and the unicast probe, so one round
    can carry the same (gateway, description) twice. Keeping both is what made
    the tree show two 网侧 rows under one gateway until a later search happened
    to deliver only one.
    """
    merged, seen = [], set()
    for group in groups:
        for device in group or ():
            key = (device.gateway, device.description)
            if key in seen:
                continue
            seen.add(key)
            merged.append(device)
    return merged


def info_rows(title, rows, labels=None):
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
        # Without a floor on the width a wrapping label reports a one-character
        # minimum, and GTK asks the dialog for the height at that width — which
        # stretched 关于 and 详细信息 to nearly the screen height.
        text.set_size_request(180, -1)
        grid.attach(label, 0, index, 1, 1)
        grid.attach(text, 1, index, 1, 1)
        if labels is not None:
            labels[key] = text
    box.pack_start(grid, False, False, 0)
    return box


class AboutDialog(Gtk.Dialog):
    """About window, rebuilt in the program's own visual language."""

    def __init__(self, parent, version):
        Gtk.Dialog.__init__(self, title="关于", parent=parent, modal=True)
        self.page_spec = (APP_NAME, "龙源变频器调试程序 · 银河麒麟原生版", "gateway", version)
        page = page_dialog(self)
        columns = Gtk.Grid(column_spacing=14, row_spacing=14)
        columns.set_column_homogeneous(True)
        columns.set_valign(Gtk.Align.START)
        columns.attach(info_rows("发布信息", (
            ("版 权", "国电龙源电气有限公司"),
            ("作 者", "苏哲侃"),
            ("移 植", "Observer 原生移植（GTK3 / PyGObject）"),
            ("平 台", "银河麒麟 V10 桌面（x86_64）"),
        )), 0, 0, 1, 1)
        columns.attach(info_rows("诊断信息", (
            ("程序版本", version),
            ("GTK", "{}.{}.{}".format(Gtk.get_major_version(), Gtk.get_minor_version(),
                                      Gtk.get_micro_version())),
            ("主 机", GLib.get_host_name()),
            ("显 卡", gpu_text()),
        )), 1, 0, 1, 1)
        page.add(columns)
        text = Gtk.Label(xalign=0)
        text.set_markup("按原版 Observer 的报文格式与界面布局重写；参数与变量只读，"
                        "写入、校时和网关复位仍由原版程序完成。")
        text.get_style_context().add_class("card-note")
        text.set_line_wrap(True)
        page.add(text)
        page.note("版本号与设备定义随安装包发布；现场问题请附网络诊断报告与以上诊断信息。")
        self.show_all()


class InfoDialog(Gtk.Dialog):
    """Device information: the fields the original lists, and the gateway clock."""

    # The gateway announces its own clock in tag 9 (see gateway_clock); the
    # drive's vRTC_* variables are not maintained on the 3.x cards and the
    # system words at 0x0010-0x0012 answer zero there.
    VERSION_NAMES = ("VarSymSoftVer", "SymSoftVer")

    def __init__(self, parent, session, device):
        Gtk.Dialog.__init__(self, title="详细信息", parent=parent, modal=True)
        self.session = session
        self.device = device
        self._stopped = False
        self._reading = False
        self._ticks = 0
        self._last_clock = None
        self._version = None
        side = "AFE 网侧" if session.side == "afe" else "INU 机侧"
        self.page_spec = (session.description,
                          "{} · 网关 {} · 序列号 {}".format(side, session.gateway,
                                                          device.serial or "—"),
                          session.side, session.profile.release)
        page = page_dialog(self)

        # The clock is the gateway's own, taken from announcement tag 9 (see
        # observer_link.gateway_clock): the drive's vRTC_* variables are not
        # maintained on the 3.x cards, which is where the nonsense
        # "2020-02-133 04:85:85" came from. The DSP version still comes from
        # the variable the .dev names.
        status = self.read_status()
        root = getattr(parent, "root", Path("software"))
        # Three sources, each logged before one is chosen. The announcement is
        # the card's own runtime layout and the original prints exactly these
        # numbers (数字数据地址 0x78E0 on one unit, 启动地址 0xB807 on 3.x);
        # the card's config.ini and the shipped copy are fallbacks only.
        announced = announced_section(device)
        if announced is not None:
            observer_log.info("详细信息 {} · 设备公告 · {}".format(
                session.description,
                ", ".join("{}={}".format(key, value)
                          for key, value in sorted(announced.items()))), tag="info")
        else:
            observer_log.warning("详细信息 {} · 设备公告没有示波器配置".format(
                session.description), tag="info")
        shipped, shipped_source = sd_section(root, session.profile, session.side)
        observer_log.info("详细信息 {} · 随包 config.ini 来源 {} · 原始 {}".format(
            session.description, shipped_source or "未找到",
            ", ".join("{}={}".format(key, value)
                      for key, value in sorted((shipped or {}).items()))), tag="info")
        try:
            live, live_source = live_section(session.gateway, session.side, timeout=2.0)
        except Exception as exc:  # never block the page on a card hiccup
            observer_log.warning("在线读取 config.ini 失败 · {}".format(exc), tag="info")
            live, live_source = None, None
        if live:
            observer_log.info("详细信息 {} · SD 卡 {} · {}".format(
                session.description, live_source,
                ", ".join("{}={}".format(key, value)
                          for key, value in sorted(live.items()))), tag="info")
        if announced is not None:
            section, source = announced, "设备公告（网关报文）"
        elif live:
            section, source = live, live_source
        else:
            section, source = shipped, shipped_source
        self.section = dict(section or {})
        self.section_source = source or "未找到示波器配置"
        observer_log.info("详细信息 {} · 实际采用 {}".format(
            session.description, self.section_source), tag="info")

        labels = {}
        top = Gtk.Grid(column_spacing=14, row_spacing=14)
        top.set_column_homogeneous(True)
        top.set_valign(Gtk.Align.START)
        top.attach(info_rows("设备信息", (
            ("设备名称", session.description),
            # The original prints the gateway's own hint here (BZ01, XZ27),
            # which is announcement tag 6 — the same string the sidebar calls
            # 序列号 — not the model description.
            ("设备说明", device.serial or "—"),
            ("网关版本", device.firmware or "—"),
            ("DSP版本", status["version"] or "—"),
            ("设备时钟", status["clock"] or "读取中…"),
        ), labels), 0, 0, 1, 1)
        top.attach(info_rows("定义信息", (
            ("引用文件", str(session.path)),
            ("ID号", str(device.device_id)),
            ("参数个数", str(len(session.definition.parameters))),
            ("变量个数", str(len(session.definition.variables))),
        ), labels), 1, 0, 1, 1)
        page.add(top)
        self.set_default_size(980, 640)

        # The original lists one row per channel register and per data block
        # (模拟通道地址0 / 模拟数据地址0 …), not one summed row: its 详细信息
        # showed 模拟数据地址0..5 = 0x2000 0x2400 0x2800 0x2C00 0x3000 0x3400.
        analog_rows = [("模拟通道个数", self._section_count(self.section, "achlcount"))]
        analog_count = self._section_int(self.section, "achlcount") or 0
        for index in range(min(analog_count, 32)):
            analog_rows.append(("模拟通道地址{}".format(index),
                                self._section_hex(self.section,
                                                  "achlbaseaddr{}".format(index))))
        for index in range(min(analog_count, 32)):
            analog_rows.append(("模拟数据地址{}".format(index),
                                self._section_hex(self.section,
                                                  "adatabaseaddr{}".format(index))))
        digital_rows = [("数字通道个数", self._section_count(self.section, "dchlcount"))]
        digital_count = self._section_int(self.section, "dchlcount") or 0
        for index in range(min(digital_count, 32)):
            digital_rows.append(("数字通道地址{}".format(index),
                                 self._section_hex(self.section,
                                                   "dchlbaseaddr{}".format(index))))
        for index in range(min(digital_count, 32)):
            digital_rows.append(("数字比特地址{}".format(index),
                                 self._section_hex(self.section,
                                                   "dbitbaseaddr{}".format(index))))
        digital_rows.append(("数字数据地址", self._section_hex(self.section, "ddatabaseaddr")))
        bottom = Gtk.Grid(column_spacing=14, row_spacing=14)
        bottom.set_column_homogeneous(True)
        bottom.set_valign(Gtk.Align.START)
        bottom.attach(info_rows("模拟信号", tuple(analog_rows), labels), 0, 0, 1, 1)
        bottom.attach(info_rows("数字信号", tuple(digital_rows), labels), 1, 0, 1, 1)
        bottom.attach(info_rows("采样地址", (
            ("采样长度地址", self._section_hex(self.section, "samplelenaddr")),
            ("采样分频地址", self._section_hex(self.section, "sampledivaddr")),
            ("触发通道地址", self._section_hex(self.section, "trigidxaddr")),
            ("触发位置地址", self._section_hex(self.section, "trigposaddr")),
            ("触发值地址", self._section_hex(self.section, "trigvaladdr", "0x0000")),
            ("运行模式地址", self._section_hex(self.section, "runmodeaddr")),
            ("启动地址", self._section_hex(self.section, "startaddr")),
            ("就绪地址", self._section_hex(self.section, "readyaddr")),
        ), labels), 2, 0, 1, 1)
        page.add(bottom)
        self.field_labels = labels
        for name, label in labels.items():
            observer_log.info("详细信息 {} · {} = {}".format(
                session.description, name, label.get_text()), tag="info")
        page.note("示波器地址取自主控器公告报文（来源：{}），与 SD 卡 [{}_scope] 的键名一致；"
                  "公告缺失才回退到卡上的 config.ini 和随包副本。设备时钟、网关版本与 DSP 版本"
                  "同样取自公告报文。".format(self.section_source, session.side))
        self.version_label = labels.get("DSP版本")
        self.clock_label = labels.get("设备时钟")
        self.connect("destroy", self._stop_refresh)
        self.show_all()
        GLib.timeout_add(1000, self._tick)

    # -- refresh ---------------------------------------------------------
    def _stop_refresh(self, *_args):
        self._stopped = True

    def _tick(self):
        if self._stopped:
            return False
        if not self._reading:
            self._reading = True
            self._ticks += 1
            # The version does not change; read it at once and then rarely.
            want_version = self._version is None or self._ticks % 15 == 0
            threading.Thread(target=self._read_worker, args=(want_version,),
                             daemon=True).start()
        return True

    def _read_worker(self, want_version=False):
        result = {"clock": None, "version": None}
        try:
            with NET:
                parts = gateway_clock(self.session.gateway, self.session.description,
                                      self.device, timeout=0.8)
            if parts:
                result["clock"] = self.format_parts(parts)
        except (OSError, ValueError) as exc:
            observer_log.warning("读取设备时钟失败 · {}".format(exc), tag="info")
        if want_version:
            result["version"] = self.read_version()
        GLib.idle_add(self._show_status, result)

    def _show_status(self, status):
        self._reading = False
        if self._stopped:
            return False
        clock = status.get("clock")
        if self.clock_label is not None:
            if clock is not None:
                self.clock_label.set_text(clock)
                self._last_clock = clock
            elif self._last_clock is None:
                self.clock_label.set_text("设备未应答")
        version = status.get("version")
        if version is not None and self.version_label is not None:
            self.version_label.set_text(version)
            self._version = version
        return False

    def version_item(self):
        for name in self.VERSION_NAMES:
            found = self.session.item_for(name)
            if found is not None:
                return found
        return None

    def read_version(self):
        """DSP版本: announcement tag 512, with the .dev word logged beside it.

        The original does not show SymSoftVer — on the comparison screenshots
        it printed 0 for BZ01/BZ12/XZ27 while that variable held 408 / 57. The
        announcement carries one version word and every captured unit sent 0,
        so the announcement is the source; the .dev value is still read and
        logged so a disagreement can be diagnosed from the field log.
        """
        item = self.version_item()
        dev_value = None
        if item is not None:
            try:
                with NET:
                    payload, _family = read_variables(
                        self.session.gateway, self.session.description,
                        [item["address"]], device=self.device, timeout=0.8)
            except (OSError, ValueError) as exc:
                observer_log.warning("读取 DSP 版本失败 · {}".format(exc), tag="info")
                payload = None
            raw = (payload or {}).get(item["address"])
            if raw is not None:
                dev_value = decode_value(raw, item, self.session.family)
        observer_log.info("DSP 版本 {} · 公告原字 {} · {}@0x{:04X} = {}".format(
            self.session.description, getattr(self.device, "dsp", None),
            item.get("name") if item else "无", item["address"] if item else 0,
            dev_value), tag="info")
        announced = getattr(self.device, "dsp", None)
        if announced is not None:
            return self.format_version(announced)
        return self.format_version(dev_value) if dev_value is not None else "—"

    def read_status(self):
        """Clock and version for the first paint (fresh, not from the poll)."""
        result = {"clock": None, "version": self.read_version()}
        try:
            with NET:
                parts = gateway_clock(self.session.gateway, self.session.description,
                                      self.device, timeout=0.8)
            if parts:
                result["clock"] = self.format_parts(parts)
        except (OSError, ValueError) as exc:
            observer_log.warning("读取设备时钟失败 · {}".format(exc), tag="info")
        self._version = result["version"] if result["version"] != "—" else None
        self._last_clock = result["clock"]
        return result

    @staticmethod
    def format_parts(parts):
        minute, second, day, hour, month, year = parts
        if not (year and month and day):
            return None
        if year < 100:
            year += 2000
        return "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
            year, month, day, hour, minute, second)

    @staticmethod
    def hexa(value):
        return "0x{:04X}".format(value) if value is not None else "—"

    @classmethod
    def span_text(cls, base, count):
        count = int(count or 0)
        if base is None or count <= 0:
            return "—"
        if count == 1:
            return cls.hexa(base)
        return "{}–{}".format(cls.hexa(base), cls.hexa(base + count - 1))

    # -- raw config.ini section -----------------------------------------
    @staticmethod
    def _section_raw(section, key):
        value = (section or {}).get(key)
        return None if value is None else str(value).strip()

    @classmethod
    def _section_int(cls, section, key):
        value = cls._section_raw(section, key)
        if not value:
            return None
        try:
            return int(value, 0)
        except ValueError:
            try:
                return int(float(value))
            except ValueError:
                return None

    @classmethod
    def _section_hex(cls, section, key, missing="—"):
        if cls._section_raw(section, key) is None:
            return missing
        value = cls._section_int(section, key)
        return cls.hexa(value) if value is not None else missing

    @classmethod
    def _section_count(cls, section, key):
        value = cls._section_int(section, key)
        return "{} 个".format(value or 0)

    @classmethod
    def _section_span(cls, section, base_key, count_key):
        base = cls._section_int(section, base_key)
        if base is None:
            return "—"
        count = cls._section_int(section, count_key) or 0
        if count > 1:
            return "{}–{}".format(cls.hexa(base), cls.hexa(base + count - 1))
        return cls.hexa(base)

    @staticmethod
    def _data_order(key):
        digits = "".join(character for character in key if character.isdigit())
        return (0, int(digits)) if digits else (1, key)

    @staticmethod
    def _data_label(key):
        digits = "".join(character for character in key if character.isdigit())
        return "模拟数据地址{}".format(digits) if digits else "模拟数据地址"

    @staticmethod
    def format_version(value):
        """DSP版本 straight from the gateway announcement (tag 512).

        The original hands the version words to ver2str.dll, whose format
        strings are %d, %d.%d, %d.%d.%d and %d.%d.%d.%d, chosen by how many
        words it gets. The announcement carries one word, and every captured
        unit announced 0 — which is exactly what the original printed on all
        five comparison screenshots, while the .dev's SymSoftVer held 57 and
        408 on those same units. So print the word itself; never repack it.
        """
        if value is None:
            return "—"
        return str(int(round(value)))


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

    def __init__(self, compact=False):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.store = Gtk.ListStore(int, str, str, str, str, str, str, str, str, str, int)
        self.view = Gtk.TreeView(model=self.store)
        self.view.set_enable_search(False)
        self.view.get_selection().set_mode(Gtk.SelectionMode.BROWSE)
        # The custom-list picker needs the name, address and description, not
        # the live value and unit; halving the columns keeps both halves of a
        # 1:1 split readable.
        if compact:
            specs = (("序号", 44, 0), ("名称", 170, 1), ("说明", 210, 5), ("地址", 76, 2))
        else:
            specs = [(title, COL_WIDTHS[index], index) for index, title in enumerate(COLUMNS)]
        for title, width, index in specs:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            column.set_min_width(36)
            column.set_fixed_width(width)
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
        serial = getattr(session.device, "serial", "") or ""
        title = window_title(titles.get(kind, "列表"), serial,
                             session.gateway, session.description)
        MdiChild.__init__(self, app.desktop, title, 980, 520)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        # Same strip as the debug and scope toolbars: one padding, one entry
        # radius, a count at the right that tells the operator what the filter
        # left of the definition.
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("toolbar")
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("搜索名称、说明、单位或地址")
        self.search.set_hexpand(True)
        self.search.connect("search-changed", lambda _e: self.apply_filter())
        bar.pack_start(self.search, True, True, 0)
        self.count = Gtk.Label(label="", xalign=1)
        self.count.get_style_context().add_class("hint")
        bar.pack_end(self.count, False, False, 2)
        content.pack_start(bar, False, False, 0)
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
        if hasattr(self, "count"):
            self.count.set_text("{} / {} 项".format(len(visible), len(self.all_items)))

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


class CommandConfirmDialog(Gtk.Dialog):
    """Show the exact frame that will be sent to a running converter."""

    def __init__(self, parent, label, target, items, packet):
        Gtk.Dialog.__init__(self, title="下发命令 : {}".format(label), parent=parent, modal=True)
        self.set_default_size(640, 320)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("发送（Send）", Gtk.ResponseType.OK)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        rows = [("命令", label), ("目标设备", target),
                ("寄存器", "、".join("0x{:04X}".format(address) for address, _v in items)),
                ("下发数值", "、".join(str(value) for _a, value in items)),
                ("帧长度", "{} 字节".format(len(packet)))]
        for row, (name, text) in enumerate(rows):
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            value_label = Gtk.Label(label=text, xalign=0)
            value_label.get_style_context().add_class("value")
            grid.attach(value_label, 1, row, 1, 1)
        box.pack_start(grid, False, False, 0)

        caption = Gtk.Label(label="报文（序号在发送时随机生成，其余字节固定）", xalign=0)
        caption.get_style_context().add_class("hint")
        box.pack_start(caption, False, False, 0)
        frame = Gtk.Label(label=hex_bytes(packet), xalign=0)
        frame.set_line_wrap(True)
        frame.set_selectable(True)
        frame.set_monospace(True)
        frame.get_style_context().add_class("value")
        box.pack_start(frame, False, False, 0)

        warning = Gtk.Label(xalign=0)
        warning.set_line_wrap(True)
        warning.set_text("这是对变频器实际下发的命令帧，请确认机组处于允许调试的状态；"
                         "网关没有回显时程序会明确报错，不会当成成功。")
        warning.get_style_context().add_class("hint")
        box.pack_start(warning, False, False, 0)
        self.show_all()


class DebugWindow(MdiChild):
    """Live debug screen: a drawn panel plus the original bitmap layout."""

    def __init__(self, app, gateway, description, layout_path, test_layout_path=None):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.layout_path = Path(layout_path)
        self.layout = load_debug(self.layout_path)
        # Observer15/20 ship a second DBG: 电气测试界面. It has the same item
        # syntax over a different photo, so it gets the same two views.
        self.test_layout_path = Path(test_layout_path) if test_layout_path else None
        self.test_layout = None
        if self.test_layout_path is not None:
            try:
                self.test_layout = load_debug(self.test_layout_path)
            except (OSError, ValueError):
                self.test_layout = None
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
        self.test_panel = (self.build_panel(self.test_layout, actions=False)
                           if self.test_layout is not None else None)
        self.test_schematic = (SchematicView(self, self.test_layout)
                               if self.test_layout is not None else None)
        self.diagram_page = SplitColumns(328)
        self.diagram_page.pack_start(self.diagram, True, True, 0)
        self.diagram_page.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL),
                                     False, False, 0)
        self.diagram_page.pack_start(self.build_side_panel(), False, False, 0)
        stack = Gtk.Stack()
        stack.add_named(self.diagram_page, "diagram")
        stack.add_named(self.schematic, "schematic")
        if self.test_panel is not None:
            stack.add_named(self.test_panel, "test")
            stack.add_named(self.test_schematic, "test_schematic")
        stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack = stack

        serial = app.serial_for(gateway, description) if hasattr(app, "serial_for") else ""
        title = window_title("调试界面", serial, gateway, description)
        MdiChild.__init__(self, app.desktop, title, 978, 690)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.get_style_context().add_class("toolbar")
        self.view_buttons = []
        # Four short captions, two characters after the separator: 调试电路 /
        # 调试原图 / 电气测试 / 测试原图.
        views = [("调试电路", "diagram"), ("调试原图", "schematic")]
        if self.test_panel is not None:
            views += [("电气测试", "test"), ("测试原图", "test_schematic")]
        for label, name in views:
            button = Gtk.ToggleButton(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.connect("toggled", self._switch_view, name)
            header.pack_start(button, False, False, 0)
            self.view_buttons.append((name, button))
        badge = Gtk.Label(label="参数只读 · 命令可下发")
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
        elif name == "test" and self.test_panel is not None:
            self.test_panel.show_all()
        elif name == "test_schematic" and self.test_schematic is not None:
            self.test_schematic.queue_draw()

    def build_panel(self, layout=None, actions=True):
        source_layout = layout if layout is not None else self.layout
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        outer.set_border_width(12)
        columns = {}
        order = []
        for item in source_layout.items:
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
            for item in source_layout.items:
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
            if not actions:
                continue
            actions = [item for item in source_layout.items
                       if item["device"].lower() == device and item["class"] in ("button", "inputbutton")]
            if actions:
                buttons = card("手动操作", "下发前会显示完整报文并确认")
                flow = Gtk.FlowBox()
                flow.set_selection_mode(Gtk.SelectionMode.NONE)
                flow.set_max_children_per_line(3)
                flow.set_column_spacing(6)
                flow.set_row_spacing(6)
                for item in actions:
                    text = item.get("text") or item.get("name", "")
                    button = Gtk.Button(label=text)
                    button.set_tooltip_text("下发“{}”（会先显示报文并要求确认）".format(text))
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
        button.set_tooltip_text("下发“{}”（会先显示报文并要求确认）".format(text))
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
            # Track real typing separately from our own set_text(): the old
            # has_focus() test froze the box whenever it held the keyboard
            # focus, which is exactly what happens when the window opens.
            entry._typed_at = 0.0
            entry._setting_text = False
            entry.connect("changed", self._entry_typed)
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

    def dispatch_command(self, description, address, label, value):
        """Confirm and send one write frame to a converter."""
        found = self.command_device(description)
        if found is None:
            self.app.show_message("“{}”对应的设备还没搜索到，无法下发。".format(label))
            return
        self.send_items(found, ((int(address), int(value)),), label)

    def command_device(self, description):
        """The discovered device behind a layout item: same gateway, same side."""
        for candidate in self.app.devices:
            if candidate.gateway == self.gateway and candidate.description == description:
                return candidate
        return None

    def send_items(self, found, items, label):
        """Build, confirm and send one write frame; items is [(address, value)]."""
        try:
            packet = write_request(self.sequence(), found, items)
        except ValueError as error:
            self.app.show_message("“{}”无法下发：{}".format(label, error))
            return
        dialog = CommandConfirmDialog(self.app, label,
                                      "{}/{}".format(found.gateway, found.description), items, packet)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        self.send_and_report(label, found, items)

    def sequence(self):
        self.command_sequence = (getattr(self, "command_sequence", random.randrange(65536)) + 1) & 0xFFFF
        return self.command_sequence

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
            value, _unit, _item = self.diagram.value(kind, names, keywords)
            text = "" if value is None else self.diagram.brief(value)
            # Never freeze on focus alone: the first focusable widget gets the
            # focus when the window opens, and the old has_focus() test then
            # kept the box at the value read at that instant forever. Only a
            # value the operator typed within the last few seconds is kept.
            if getattr(entry, "_setting_text", False):
                continue
            typed_at = getattr(entry, "_typed_at", 0.0)
            if entry.has_focus() and time.monotonic() - typed_at < 3.0:
                continue
            if entry.get_text() != text:
                entry._setting_text = True
                try:
                    entry.set_text(text)
                finally:
                    entry._setting_text = False
        # 控制方式 is a pair of toggles driven by the device's own
        # ParTQControlMode; without this the blue "current mode" highlight
        # never appeared, because the sync had drifted into the typed-box
        # handler and only ran while the operator edited a given value.
        self.sync_mode_buttons()

    def sync_mode_buttons(self):
        buttons = getattr(self, "mode_buttons", None)
        if not buttons or getattr(self, "_syncing_mode", False):
            return
        value, _unit, _item = self.diagram.value("inu", ["ParTQControlMode"],
                                                 ("控制", "方式"))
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

    def _entry_typed(self, entry):
        """Remember when the operator last edited a given-value box."""
        if getattr(entry, "_setting_text", False):
            return
        entry._typed_at = time.monotonic()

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

    def send_and_report(self, label, found, items):
        self.app.show_message("正在下发“{}”…".format(label))

        def work():
            try:
                with NET:
                    request, reply, _device = write_variables(
                        found.gateway, found.description, items, device=found, timeout=2.0)
            except Exception as error:  # never take the window down on a send error
                GLib.idle_add(self.report, label, items, None, None, str(error))
            else:
                GLib.idle_add(self.report, label, items, request, reply, None)

        threading.Thread(target=work, daemon=True).start()

    def report(self, label, items, request, reply, error):
        registers = "、".join("0x{:04X}".format(address) for address, _value in items)
        if error:
            text = ("“{}”（{}）下发失败：{}".format(label, registers, error))
        else:
            text = ("“{}”（{}）已下发，网关回显确认。\n\n发送帧：{}\n\n回显：{}"
                    .format(label, registers, hex_bytes(request), hex_bytes(reply)))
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

    def layouts(self):
        """The 调试 DBG and, when shipped, the 电气测试 DBG."""
        return [layout for layout in (self.layout, self.test_layout) if layout is not None]

    def sync_sessions(self):
        if self.removed:
            return False
        descriptions = set()
        for layout in self.layouts():
            descriptions.update(item["device"].lower() for item in layout.items)
        for description in sorted(descriptions):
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
            self.diagram.invalidate()
            self.diagram.area.queue_draw()
        if hasattr(self, "schematic"):
            self.schematic.queue_draw()
        return False

    def addresses_for(self, description):
        session = self.session_for(description)
        if session is None:
            return ()
        result = []
        seen = set()
        for layout in self.layouts():
            for item in layout.items:
                if item["class"] not in ("edit", "lamp", "inputbutton", "button") \
                        or item["device"].lower() != description:
                    continue
                found = self._find_item(session, item["name"])
                if found is not None and found["address"] not in seen:
                    seen.add(found["address"])
                    result.append(found["address"])
        # 功率控制 shows the given values the device is working with right now.
        # Those live in monitor variables that no layout row points at, so they
        # were never polled and the input boxes froze at whatever they held
        # when the window opened.
        for name in ("mpr_torque_ref", "Q_given", "Q_givenMonitor", "ParTQControlMode"):
            found = self._find_item(session, name)
            if found is not None and found["address"] not in seen:
                seen.add(found["address"])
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
        self.diagram.invalidate()
        visible = self.stack.get_visible_child_name()
        if visible == "schematic":
            self.schematic.queue_draw()
        elif visible == "test_schematic" and self.test_schematic is not None:
            self.test_schematic.queue_draw()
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
        # The last scene, drawn offscreen: see draw() for why.
        self._picture = None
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
    def one_decimal(value):
        """A voltage shown the way the other voltage tags are: one decimal."""
        if value is None:
            return "—"
        if not math.isfinite(value):
            return "—"
        return "{:.1f}".format(value)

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

    def text_height(self, context, value, size=12, bold=False):
        layout = PangoCairo.create_layout(context)
        font = Pango.FontDescription()
        font.set_family("Sans")
        font.set_absolute_size(int(round(size * Pango.SCALE)))
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_text(str(value), -1)
        return layout.get_pixel_size()[1]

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
        label_width, label_height = self.text(context, x, y, label, 10, color=self.MUTED)
        if lamp is not None:
            self.lamp_dot(context, x + label_width + 10, y + label_height / 2.0, lamp)
        room = width - label_width - 18
        size = 12
        while size > 9 and self.text_width(context, value, size, True) > room:
            size -= 1
        value = self.ellipsis(context, value, size, room, True) if room < 30 else value
        self.text(context, x + width, y - 1, value, size, bold=True, color=self.INK, anchor="end")

    def lamp_dot(self, context, cx, cy, on, radius=5, color=None):
        """One status lamp. ``color`` overrides the lit green (fault lamps)."""
        if color is None:
            color = self.GREEN if on else self.GREY
        if on:
            context.set_source_rgba(color[0], color[1], color[2], 0.22)
            context.arc(cx, cy, radius + 3, 0, 2 * math.pi)
            context.fill()
        context.set_source_rgb(*color)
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
        # Centre the lamp on the text box, not on its top edge. A fault lights
        # the lamp red, the same colour as its code; only a healthy unit is green.
        self.lamp_dot(context, left + 4, top + line_height / 2.0, on, radius=4,
                      color=color if on else None)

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
        height = self.text_height(context, text, 8)
        left = cx - (8 + 5 + text_width) / 2.0
        self.lamp_dot(context, left + 4, lamp_y, state, radius=3.5)
        self.text(context, left + 13, lamp_y - height / 2.0, text, 8, color=self.MUTED)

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
    def invalidate(self):
        """Drop the cached scene: the values behind it changed."""
        self._picture = None

    def render(self, width, height):
        """Draw the whole scene once, at the widget's device resolution."""
        import cairo
        factor = max(1, self.area.get_scale_factor())
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32,
                                     int(width * factor), int(height * factor))
        context = cairo.Context(surface)
        context.scale(factor, factor)
        context.set_source_rgb(1, 1, 1)
        context.paint()
        scale = min(width / float(DIAGRAM_WIDTH), height / float(DIAGRAM_HEIGHT))
        context.translate((width - DIAGRAM_WIDTH * scale) / 2.0,
                          (height - DIAGRAM_HEIGHT * scale) / 2.0)
        context.scale(scale, scale)
        self.scene(context)
        surface.flush()
        return surface, width, height, factor

    def draw(self, widget, context):
        import cairo
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        context.set_source_rgb(1, 1, 1)
        context.paint()
        if width < 20 or height < 20:
            return False
        # A vertical resize changes the scene's scale on every frame, and
        # re-rasterising every box and glyph at a new size each time costs
        # 16 ms a frame instead of 2 ms. Keep the last picture and stretch it
        # while the size moves only a few percent; the 0.7 s refresh throws it
        # away, so the settled window is always drawn at its exact size.
        surface, cached_width, cached_height, factor = self._picture or (None, 0, 0, 1)
        if (surface is None
                or abs(width - cached_width) > max(6, cached_width * 0.05)
                or abs(height - cached_height) > max(6, cached_height * 0.05)):
            surface, cached_width, cached_height, factor = self.render(width, height)
            self._picture = (surface, cached_width, cached_height, factor)
        context.save()
        context.scale(width / float(cached_width), height / float(cached_height))
        pattern = cairo.SurfacePattern(surface)
        pattern.set_filter(cairo.FILTER_BILINEAR)
        pattern.set_matrix(cairo.Matrix(xx=1.0 / factor, yy=1.0 / factor))
        context.set_source(pattern)
        context.paint()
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
        self.chip(context, 22, 202, 104, "有功功率", self.brief(power), power_unit, height=38)
        self.chip(context, 22, 246, 104, "无功功率", self.brief(reactive), reactive_unit, height=38)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 340, 150, 112, "直流母线电压", self.one_decimal(udc), udc_unit, height=36)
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
    def __init__(self, window, layout=None, image=None):
        Gtk.ScrolledWindow.__init__(self)
        self.window = window
        self.layout = layout if layout is not None else window.layout
        if image is not None:
            self.image = image
        elif layout is None:
            self.image = window.image
        else:
            self.image = None
            if self.layout.image and self.layout.image.is_file():
                try:
                    self.image = GdkPixbuf.Pixbuf.new_from_file(str(self.layout.image))
                except GLib.Error:
                    self.image = None
        # The scene scales to whatever the panel leaves, so never scroll it.
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
        # The bitmap is a template, not the window's size: without this the
        # 1170-pixel background image made the debug window open wider than the
        # desktop and pushed the operation column off the right edge.
        self.set_propagate_natural_width(False)
        self.set_propagate_natural_height(False)
        self.set_size_request(240, 200)
        self.canvas = Gtk.DrawingArea()
        image = self.image
        width = image.get_width() if image else 900
        height = image.get_height() if image else 520
        self.canvas.set_size_request(min(width, 320), min(height, 220))
        self.canvas.connect("draw", self.draw)
        self.stage = Gtk.Overlay()
        if image is not None:
            # A GtkImage requests the pixbuf's natural size, which made the
            # bitmap the window's minimum width (1170 px) and left a wide empty
            # strip beside the circuit. A drawing area has no intrinsic size and
            # paints the bitmap at 1:1, clipped by the window instead.
            picture = Gtk.DrawingArea()
            # Minimum size stays 1x1 so the bitmap never becomes the window's
            # minimum width, but the widget must fill the overlay or it gets a
            # 1-pixel allocation and the background disappears.
            picture.set_size_request(1, 1)
            picture.set_hexpand(True)
            picture.set_vexpand(True)
            picture.set_halign(Gtk.Align.FILL)
            picture.set_valign(Gtk.Align.FILL)
            picture.connect("draw", self._draw_backdrop, image)
            self.stage.add(picture)
        self.canvas.set_halign(Gtk.Align.FILL)
        self.canvas.set_valign(Gtk.Align.FILL)
        self.stage.add_overlay(self.canvas)
        self.add(self.stage)

    @staticmethod
    def _draw_backdrop(_widget, context, image):
        if image is not None:
            Gdk.cairo_set_source_pixbuf(context, image, 0, 0)
            context.paint()
        return False

    def draw(self, widget, context):
        if self.image is None:
            context.set_source_rgb(0.94, 0.94, 0.94)
            context.rectangle(0, 0, widget.get_allocated_width(), widget.get_allocated_height())
            context.fill()
        for item in self.layout.items:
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
                context.set_source_rgb(0.10, 0.68, 0.30)
            else:
                context.set_source_rgb(0.84, 0.20, 0.20)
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

    def __init__(self, panel_width=272, fraction=None):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.panel_width = panel_width
        # fraction splits the width evenly (0.5 for the custom list); otherwise
        # the right column keeps a fixed pixel width.
        self.fraction = fraction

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
        if self.fraction:
            panel_width = max(120, int((allocation.width - 1) * self.fraction))
        else:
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
        # A failure notice outranks the rotating operation hint: an operator who
        # moved the mouse over the plot used to lose the reason the capture
        # failed. The notice stays until the next explicit action.
        self.footer_notice = None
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
        axis.pack_start(Gtk.Label(label="横轴", xalign=0), False, False, 0)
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
        return "{} 个项目　选中 1 个项目　滚轮缩放横轴 · Ctrl+滚轮缩放纵轴 · 拖动平移 · 双击复位".format(count)

    def set_notice(self, text):
        """Show a status/failure line that the cursor hint must not replace."""
        self.footer_notice = text
        if hasattr(self, "footer"):
            self.footer.set_text(text)

    def clear_notice(self):
        self.footer_notice = None
        if hasattr(self, "footer"):
            self.footer.set_text(self.footer_text or self.default_footer())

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
            # The original program labels a channel with its short English tag
            # and keeps the Chinese description in the tooltip: eight tags fit
            # the column, eight sentences never would.
            name = Gtk.Label(label=channel.name, xalign=0)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_tooltip_text(getattr(channel, "hint", "") or channel.name)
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
        if not self.footer_notice:
            self.footer.set_text(self.footer_text or "{} 个通道 · 游标 {}".format(len(self.wave.channels), x2))

    def close(self):
        self.plot.cursor_listeners = []
        MdiChild.close(self)


class ChannelPickerDialog(Gtk.Dialog):
    """Pick the live points the scope should record."""

    SIDE_LABEL = {"afe": "网侧", "inu": "机侧"}
    # 网侧 blue, 机侧 green: the two definitions share many tag names, and a
    # colour is easier to scan than a word repeated on every row.
    SIDE_COLOR = {"afe": "#0b4fb3", "inu": "#0f7a4a"}

    def __init__(self, parent, sessions, existing):
        Gtk.Dialog.__init__(self, title="添加通道", parent=parent, modal=True)
        self.set_default_size(800, 580)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("添加（Add）", Gtk.ResponseType.OK)
        self.sessions = sessions
        self.checked = {"{}|{}".format(description, address)
                        for description, address in existing}
        self.entries = []
        self._filling = False
        self._row_height_cache = 0

        box = self.get_content_area()
        box.set_border_width(16)
        box.set_spacing(10)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hint = Gtk.Label(label="勾选要录波的通道；网侧和机侧的变量都可以选。", xalign=0)
        hint.get_style_context().add_class("hint")
        head.pack_start(hint, True, True, 0)
        self.only_selected = Gtk.CheckButton(label="仅显示已选")
        self.only_selected.set_tooltip_text("只看已经勾上的通道")
        self.only_selected.connect("toggled", lambda _b: self.fill())
        head.pack_end(self.only_selected, False, False, 0)
        box.pack_start(head, False, False, 0)

        # The device has a fixed number of channel registers, so tell the
        # operator the limit here as well as when recording starts: picking
        # eight channels and silently losing two was the confusing part.
        limits = []
        root = getattr(parent, "root", Path("software"))
        for session in sessions:
            try:
                config = load_scope_config(profile_dir(root, session.profile),
                                           session.profile, session.side,
                                           device=session.device)
            except (OSError, ValueError, AttributeError):
                config = None
            if config is not None and (config.analog_count or config.digital_count):
                limit = "{} 模拟 {} 个、数字 {} 个".format(
                    self.SIDE_LABEL.get(session.side, session.side),
                    config.analog_count, config.digital_count)
                if limit not in limits:
                    limits.append(limit)
        if limits:
            limit_hint = Gtk.Label(
                label="设备上限：{}。录波只用模拟通道寄存器：数字量（位）也要占一个模拟通道，"
                      "整台示波器最多显示 8 条曲线；开始录波时超出上限的通道只保留前 N 个，"
                      "其余自动忽略。".format("；".join(limits)), xalign=0)
            limit_hint.set_line_wrap(True)
            limit_hint.get_style_context().add_class("hint")
            box.pack_start(limit_hint, False, False, 0)

        self.search = Gtk.Entry()
        self.search.set_placeholder_text("按名称、说明或地址筛选…")
        self.search.connect("changed", lambda _e: self.fill())
        box.pack_start(self.search, False, False, 0)

        # Active, side markup, name, address, unit, hint, key.
        self.store = Gtk.TreeStore(bool, str, str, str, str, str, str)
        view = Gtk.TreeView(model=self.store)
        view.set_headers_visible(True)
        toggle = Gtk.CellRendererToggle()
        toggle.set_property("xpad", 10)
        toggle.connect("toggled", self._toggled)
        column = Gtk.TreeViewColumn("选择", toggle, active=0)
        # The checkbox used to sit half under the 设备 cell; give it room.
        column.set_fixed_width(58)
        view.append_column(column)
        side = Gtk.CellRendererText()
        side.set_property("xpad", 8)
        side_column = Gtk.TreeViewColumn("设备", side, markup=1)
        side_column.set_fixed_width(76)
        view.append_column(side_column)
        for index, (title, width) in enumerate((("名称", 230), ("地址", 80),
                                                ("单位", 56), ("说明", 280)), start=2):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            renderer.set_property("xpad", 8)
            cell = Gtk.TreeViewColumn(title, renderer, text=index)
            cell.set_resizable(True)
            cell.set_fixed_width(width)
            view.append_column(cell)
        view.connect("row-activated", self._activated)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(view)
        box.pack_start(scroller, True, True, 0)
        self.view = view
        self.scroller = scroller

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        for session in sessions:
            label = self.SIDE_LABEL.get(session.side, session.side)
            colour = self.SIDE_COLOR.get(session.side, "#1d1d1f")
            markup = '<span foreground="{}" weight="bold">{}</span>'.format(colour, label)
            for item in session.definition.variables:
                key = "{}|{}".format(session.description, item.get("address", 0))
                self.entries.append((key, session, item, label, markup))
        self.fill()
        self.show_all()

    def fill(self):
        needle = self.search.get_text().strip().lower()
        anchor, offset = self._anchor()
        rows = []
        for order, (key, session, item, label, markup) in enumerate(self.entries):
            name = item.get("name", "")
            hint = item.get("hint", "") or ""
            address = "0x{:04X}".format(item.get("address", 0))
            haystack = "{} {} {} {}".format(name, hint, address, label).lower()
            if needle and needle not in haystack:
                continue
            rows.append((key in self.checked, order, key, markup, name,
                         address, item.get("unit", ""), hint))
        if self.only_selected.get_active():
            rows = [row for row in rows if row[0]]
        # Checked channels first; the stable `order` keeps the rest as before.
        rows.sort(key=lambda row: (0 if row[0] else 1, row[1]))
        self._filling = True
        self.store.clear()
        for row in rows:
            self.store.append(None, [row[0], row[3], row[4], row[5], row[6], row[7], row[2]])
        self._filling = False
        self._restore_anchor(anchor, offset)
        self.status.set_text("已选 {} 个通道 · 显示 {} / {} 个变量".format(
            len(self.checked), len(rows), len(self.entries)))

    # -- keeping the scroll position --------------------------------------
    def _row_height(self):
        columns = self.view.get_columns()
        if not columns or not len(self.store):
            return self._row_height_cache
        area = self.view.get_background_area(
            Gtk.TreePath.new_from_string("0"), columns[0])
        if area.height:
            # Remember it: right after the store is rebuilt GTK has not laid
            # the new rows out yet, and without a height the restore has to
            # wait for the next idle — one frame with the list in the wrong
            # place is exactly the flicker this is here to avoid.
            self._row_height_cache = area.height
            return area.height
        return self._row_height_cache

    def _index_of(self, key):
        for row in self.store:
            if row[6] == key:
                return row.path.get_indices()[0]
        return -1

    def _anchor(self):
        """The row at the top of the viewport plus how far it is scrolled in.

        Restoring this pair instead of the raw scroll value is what keeps the
        list still when a ticked row jumps to the top: the rows the operator is
        looking at stay where they are, only the block above them changes.
        """
        height = self._row_height()
        if not height or not len(self.store):
            return None, 0.0
        value = self.scroller.get_vadjustment().get_value()
        index = min(int(value // height), len(self.store) - 1)
        key = self.store[Gtk.TreePath.new_from_string(str(index))][6]
        return key, value - index * height

    def _restore_anchor(self, key, offset):
        if key is None:
            return
        # Restore inside this same callback first: GTK draws once the handler
        # returns, so the list never appears at the top and then jumps back.
        if self._place_anchor(key, offset):
            self._pending_anchor = None
            return
        # The first fill (no row height yet) and a filter change can only be
        # placed after GTK has laid the rows out. Use the high-idle priority so
        # this still runs before the frame is painted.
        self._pending_anchor = (key, offset)
        GLib.idle_add(self._apply_anchor, priority=GLib.PRIORITY_HIGH_IDLE)

    def _place_anchor(self, key, offset):
        index = self._index_of(key)
        height = self._row_height()
        if index < 0 or not height:
            return False
        adjustment = self.scroller.get_vadjustment()
        value = index * height + offset
        upper = max(0.0, adjustment.get_upper() - adjustment.get_page_size())
        target = max(0.0, min(value, upper))
        adjustment.set_value(target)
        return abs(adjustment.get_value() - target) < 1.0

    def _apply_anchor(self):
        pending = getattr(self, "_pending_anchor", None)
        if pending is None:
            return False
        key, offset = pending
        if self._place_anchor(key, offset):
            self._pending_anchor = None
        return False


    def _toggled(self, _renderer, path):
        if self._filling:
            return
        row = self.store[path]
        key = row[6]
        if key in self.checked:
            self.checked.discard(key)
            row[0] = False
        else:
            self.checked.add(key)
            row[0] = True
        self.status.set_text("已选 {} 个通道 · 显示 {} / {} 个变量".format(
            len(self.checked), len(self.store), len(self.entries)))
        # Move the ticked channel to the top shortly after the click, so the
        # list settles without the row jumping out from under the pointer.
        GLib.timeout_add(180, lambda: (self.fill(), False)[1])

    def _activated(self, view, path, _column):
        self._toggled(None, path)

    def selected(self):
        result = []
        for key, session, item, _label, _markup in self.entries:
            if key in self.checked:
                result.append((session, item))
        return result


class ScopeWindow(WaveViewer):
    """Device-side recorder: the converter samples a block, we download it."""

    def __init__(self, app, gateway, description):
        self.app = app
        self.gateway = gateway
        self.description = description
        # 200 points and divider 1 are the original recorder's defaults.
        self.length = 200
        self.divider = 1
        self.single = False
        self.run_mode = 0
        self.trigger_channel = None
        self.trigger_position = 0        # percent of the block before the trigger
        self.trigger_value = 0
        self.recording = False
        self.stop_event = threading.Event()
        self.worker = None
        self.config = None
        self.last_block = []
        self.latest = {}
        self.channels = []
        self.registrations = {}
        self.show_values = True
        serial = app.serial_for(gateway, description) if hasattr(app, "serial_for") else ""
        title = window_title("示波器", serial, gateway, description)
        wave = WaveData(title, [], divider=500)
        WaveViewer.__init__(self, app, title, wave,
                            width=960, height=600,
                            footer="点“编辑通道…”选择要录波的变量，再点“开始录波”。")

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
        clear = Gtk.Button(label="清屏")
        clear.set_tooltip_text("清掉画布上的曲线，不删除已保存的文件")
        clear.connect("clicked", lambda _b: self.clear_wave())
        bar.pack_start(clear, False, False, 0)

        # Recording and clearing are what an operator reaches for first, so
        # they stay on the left; the two setup dialogs move to the right where
        # they cannot be hit by mistake mid-capture.
        bar.pack_end(self._sample_button(), False, False, 0)
        add = Gtk.Button(label="编辑通道…")
        config = self.current_config()
        limit = config.analog_count if config and config.analog_count else 6
        hint = "勾选或取消要录波的通道；这台设备最多录 {} 个模拟通道，超出部分自动忽略".format(limit)
        add.set_tooltip_text(hint)
        add.connect("clicked", lambda _b: self.pick_channels())
        bar.pack_end(add, False, False, 0)
        self.refresh_recording_ui()
        return bar

    def _sample_button(self):
        button = Gtk.Button(label="采样配置…")
        button.set_tooltip_text("采样长度、分频、运行模式与触发")
        button.connect("clicked", lambda _b: self.edit_sampling())
        return button

    def current_config(self):
        if not self.channels:
            return None
        session = self.channels[0][0]
        return load_scope_config(profile_dir(self.app.root, session.profile),
                                 session.profile, session.side,
                                 device=session.device)

    def edit_sampling(self):
        """The original 示波器配置 dialog: 设置 / 触发, 确定 / 取消."""
        config = self.current_config()
        limit = max(2, config.max_length if config else 1024)
        dialog = Gtk.Dialog(title="示波器配置", parent=self.get_toplevel(), modal=True)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "确定", Gtk.ResponseType.OK)
        dialog.set_default_size(460, -1)
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.set_spacing(12)

        setup = Gtk.Frame(label="设置")
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        grid.set_border_width(12)
        length = Gtk.SpinButton.new_with_range(2, limit, 1)
        length.set_value(self.length)
        length.set_tooltip_text("每次从设备取回的点数，这台设备最多 {} 点".format(limit))
        divider = Gtk.SpinButton.new_with_range(1, 1000, 1)
        divider.set_value(self.divider)
        divider.set_tooltip_text("设备基础采样周期 500 µs 的倍数")
        grid.attach(self._field_label("采样长度"), 0, 0, 1, 1)
        grid.attach(self._with_unit(length, "点"), 1, 0, 1, 1)
        grid.attach(self._field_label("采样分频"), 0, 1, 1, 1)
        grid.attach(self._with_unit(divider, "倍 · 采样周期 500 µs × 分频"), 1, 1, 1, 1)

        modes = ("自动", "数字1", "数字2", "模拟1", "模拟2")
        grid.attach(self._field_label("运行模式"), 0, 2, 1, 1)
        radios = Gtk.Grid(column_spacing=16, row_spacing=6)
        group = None
        self._mode_buttons = []
        for index, name in enumerate(modes):
            button = Gtk.RadioButton.new_with_label_from_widget(group, name)
            group = group or button
            button.set_active(self.run_mode == index)
            radios.attach(button, index % 3, index // 3, 1, 1)
            self._mode_buttons.append(button)
        grid.attach(radios, 1, 2, 1, 1)
        setup.add(grid)
        box.pack_start(setup, False, False, 0)

        trigger = Gtk.Frame(label="触发")
        trig = Gtk.Grid(column_spacing=12, row_spacing=10)
        trig.set_border_width(12)
        channel = Gtk.ComboBoxText()
        channel.append(None, "不触发")
        for index in range(max(1, config.digital_count if config else 8)):
            channel.append(str(index), "数字{}".format(index + 1))
        channel.set_active_id(None if self.trigger_channel is None else str(self.trigger_channel))
        if config is None or config.trigger_channel_reg is None:
            # The 1.5 MW and Sishui cards have no trigger channel register of
            # their own (the SD card's address is the first channel register),
            # so there is nothing to write; the drive triggers itself.
            channel.set_sensitive(False)
            channel.set_tooltip_text("这个机型没有触发通道寄存器，设备按运行模式自动触发")
        position = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        position.set_digits(0)
        position.set_value(self.trigger_position)
        position.set_hexpand(True)
        position.set_tooltip_text("触发点之前的采样点数，按整段长度的百分比给出")
        percent = Gtk.Label(label="{}%".format(int(self.trigger_position)), xalign=0)
        percent.set_width_chars(5)
        position.connect("value-changed",
                         lambda scale: percent.set_text("{}%".format(int(scale.get_value()))))
        value = Gtk.SpinButton.new_with_range(0, 65535, 1)
        value.set_value(self.trigger_value)
        if config is None or config.trigger_value_reg is None:
            value.set_sensitive(False)
            value.set_tooltip_text("这个机型没有触发值寄存器，设备按固定门槛触发")
        trig.attach(self._field_label("触发通道"), 0, 0, 1, 1)
        trig.attach(channel, 1, 0, 1, 1)
        trig.attach(self._field_label("触发位置"), 0, 1, 1, 1)
        position_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        position_row.pack_start(position, True, True, 0)
        position_row.pack_start(percent, False, False, 0)
        trig.attach(position_row, 1, 1, 1, 1)
        trig.attach(self._field_label("触发值"), 0, 2, 1, 1)
        trig.attach(value, 1, 2, 1, 1)
        trigger.add(trig)
        box.pack_start(trigger, False, False, 0)

        note = Gtk.Label(label="以上数值都是设备寄存器的原始值：长度以采样点计，分频以基础周期的倍数计，"
                               "触发位置是整段长度的百分比。", xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("card-note")
        box.pack_start(note, False, False, 0)

        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            self.length = max(2, min(int(length.get_value()), limit))
            self.divider = max(1, int(divider.get_value()))
            self.run_mode = next((index for index, button in enumerate(self._mode_buttons)
                                  if button.get_active()), 0)
            active = channel.get_active_id()
            self.trigger_channel = None if active in (None, "") else int(active)
            self.trigger_position = int(position.get_value())
            self.trigger_value = int(value.get_value())
            self.wave.divider = 500 * self.divider
            self.set_notice(
                "采样配置：{} 点 / 分频 {}（{} ms）/ {}{}".format(
                    self.length, self.divider, self.length * 500 * self.divider / 1000.0,
                    ("自动" if self.run_mode == 0 else "数字/模拟模式 {}".format(self.run_mode)),
                    "" if self.trigger_channel is None else " · 触发位置 {}%".format(
                        self.trigger_position)))
        dialog.destroy()
        self._mode_buttons = []

    @staticmethod
    def _field_label(text):
        label = Gtk.Label(label=text, xalign=0)
        label.set_width_chars(8)
        return label

    @staticmethod
    def _with_unit(widget, unit):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.pack_start(widget, False, False, 0)
        label = Gtk.Label(label=unit, xalign=0)
        label.get_style_context().add_class("hint")
        row.pack_start(label, False, False, 0)
        return row


    def refresh_recording_ui(self):
        if not hasattr(self, "record_button"):
            return
        if self.recording:
            self.record_button.set_label("停止并保存")
            self.state_pill.set_text("● 录波中")
            self.state_pill.get_style_context().add_class("recording")
        else:
            self.record_button.set_label("开始录波")
            self.state_pill.set_text("已停止")
            self.state_pill.get_style_context().remove_class("recording")

    def toggle_recording(self, *_args):
        if self.recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
        if not self.channels:
            self.app.show_message("先点“添加通道…”选择要录波的变量。")
            return
        session = self.channels[0][0]
        config = load_scope_config(profile_dir(self.app.root, session.profile),
                                   session.profile, session.side,
                                   device=session.device)
        # The drive has a fixed number of channel registers (4 on the 2.0 cards,
        # 6 on the 3.x cards). Refusing to record because the list held one more
        # channel than that left the operator with no waveform at all; keep the
        # first channels the device supports and say what was skipped.
        limit = max(1, int(config.analog_count or 0))
        if len(self.channels) > limit:
            dropped = len(self.channels) - limit
            self.channels = self.channels[:limit]
            self.rebuild_channels()
            self.app.show_message(
                "这台设备最多录 {} 个模拟通道，本次只录前 {} 个（已忽略 {} 个）。".format(
                    limit, limit, dropped))
            observer_log.warning(
                "录波通道超出设备上限：{} 保留，{} 忽略（{}）".format(
                    limit, dropped, session.description), tag="scope")
        self.config = config
        self.length = max(2, min(self.length, config.max_length))
        self.divider = max(1, self.divider)
        # The drive's base sample period is 500 us; the divider multiplies it.
        self.wave.divider = 500 * self.divider
        self.clear_wave()
        self.recording = True
        self.stop_event.clear()
        addresses = [item["address"] for _session, item in self.channels]
        qbits = [int(item.get("qbit") or 0) for _session, item in self.channels]
        self.worker = threading.Thread(
            target=self.capture_loop,
            args=(session, config, addresses, qbits), daemon=True)
        self.worker.start()
        self.refresh_recording_ui()
        self.set_notice("录波中 · {} 点 / 分频 {} · 设备侧采样".format(
            self.length, self.divider))
        observer_log.info("开始录波 {} · {} 点 · 分频 {} · {} 个通道".format(
            session.description, self.length, self.divider, len(addresses)), tag="scope")

    def rebuild_channels(self):
        """Rebuild the plot channels after trimming self.channels."""
        self.wave.channels = []
        self.value_labels = {}
        for index, (session, item) in enumerate(self.channels):
            label = item["name"] or item.get("hint") or ""
            channel = WaveChannel(label, [],
                                  CHANNEL_COLORS[index % len(CHANNEL_COLORS)],
                                  item.get("unit", ""), digital=(item.get("type") == "bit"))
            channel.address = item["address"]
            channel.hint = "{}  ·  0x{:04X}".format(item.get("hint") or label, item["address"])
            self.wave.channels.append(channel)
        self.plot.set_data(self.wave)
        self.rebuild_panel()

    def stop_recording(self, reason="", save=True):
        self.recording = False
        self.stop_event.set()
        self.refresh_recording_ui()
        if save:
            self.save_recording(reason)

    # -- capture ---------------------------------------------------------
    def capture_loop(self, session, config, addresses, qbits=None):
        # 触发位置 is a percentage of the block; the device wants a point count.
        position = int(round(self.length * self.trigger_position / 100.0))
        while not self.stop_event.is_set():
            try:
                block = capture_block(self.gateway, session.device, config,
                                      addresses, self.length, self.divider,
                                      run_mode=self.run_mode,
                                      trigger_channel=self.trigger_channel,
                                      trigger_position=position,
                                      trigger_value=self.trigger_value,
                                      qbits=qbits)
            except (OSError, ValueError) as exc:
                GLib.idle_add(self.capture_failed, str(exc))
                return
            if self.stop_event.is_set():
                break
            GLib.idle_add(self.show_block, block)
            if self.single:
                break
            time.sleep(0.1)      # let the drive refill the block
        GLib.idle_add(self.capture_finished)

    def show_block(self, block):
        if self.removed:
            return False
        for channel, values in zip(self.wave.channels, block):
            channel.samples[:] = values
            label = self.value_labels.get(getattr(channel, "address", None))
            if label is not None and values:
                label.set_text(fmt_value(values[-1]))
        self.last_block = block
        self.plot.queue_draw()
        self.update_ruler()
        return False

    def capture_failed(self, text):
        if self.removed:
            return False
        self.recording = False
        self.stop_event.set()
        self.refresh_recording_ui()
        observer_log.error("录波失败 · {}".format(text), tag="scope")
        self.app.show_message("录波失败 · {}".format(text))
        self.set_notice("录波失败 · {}".format(text))
        return False

    def capture_finished(self):
        if self.removed:
            return False
        if self.recording:
            self.recording = False
            self.refresh_recording_ui()
            self.save_recording("单次 · ")
        return False

    def save_recording(self, reason=""):
        if not any(channel.samples for channel in self.wave.channels):
            return None
        folder = recording_dir()
        name = "{} {}.scp".format(self.description, time.strftime("%Y-%m-%d %H#%M#%S"))
        path = folder / name
        analog = [(channel.name, channel.samples) for channel in self.wave.channels
                  if not channel.digital]
        digital = [(channel.name, channel.samples) for channel in self.wave.channels
                   if channel.digital]
        try:
            write_scope(path, self.description, analog, digital)
        except (OSError, ValueError) as exc:
            observer_log.exception("录波保存失败 {}".format(path), tag="scope")
            self.app.show_message("录波保存失败 · {}".format(exc))
            return None
        points = max((len(channel.samples) for channel in self.wave.channels), default=0)
        observer_log.info("录波已保存 {} · {} 点".format(path, points), tag="scope")
        self.app.show_message("{}录波已保存 · {} 点 · {}".format(reason, points, path))
        self.set_notice("已保存 {} 点 · {}".format(points, path))
        return path

    def clear_wave(self, *_args):
        self.clear_notice()
        for channel in self.wave.channels:
            del channel.samples[:]
        self.last_block = []
        self.plot.reset_view()
        self.plot.queue_draw()
        self.update_ruler()

    # -- channels --------------------------------------------------------
    def picker_sessions(self):
        result, seen = [], set()
        for device in self.app.devices:
            if device.gateway != self.gateway or device.description in seen:
                continue
            # One scope window records one side of one gateway: the capture
            # writes every channel address into that device's own channel
            # registers, so offering the sibling side's variables here only
            # produced recordings that wrote the wrong side's addresses.
            if self.description and device.description != self.description:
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
        # The tag from the .dev (mpr_GridPower) is what the original lists; the
        # Chinese sentence belongs in the tooltip where its length costs nothing.
        label = item["name"] or item.get("hint") or ""
        # A signal is digital because the .dev says it is a bit, never because
        # its first samples happen to be 0/1 (转矩给定, 转速 and currents were
        # landing in the digital lanes that way).
        channel = WaveChannel(label, [],
                              CHANNEL_COLORS[len(self.wave.channels) % len(CHANNEL_COLORS)],
                              item.get("unit", ""), digital=(item.get("type") == "bit"))
        channel.address = item["address"]
        channel.hint = "{}  ·  {}".format(item.get("hint") or label,
                                          "0x{:04X}".format(item["address"]))
        self.wave.channels.append(channel)
        self.plot.set_data(self.wave)
        self.rebuild_panel()
        self.footer_text = "{} 个通道　滚轮缩放横轴 · Ctrl+滚轮缩放纵轴 · 拖动平移 · 双击复位".format(
            len(self.wave.channels))
        self.clear_notice()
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
        # Keep the newest value of each address; the recorder's own clock turns
        # these into one aligned row per tick.
        if not payload or self.removed:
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
            self.latest[item["address"]] = value
            label = self.value_labels.get(item["address"])
            if label is not None:
                label.set_text(fmt_value(value))

    def close(self):
        self.recording = False
        self.stop_event.set()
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
        # FLT channel names are the Chinese descriptions the drive wrote. The
        # list shows the short tag from the .dev and keeps the sentence in the
        # tooltip, the same rule as the scope.
        definition = self.device_definition()
        if definition is not None:
            by_hint = {}
            for item in definition.variables + definition.parameters:
                by_hint.setdefault(item.get("hint", ""), item)
            for channel in wave.channels:
                found = by_hint.get(channel.name)
                if found and found.get("name"):
                    channel.hint = channel.name
                    channel.name = found["name"]
        serial = ""
        if browser is not None and hasattr(app, "serial_for"):
            serial = app.serial_for(browser.host, fault.device)
        title = "故障记录 : " + (serial + " " if serial else "") + self.path.name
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

    def device_definition(self):
        """The .dev this FLT was recorded from, for English channel tags."""
        name = self.fault.device
        if name in ("afe", "inu"):
            # A record carries only the side; the model comes from the folder.
            choices = [item for item in PROFILES if item.key == self.profile_key]
            side = name
        else:
            choices = profiles_for(name)
            side = "inu" if name.startswith("inu") else "afe"
        if not choices:
            return None
        chosen = getattr(self.app, "model_choice", {}).get(name)
        profile = next((item for item in choices if item.key == chosen), choices[0])
        try:
            return load_device(device_file(self.app.root, profile, side))
        except (OSError, ValueError, KeyError):
            return None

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
        serial = app.serial_for(gateway, description) if hasattr(app, "serial_for") else ""
        title = window_title("故障记录", serial, gateway)
        MdiChild.__init__(self, app.desktop, title, 980, 540)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.get_style_context().add_class("toolbar")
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
        # The original opened the card's share in the desktop's file manager
        # from its 故障记录 submenu; one button here does the same, so the rest
        # of this window keeps its plain look.
        sd_card = Gtk.Button(label="查看SD卡")
        sd_card.set_tooltip_text("用系统文件管理器打开网关存储卡的 FTP 目录")
        sd_card.connect("clicked", lambda _b: self.open_sd_card())
        toolbar.pack_end(sd_card, False, False, 2)

        # A hand-allocated split, like the recorder windows: the theme's Paned
        # handle painted a 12-pixel grey column between the list and the
        # details, and its width cannot be trusted to the theme.
        paned = SplitColumns(430)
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
        # Ctrl / Shift select several records the way a file manager does; the
        # download lives on the right-click menu so the page needs no extra
        # buttons or checkboxes of its own.
        self.view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.view.connect("button-press-event", self._list_menu)
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.view)
        paned.pack_start(scroller, True, True, 0)
        paned.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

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
        paned.pack_start(detail, False, False, 0)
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

    # The desktop's own file manager first: Kylin ships peony (UKUI), and the
    # gvfs URL is what these understand. launch_default_for_uri() claimed
    # success while nothing appeared, so it is only a last resort below.
    FILE_MANAGERS = ("peony", "nautilus", "dolphin", "thunar", "nemo", "caja", "pcmanfm")

    def sd_url(self):
        """ftp://host/ — the card's FTP root, no credentials in the URL.

        The cards serve the directory anonymously; leaving the login out also
        lets the file manager ask for one when a site does define it.
        """
        settings = ftp_settings(self.host)
        try:
            port = int(settings.get("port") or 21)
        except (TypeError, ValueError):
            port = 21
        host = self.host if port == 21 else "{}:{}".format(self.host, port)
        return "ftp://{}/".format(host)

    def open_sd_card(self):
        """查看SD卡: hand the gateway's FTP root to the system file manager."""
        url = self.sd_url()
        commands = [[name, url] for name in self.FILE_MANAGERS if shutil.which(name)]
        if shutil.which("gio"):
            commands.append(["gio", "open", url])
        if shutil.which("xdg-open"):
            commands.append(["xdg-open", url])
        for command in commands:
            try:
                subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except OSError:
                continue
            observer_log.info("查看SD卡 {} · 启动 {}".format(url, command[0]), tag="ftp")
            self.status.set_text("已在 {} 中打开 {}".format(command[0], url))
            return
        observer_log.warning("查看SD卡失败：没有可用的文件管理器 · {}".format(url), tag="ftp")
        self.app.show_message("这台电脑没有能打开 FTP 地址的文件管理器，"
                              "可以在文件管理器的地址栏输入 {} 访问存储卡。".format(url))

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
            except Exception as exc:            # never leave the window "busy"
                error = "读取故障记录失败 · {}".format(exc)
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
            observer_log.error("读取故障记录失败 {} · {}".format(self.host, error), tag="ftp")
            self.status.set_text(error)
            self.app.show_message(error)
        elif records:
            observer_log.info("故障记录 {} · {} · {} 条".format(
                self.host, self.side, len(records)), tag="ftp")
            self.status.set_text("{} 条记录 · {}".format(len(records), self.side))
            self.view.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
            # Fill the right-hand cards from the first row now instead of
            # waiting for a second selection event: on the cards the row was
            # already current, so "changed" never fired and the page looked
            # empty even though the list had records.
            self.show_detail()
        else:
            observer_log.info("故障记录 {} · {} · 目录为空".format(self.host, self.side), tag="ftp")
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
        # The list allows Ctrl/Shift multi-select for downloading, and
        # Gtk.TreeSelection.get_selected() only works in SINGLE mode: it
        # returned None (with a GTK critical) for every click, so the detail
        # cards stayed empty and 查看波形 stayed grey. get_selected_rows()
        # works in both modes.
        selection = self.view.get_selection()
        model, rows = selection.get_selected_rows()
        if not rows:
            return None
        return model[rows[0]][3]

    def selected_records(self):
        """Every highlighted row, in list order (Ctrl / Shift multi-select)."""
        selection = self.view.get_selection()
        model, rows = selection.get_selected_rows()
        return [model[row][3] for row in rows]

    # -- downloading -----------------------------------------------------
    def _list_menu(self, view, event):
        """Right click: download the highlighted records, or open one."""
        if event.button != 3:
            return False
        hit = view.get_path_at_pos(int(event.x), int(event.y))
        selection = view.get_selection()
        if hit is not None and not selection.path_is_selected(hit[0]):
            selection.unselect_all()
            selection.select_path(hit[0])
        records = self.selected_records()
        if not records:
            return True
        menu = Gtk.Menu()
        open_item = Gtk.MenuItem(label="查看波形")
        open_item.set_sensitive(len(records) == 1)
        open_item.connect("activate", lambda _i: self.open_selected())
        menu.append(open_item)
        if len(records) == 1:
            label = "下载到本机…"
        else:
            label = "下载所选 {} 条记录…".format(len(records))
        download = Gtk.MenuItem(label=label)
        download.connect("activate", lambda _i: self.download_selected())
        menu.append(download)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def download_selected(self):
        records = self.selected_records()
        if not records or self.busy:
            return
        dialog = Gtk.FileChooserDialog(title="选择故障记录的保存目录",
                                       parent=self.get_toplevel(),
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "下载", Gtk.ResponseType.OK)
        dialog.set_filename(str(load_settings().get("download_dir") or recording_dir()))
        if dialog.run() != Gtk.ResponseType.OK:
            dialog.destroy()
            return
        folder = Path(dialog.get_filename())
        dialog.destroy()
        data = load_settings()
        data["download_dir"] = str(folder)
        try:
            save_settings(data)
        except OSError:
            pass

        self.busy = True
        self.status.set_text("正在下载 {} 条记录 …".format(len(records)))
        side = self.side
        settings = ftp_settings(self.host)
        wanted = [record._replace(side=side) for record in records]

        def work():
            done, error = [], None
            client = FaultClient(self.host, **settings)
            try:
                for record in wanted:
                    done.append(client.download(record, folder))
                    if self.removed:
                        break
            except (FaultError, OSError) as exc:
                error = str(exc)
            except Exception as exc:            # never leave the window "busy"
                error = "下载失败 · {}".format(exc)
            finally:
                client.close()
            GLib.idle_add(self._downloaded, done, error, folder)

        threading.Thread(target=work, daemon=True).start()

    def _downloaded(self, paths, error, folder):
        self.busy = False
        if self.removed:
            return False
        if error:
            observer_log.error("下载故障记录失败 {} · {}".format(self.host, error), tag="ftp")
            self.status.set_text(error)
            self.app.show_message(error)
        elif paths:
            observer_log.info("下载故障记录 {} 个到 {}".format(len(paths), folder), tag="ftp")
            self.status.set_text("已下载 {} 个文件到 {}".format(len(paths), folder))
            self.app.show_message("已下载 {} 个故障记录文件到 {}".format(len(paths), folder))
        return False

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
        self.detail_labels["参考手册"].set_text(
            manual.get("title", "手册未收录") if entry else "手册未收录")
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
            except Exception as exc:            # never leave the window "busy"
                error = "读取波形失败 · {}".format(exc)
            finally:
                client.close()
            GLib.idle_add(self._opened, record, path, fault, error, profile_key)

        threading.Thread(target=work, daemon=True).start()

    def _opened(self, record, path, fault, error, profile_key):
        self.busy = False
        if self.removed:
            return False
        if error or fault is None:
            observer_log.error("打开故障记录波形失败 {} · {} · {}".format(
                self.host, record.name, error), tag="ftp")
            self.status.set_text(error or "波形读取失败")
            self.app.show_message(error or "波形读取失败")
            return False
        observer_log.info("打开故障记录 {} · {}".format(self.host, record.name), tag="ftp")
        # Build the window first: printing "已打开" and then failing inside the
        # constructor left the operator with a success message and no window,
        # and the exception itself only reached stderr, which a desktop launch
        # throws away.
        try:
            window = FaultWindow(self.app, path, fault, profile_key=profile_key,
                                 browser=self, downloaded=True)
            window.device_key = (self.host, self.description)
            self.app.desktop.add_child(window)
        except Exception as exc:            # never claim a window that did not open
            observer_log.exception("打开故障记录波形失败 {} · {}".format(
                self.host, record.name), tag="ftp")
            message = "波形窗口打开失败 · {}".format(exc)
            self.status.set_text(message)
            self.app.show_message(message)
            return False
        self.status.set_text("已打开 {}".format(record.name))
        return False

    def close(self):
        MdiChild.close(self)


class FtpSettingsDialog(Gtk.Dialog):
    """Settings: FTP login, where captures go, and the 2 MW model choice."""

    def __init__(self, parent, host, app=None):
        Gtk.Dialog.__init__(self, title="设置 · {}".format(host or "本机"), parent=parent)
        self.host = host
        self.app = app
        self.model_combos = {}
        self.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)
        self.set_default_size(560, 430)
        current = ftp_settings(host) if host else {}
        box = self.get_content_area()
        box.set_border_width(16)
        box.set_spacing(14)

        ftp_card = card("故障记录 FTP", host or "先选一台变频器")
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
        ftp_card.pack_start(grid, False, False, 0)
        feet = Gtk.Label(label="存储卡通常允许匿名只读访问；密码只保存在本机，仅当前用户可读。",
                         xalign=0)
        feet.set_line_wrap(True)
        feet.get_style_context().add_class("card-note")
        ftp_card.pack_start(feet, False, False, 6)
        box.pack_start(ftp_card, False, False, 0)

        save_card = card("本机录波", "结束录波后自动写入")
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.folder = Gtk.Entry()
        self.folder.set_text(str(recording_dir()))
        self.folder.set_hexpand(True)
        pick = Gtk.Button(label="选择…")
        pick.connect("clicked", lambda _b: self.pick_folder())
        line.pack_start(self.folder, True, True, 0)
        line.pack_start(pick, False, False, 0)
        save_card.pack_start(line, False, False, 0)
        note = Gtk.Label(label="录波文件按「机型 日期 时间.scp」命名，可由本程序的“打开”直接查看。",
                         xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("card-note")
        save_card.pack_start(note, False, False, 6)
        box.pack_start(save_card, False, False, 0)

        # The sidebar order belongs to the installation, not to one window.
        tree_card = card("设备树", "左边栏的排列方式")
        self.tree_sort = Gtk.ComboBoxText()
        self.tree_sort.append("serial", "按机位号排序")
        self.tree_sort.append("ip", "按 IP 地址排序")
        self.tree_sort.set_active_id(getattr(app, "tree_sort", "serial") if app else "serial")
        tree_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        label = Gtk.Label(label="排列", xalign=0)
        tree_row.pack_start(label, False, False, 0)
        tree_row.pack_start(self.tree_sort, False, False, 0)
        tree_card.pack_start(tree_row, False, False, 0)
        self.tree_note = Gtk.Label(
            label="刷新或搜到新变频器时，已经打开的那一台不会挪位置。", xalign=0)
        self.tree_note.set_line_wrap(True)
        self.tree_note.get_style_context().add_class("card-note")
        tree_card.pack_start(self.tree_note, False, False, 6)
        box.pack_start(tree_card, False, False, 0)

        # The 2 MW choice belongs here: it is a property of the installation,
        # not of one window, and the standalone dialog hid it two menus deep.
        # 网侧 and 机侧 are the same converter, so one row covers both sides.
        groups = {}
        if app is not None:
            for description in sorted({device.description for device in getattr(app, "devices", ())
                                       if len(profiles_for(device.description)) > 1}):
                choices = profiles_for(description)
                groups.setdefault(tuple(profile.key for profile in choices), []).append(description)
        if groups:
            models = card("机型对应", "网侧与机侧合并为一项")
            grid = Gtk.Grid(column_spacing=10, row_spacing=8)
            for row, (keys, names) in enumerate(sorted(groups.items())):
                choices = [profile for profile in PROFILES if profile.key in keys]
                # Name the row the way the device announces itself, 网侧 and
                # 机侧 together: afe_v2.0 / inu_v2.0.
                label = Gtk.Label(label=" / ".join(sorted(names)), xalign=0)
                combo = Gtk.ComboBoxText()
                for profile in choices:
                    combo.append(profile.key, "{}（{}）".format(profile.label, profile.release))
                combo.set_active_id(app.model_choice.get(names[0], choices[0].key))
                grid.attach(label, 0, row, 1, 1)
                grid.attach(combo, 1, row, 1, 1)
                self.model_combos[tuple(names)] = combo
            models.pack_start(grid, False, False, 0)
            box.pack_start(models, False, False, 0)
        self.show_all()

    def pick_folder(self):
        dialog = Gtk.FileChooserDialog(title="选择录波保存目录", parent=self,
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_buttons("取消", Gtk.ResponseType.CANCEL, "选择", Gtk.ResponseType.OK)
        dialog.set_filename(self.folder.get_text())
        if dialog.run() == Gtk.ResponseType.OK:
            self.folder.set_text(dialog.get_filename())
        dialog.destroy()

    def save(self):
        try:
            port = int(self.port.get_text() or 21)
        except ValueError:
            port = 21
        if self.host:
            remember_ftp(self.host, self.user.get_text().strip() or "anonymous",
                         self.password.get_text(), port)
        folder = self.folder.get_text().strip()
        if folder:
            remember_recording_dir(folder)
        if self.app is not None:
            order = self.tree_sort.get_active_id()
            if order and order != getattr(self.app, "tree_sort", order):
                self.app.set_tree_sort(order)
            for names, combo in self.model_combos.items():
                key = combo.get_active_id()
                if not key:
                    continue
                for description in names:
                    if self.app.model_choice.get(description) != key:
                        self.app.set_model(description, key)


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
        settings = load_settings()
        self.model_choice = dict(settings.get("models", {}))
        # The sidebar order (机位号 or IP) is a property of the installation too.
        self.tree_sort = settings.get("tree_sort", "serial")
        self.interface = None
        self.local_ip = None
        self.searching = False
        self.search_count = 0
        self.discovery_log = []
        self._rebuilding = False
        self.debug_key = None
        self.auto_debug = None
        # Which gateways the operator folded away, and whose debug screen is
        # open: a search that finds a converter must not undo either.
        self.collapsed_gateways = set()
        self.focus_key = None
        self.icons = {"gateway": make_icon("gateway"), "afe": make_icon("afe"), "inu": make_icon("inu")}
        self.actions = {}
        self.selftest_dir = None
        self.selftest_dialog = None
        self.selftest_queue = []
        observer_log.setup(version=APP_VERSION, root=self.root)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(page)
        page.pack_start(self.build_menu(), False, False, 0)
        # A capture or fault record dragged from the file manager opens in the
        # same windows as 文件 → 打开. GTK delivers the URIs to the window when
        # no child claims them.
        self.drag_dest_set(Gtk.DestDefaults.ALL,
                           [Gtk.TargetEntry.new("text/uri-list", 0, 0),
                            Gtk.TargetEntry.new("text/plain", 0, 1)],
                           Gdk.DragAction.COPY)
        self.connect("drag-data-received", self._drop_files)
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
                ("示波器（Scope）", lambda *_: self.open_scope(), None),
                ("-",),
                ("参数对比（Compare）", lambda *_: self.compare_parameters(), None),
                ("下载参数（Download）", lambda *_: self.read_only(), None),
                ("-",),
                ("校时（Adjust）", lambda *_: self.adjust_clock(), None),
                ("网关复位（Reset）", lambda *_: self.gateway_reset(), None))),
            ("其它（Other）", (
                ("关于（About）", lambda *_: self.show_about(), None),
                ("网络适配器（Adapter）", lambda *_: self.choose_adapter(), None),
                ("网络诊断（Diagnose）…", lambda *_: self.diagnose_network(), None),
                ("设置（Settings）…", lambda *_: self.open_settings(), None))),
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
        column.set_expand(True)
        pixbuf = Gtk.CellRendererPixbuf()
        pixbuf.set_property("xpad", 2)
        text = Gtk.CellRendererText()
        text.set_property("xpad", 4)
        # 1.5.0 sized its rows generously; on site the tree is an index, not a
        # reading surface, so it stays tight.
        text.set_property("ypad", 6)
        text.set_property("ellipsize", Pango.EllipsizeMode.END)
        column.set_spacing(8)
        column.pack_start(pixbuf, False)
        column.add_attribute(pixbuf, "pixbuf", 0)
        column.pack_start(text, True)
        # Markup, so the address can sit in the row in a lighter colour. A
        # second cell or column for it either stole the name's width or had
        # its last digit cut by the pane edge.
        column.add_attribute(text, "markup", 1)
        self.tree_view.append_column(column)
        self.tree_view.connect("row-activated", self._tree_activated)
        self.tree_view.connect("button-press-event", self._tree_menu)
        self.tree_view.connect("row-expanded", self._row_expanded)
        self.tree_view.connect("row-collapsed", self._row_collapsed)
        self.tree_view.get_selection().connect("changed", self._tree_selection_changed)
        scroller.add(self.tree_view)
        self.tree_scroller = scroller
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

    def serial_for(self, gateway, description=""):
        """The 机位号 the gateway announced, for the window titles."""
        for device in self.devices:
            if device.gateway != gateway:
                continue
            if description and device.description != description:
                continue
            if device.serial:
                return device.serial
        return ""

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
        if getattr(self, "_folding_focus", False):
            return None
        device = self.selected_device()
        key = (device.gateway, device.description) if device is not None else None
        if key is None:
            # Losing the selection altogether (folding the row that carries it,
            # or clicking empty space) is not a request to close the screen:
            # only picking another converter is.
            focus = getattr(self, "focus_key", None)
            selected = self.selected_key() or ""
            if focus and selected in ("", "gw:" + focus[0]):
                return None
        if key == getattr(self, "debug_key", None):
            return None
        previous = getattr(self, "auto_debug", None)
        self.debug_key = key
        if previous is not None and not previous.removed:
            previous.close()
        self.auto_debug = None
        if key is None:
            self.focus_key = None
            return None
        window = self.open_debug(auto=True)
        self.auto_debug = window
        if window is not None:
            self.focus_key = key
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
        """Keep every search in observer.log, not only its own section."""
        observer_log.log_search(trace, error, devices)

    def search_done(self, devices, error, trace):
        self.searching = False
        # Keep what earlier searches found: one missed broadcast must not make a
        # converter disappear from the tree. A gateway answers both the broadcast
        # and the unicast probe, so the same (gateway, description) can arrive
        # twice in one round — that is what used to show two 网侧 rows under one
        # gateway until a later search happened to deliver only one.
        merged, known = [], set()
        for device in list(devices) + list(self.discovered):
            key = (device.gateway, device.description)
            if key in known:
                continue
            known.add(key)
            merged.append(device)
        self.discovered = tuple(dedupe_devices(merged))
        self.log_search(devices, error, trace)
        self.discovery_log = trace[-40:]
        before = self.devices
        self.merge_devices()
        # Clearing and refilling the tree on every 8-second search makes the
        # sidebar blink. Redraw only when a gateway, a device or its 机位号
        # actually changed.
        if self.devices != before:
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
        self.devices = tuple(dedupe_devices(
            self.discovered,
            [self.manual_devices[key] for key in sorted(self.manual_devices)]))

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

    def _ordered_devices(self):
        """The tree's order: by 机位号 (default) or by IP address.

        A fixed order is what keeps a search from reshuffling the sidebar: a
        newly found converter lands in its own slot instead of pushing the rows
        under the operator's eyes down the list.
        """
        devices = list(self.devices)
        if self.tree_sort == "ip":
            def address(device):
                try:
                    return tuple(int(part) for part in device.gateway.split("."))
                except ValueError:
                    return (999, 999, 999, 999)
            return sorted(devices, key=lambda d: (address(d), d.serial or "", d.description))
        return sorted(devices,
                      key=lambda d: (0 if d.serial else 1, d.serial or d.gateway, d.description))

    def rebuild_tree(self):
        previous = self.selected_key()
        anchor, offset = self._tree_anchor()
        self._rebuilding = True
        self.tree_store.clear()
        gateways = {}
        for device in self._ordered_devices():
            parent = gateways.get(device.gateway)
            if parent is None:
                # The original tree names a gateway by its 机位号 (the serial in
                # 详细信息), not by its IP address; the address now sits in the
                # row itself, in a lighter colour, instead of hiding in a tooltip.
                serial = device.serial or ""
                label = GLib.markup_escape_text(serial if serial else device.gateway)
                if device.gateway:
                    label += ('<span foreground="#9a9aa0" size="small">   {}</span>'
                              .format(GLib.markup_escape_text(device.gateway)))
                hint = "{}　{}".format(serial or "机位号未知", device.gateway)
                parent = self.tree_store.append(None, (self.icons["gateway"], label,
                                                       "gw:" + device.gateway, hint))
                gateways[device.gateway] = parent
            label = "{} {}".format("网侧" if device.description.startswith("afe_") else "机侧",
                                   device.description)
            kind = "afe" if device.description.startswith("afe_") else "inu"
            hint = "{}　{}　{}".format(device.gateway, device.description, device.serial or "")
            self.tree_store.append(parent, (self.icons[kind], GLib.markup_escape_text(label),
                                            "dev:{}|{}".format(device.gateway, device.description),
                                            hint))
        # A search that finds another converter rebuilds the tree; expanding
        # every gateway here is what made a folded sidebar open by itself.
        for gateway, row in gateways.items():
            path = self.tree_store.get_path(row)
            if "gw:" + gateway in self.collapsed_gateways:
                self.tree_view.collapse_row(path)
            else:
                self.tree_view.expand_row(path, False)
        self._rebuilding = False
        self._restore_tree_anchor(anchor, offset)
        self.restore_selection(previous)
        self._auto_debug()

    # -- keeping the sidebar still ---------------------------------------
    def _tree_anchor(self):
        """The row at the top of the sidebar plus how far it is scrolled in."""
        column = self.tree_view.get_column(0)
        if column is None or not len(self.tree_store):
            return None, 0.0
        adjustment = self.tree_scroller.get_vadjustment()
        value = adjustment.get_value()
        hit = self.tree_view.get_path_at_pos(1, int(value) + 2)
        if hit is None:
            return None, 0.0
        path = hit[0]
        area = self.tree_view.get_background_area(path, column)
        return self.tree_store[path][2], value - area.y

    def _restore_tree_anchor(self, key, offset):
        if key is None:
            return
        self._pending_tree_anchor = (key, offset)
        # High idle runs before GTK's redraw (priority 120), so the sidebar is
        # placed while it is still being laid out instead of flashing the top.
        GLib.idle_add(self._apply_tree_anchor, priority=GLib.PRIORITY_HIGH_IDLE)

    def _apply_tree_anchor(self):
        pending = getattr(self, "_pending_tree_anchor", None)
        if pending is None:
            return False
        key, offset = pending
        column = self.tree_view.get_column(0)
        adjustment = self.tree_scroller.get_vadjustment()
        found = []

        def walk(model, path, _iterator):
            if model[path][2] == key:
                found.append(path.copy())
                return True
            return False

        self.tree_store.foreach(walk)
        if not found or column is None:
            self._pending_tree_anchor = None
            return False
        area = self.tree_view.get_background_area(found[0], column)
        upper = max(0.0, adjustment.get_upper() - adjustment.get_page_size())
        value = max(0.0, min(area.y + offset, upper))
        adjustment.set_value(value)
        if abs(adjustment.get_value() - value) < 1.0:
            self._pending_tree_anchor = None
        return False


    def select_key(self, key):
        """Select ``key`` and report whether its row is actually on screen."""
        found = []

        def walk(model, path, _iterator):
            if model[path][2] == key:
                found.append(path.copy())
                return True
            return False

        self.tree_store.foreach(walk)
        if not found or not self.row_visible(found[0]):
            return False
        self.tree_view.get_selection().select_path(found[0])
        return True

    def row_visible(self, path):
        """A row inside a folded gateway is in the model but not on screen."""
        parent = path.copy()
        while parent.get_depth() > 1:
            if not parent.up():
                return False
            if not self.tree_view.row_expanded(parent):
                return False
        return True

    def restore_selection(self, key):
        """Keep the selection on screen, folding it up to the gateway if needed."""
        candidates = [key]
        focus = getattr(self, "focus_key", None)
        if focus:
            candidates.append("dev:{}|{}".format(*focus))
            candidates.append("gw:" + focus[0])
        for candidate in candidates:
            if candidate and self.select_key(candidate):
                return True
        return False

    def _row_collapsed(self, view, iterator, path):
        if getattr(self, "_rebuilding", False):
            return
        key = self.tree_store[iterator][2]
        self.collapsed_gateways.add(key)
        focus = getattr(self, "focus_key", None)
        if focus and key == "gw:" + focus[0]:
            # Folding the gateway hides the machine's row and GTK drops the
            # selection with it; the mark moves up to the gateway itself.
            view.get_selection().select_path(path)

    def _row_expanded(self, view, iterator, path):
        if getattr(self, "_rebuilding", False):
            return
        key = self.tree_store[iterator][2]
        self.collapsed_gateways.discard(key)
        focus = getattr(self, "focus_key", None)
        if focus and key == "gw:" + focus[0]:
            self.select_key("dev:{}|{}".format(*focus))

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
            # The custom list used to be built and then dropped: it was never
            # put on the desktop, which is why the menu appeared to do nothing.
            window = CustomListWindow(self, session)
            window.device_key = (session.gateway, session.description)
            self.desktop.add_child(window)
            return window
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
        # Observer15/20 ship 调试界面 and 电气测试界面 as separate DBGs; open the
        # debug one and carry the electrical-test layout along as the other
        # two pages of the same window.
        debug_layouts = [path for path in layouts if "电气" not in path.stem] or layouts
        test_layouts = [path for path in layouts if "电气" in path.stem]
        preferred = [path for path in debug_layouts if "调试" in path.stem] or debug_layouts
        window = DebugWindow(self, device.gateway, device.description, preferred[0],
                             test_layouts[0] if test_layouts else None)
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

    def open_settings(self):
        """Global settings: FTP, recording folder and the 2 MW model choice."""
        device = self.selected_device()
        host = device.gateway if device else (self.devices[0].gateway if self.devices else None)
        dialog = FtpSettingsDialog(self, host, app=self)
        if dialog.run() == Gtk.ResponseType.OK:
            dialog.save()
            self.show_message("设置已保存" + (" · {}".format(host) if host else ""))
        dialog.destroy()

    def configure_ftp(self):
        self.open_settings()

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

    def _drop_files(self, _widget, _context, _x, _y, data, info, _time):
        """Open files dropped from the desktop file manager (drag-and-drop)."""
        paths = []
        if info == 0:
            try:
                uris = data.get_uris() or ()
            except (AttributeError, TypeError):
                uris = ()
            for uri in uris:
                try:
                    found, _host = GLib.filename_from_uri(uri)
                except (TypeError, GLib.Error):
                    continue
                if found:
                    paths.append(Path(found))
        else:
            text = data.get_text() or ""
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("file://"):
                    try:
                        found, _host = GLib.filename_from_uri(line)
                    except (TypeError, GLib.Error):
                        continue
                    line = found or ""
                if line:
                    paths.append(Path(line))
        for path in paths:
            if path.is_dir():
                continue
            observer_log.info("拖放打开 {}".format(path), tag="ui")
            self.open_path(path)
        return True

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
        self.show_message("参数下载还没有抓包依据，为避免误写参数暂不实现。")

    # -- system commands -------------------------------------------------
    def system_target(self, device):
        """The 机侧 side of the same converter.

        Every system command in the field captures (校时, 网关复位, 复位 and the
        control-mode writes) was addressed to device 2, the INU side, even when
        the operator had the AFE side selected; the clock itself is shared, as
        both sides publish the same tag 9. Keep that addressing so the frames
        match the ones the original program sends.
        """
        if device is None:
            return None
        sibling = _sibling_description(device.description)
        for candidate in self.devices:
            if candidate.gateway == device.gateway and candidate.description == sibling:
                return candidate
        return device

    def adjust_clock(self):
        """工具 → 校时：write the PC clock into the gateway's three time words."""
        target = self.system_target(self.selected_device())
        if target is None:
            self.show_message("先在设备树里选中一台变频器，再校时。")
            return
        words = clock_words()
        items = tuple(zip(SYSTEM_CLOCK, words))
        self.send_items(target, items, "校时（{}）".format(
            "{}:{:02d}:{:02d} {:d}-{:02d}-{:02d}".format(
                (words[1] >> 8) & 0xFF, (words[0] >> 8) & 0xFF, words[0] & 0xFF,
                1900 + ((words[2] >> 8) & 0xFF), (words[2] & 0xFF) + 1, (words[1] >> 8) & 0xFF)))

    def gateway_reset(self):
        """工具 → 网关复位：the system register the original program writes."""
        target = self.system_target(self.selected_device())
        if target is None:
            self.show_message("先在设备树里选中一台变频器，再执行网关复位。")
            return
        self.send_items(target, ((SYSTEM_GATEWAY_RESET, 1),), "网关复位")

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

    def set_tree_sort(self, order):
        """Sidebar order: 'serial' (机位号) or 'ip'. Persisted and applied now."""
        if order not in ("serial", "ip") or order == getattr(self, "tree_sort", None):
            return
        self.tree_sort = order
        data = load_settings()
        data["tree_sort"] = order
        try:
            save_settings(data)
        except OSError:
            pass
        self.rebuild_tree()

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
        queue(300, lambda: self._st_view("test"))
        queue(900, lambda: self._st_shot("04b-调试界面-电气测试"))
        queue(300, lambda: self._st_view("test_schematic"))
        queue(900, lambda: self._st_shot("04c-调试界面-电气测试原图"))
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

    def _st_view(self, wanted):
        window = getattr(self, "last_debug", None)
        if window is None:
            return
        for name, button in window.view_buttons:
            if name == wanted:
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
        # Show the selected-channel style in the screenshot: it is the state
        # the operator works in when zooming one trace.
        if scope.channel_lists:
            listing = scope.channel_lists[0]
            row = listing.get_row_at_index(0)
            if row is not None:
                listing.select_row(row)
        # Capture one block so the screenshot shows the drive-side sine, not
        # an empty grid.
        scope.start_recording()

    def _st_quit(self):
        Gtk.main_quit() if not self.get_application() else self.get_application().quit()


class CustomListWindow(MdiChild):
    def __init__(self, app, session):
        self.app = app
        self.session = session
        self.target = []
        serial = getattr(session.device, "serial", "") or ""
        title = window_title("自定义列表", serial, session.gateway, session.description)
        MdiChild.__init__(self, app.desktop, title, 820, 500)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.get_style_context().add_class("toolbar")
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
        panes = SplitColumns(fraction=0.5)
        self.source = ItemGrid(compact=True)
        self.source.family = session.family
        self.source.fill(session.definition.variables)
        target_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.target_grid = ItemGrid(compact=True)
        self.target_grid.family = session.family
        target_name = Gtk.Label(label="自定义列表", xalign=0)
        target_name.get_style_context().add_class("card-title")
        target_name.set_margin_start(10)
        target_name.set_margin_top(6)
        target_name.set_margin_bottom(6)
        target_box.pack_start(target_name, False, False, 0)
        target_box.pack_start(self.target_grid, True, True, 0)
        source_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        source_name = Gtk.Label(label="原始列表", xalign=0)
        source_name.get_style_context().add_class("card-title")
        source_name.set_margin_start(10)
        source_name.set_margin_top(6)
        source_name.set_margin_bottom(6)
        source_box.pack_start(source_name, False, False, 0)
        source_box.pack_start(self.source, True, True, 0)
        panes.pack_start(source_box, True, True, 0)
        panes.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        panes.pack_start(target_box, False, False, 0)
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
        # Kylin/UKUI can export the menu bar to the shell (appmenu-gtk), which
        # leaves the in-window bar visible but inert — the symptom the operator
        # reported as "菜单打开无任何反应". Keep the menus in this window.
        try:
            Gtk.Settings.get_default().set_property("gtk-shell-shows-menubar", False)
        except (TypeError, AttributeError):
            pass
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
