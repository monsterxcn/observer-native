#!/usr/bin/env python3
"""Render the MDI debug window and report the four corner pixels.

Run headless:  xvfb-run -a python3 _devtest/corner_probe.py
"""

from pathlib import Path
import os
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

import observer_ui  # noqa: E402
from observer_link import DiscoveredDevice  # noqa: E402
from profiles import profile_dir  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "software"


def pump(times=40):
    for _ in range(times):
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)


def probe(name, window, widget):
    pump()
    toplevel = widget.get_toplevel()
    gdk_window = toplevel.get_window()
    width = toplevel.get_allocated_width()
    height = toplevel.get_allocated_height()
    pixbuf = Gdk.pixbuf_get_from_window(gdk_window, 0, 0, width, height)
    data = pixbuf.get_pixels()
    rowstride = pixbuf.get_rowstride()
    channels = pixbuf.get_n_channels()

    def pixel(x, y):
        offset = y * rowstride + x * channels
        return tuple(data[offset:offset + 3])

    frame = widget.frame
    coords = frame.translate_coordinates(toplevel, 0, 0)
    left, top = coords[-2:]
    fw = frame.get_allocated_width()
    fh = frame.get_allocated_height()
    print(name, "toplevel", width, height, "frame at", left, top, "size", fw, fh)
    for label, (x, y) in (
            ("window top-left", (left, top)),
            ("window top-right", (left + fw - 1, top)),
            ("window bottom-left", (left, top + fh - 1)),
            ("window bottom-right", (left + fw - 1, top + fh - 1)),
            ("corner+3,+3", (left + 3, top + 3)),
            ("corner+3,-3", (left + 3, top + fh - 4)),
            ("corner+8,-8", (left + 8, top + fh - 9)),
            ("desktop", (left - 6, top + fh // 2))):
        print("  ", label, (x, y), pixel(max(0, x), max(0, y)))
    out = HERE / "corner-{}.png".format(name)
    pixbuf.savev(str(out), "png", [], [])
    print("   saved", out)


def main():
    app = Gtk.Application(application_id="local.test.corners")
    app.register(None)
    view = observer_ui.ObserverWindow(app, ROOT)
    # Paint the MDI area red so a cut corner is unmistakable in the pixels:
    # the theme's surface and the desktop are the same off-white otherwise.
    provider = Gtk.CssProvider()
    provider.load_from_data(b".mdi-area { background-color: #ff0000; }")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
    view.set_default_size(1000, 700)
    view.show_all()
    pump()

    device = DiscoveredDevice("10.9.0.2", "afe_v3.20", 3, 32, "BZ01", "1.01d", None)
    profile = next(item for item in __import__("profiles").PROFILES
                   if item.key == "sishui-2mw")
    layout = profile_dir(ROOT, profile) / "debug" / "调试界面V20.dbg"
    debug = observer_ui.DebugWindow(view, device.gateway, device.description, layout)
    view.desktop.add_child(debug)
    pump()
    probe("debug", view, debug)

    scope = observer_ui.ScopeWindow(view, device.gateway, device.description)
    view.desktop.add_child(scope)
    pump()
    probe("scope", view, scope)
    return 0


if __name__ == "__main__":
    sys.exit(main())
