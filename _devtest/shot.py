#!/usr/bin/env python3
"""Grab the X root window into a PNG file for UI self-tests."""
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk  # noqa: E402

path = sys.argv[1]
root = Gdk.get_default_root_window()
width, height = root.get_width(), root.get_height()
pixbuf = Gdk.pixbuf_get_from_window(root, 0, 0, width, height)
pixbuf.savev(path, "png", [], [])
print("saved", path, width, height)
