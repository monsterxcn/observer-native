#!/usr/bin/env python3
"""Sidebar behaviour: fold state, address column, and the marked row.

Runs headless:  DISPLAY=:99 python3 _devtest/test_sidebar.py

The tree is rebuilt on every discovery reply. These checks pin the three
things that rebuild used to destroy: a gateway the operator folded, the
address that used to live in a tooltip, and the mark on the machine whose
debug screen is open.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib  # noqa: E402

import observer_link  # noqa: E402
import observer_ui  # noqa: E402

SW = ROOT / "software"
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not condition:
        failures.append(name)


def pump():
    for _ in range(400):
        if not Gtk.main_iteration_do(False):
            break


def key_of(window):
    model, row = window.tree_view.get_selection().get_selected()
    return model[row][2] if row is not None else None


def gateway_row(window, gateway):
    found = []

    def walk(model, path, iterator):
        if model[path][2] == "gw:" + gateway:
            found.append(model.get_path(iterator))
            return True
        return False

    window.tree_store.foreach(walk)
    return found[0] if found else None


def main():
    app = Gtk.Application(application_id="cn.longyuan.observer.sidebar")
    result = {"failures": failures}

    def activate(application):
        window = observer_ui.ObserverWindow(application, str(SW))
        window.set_default_size(1200, 760)
        window.show_all()
        devices = [
            observer_link.DiscoveredDevice("10.1.50.65", "afe_v3.15", 3, 32, "XZ28", "1.0", None),
            observer_link.DiscoveredDevice("10.1.50.65", "inu_v3.15", 2, 32, "XZ28", "1.0", None),
            observer_link.DiscoveredDevice("10.1.51.90", "afe_v2.0", 3, 16, "XZ31", "1.0", None),
        ]
        window.add_manual_devices(devices)
        pump()

        # The address is in the row itself, not only in a tooltip.
        gateway = gateway_row(window, "10.1.50.65")
        check("gateway row exists", gateway is not None)
        model = window.tree_store
        check("the row text carries the IP",
              "10.1.50.65" in model[gateway][1], repr(model[gateway][1]))
        check("the IP is drawn in a lighter colour",
              "10.1.50.65</span>" in model[gateway][1], repr(model[gateway][1]))
        check("tooltip column is still the hint",
              "10.1.50.65" in model[gateway][3], repr(model[gateway][3]))

        # A compact row: 1.5.0 measured 40/43 px here, the target is lower.
        rect = window.tree_view.get_background_area(gateway, window.tree_view.get_column(0))
        check("gateway row is compact", rect.height <= 34, "h=%d" % rect.height)
        child = model.iter_children(model.get_iter(gateway))
        child_rect = window.tree_view.get_background_area(
            model.get_path(child), window.tree_view.get_column(0))
        check("device row is compact", child_rect.height <= 37, "h=%d" % child_rect.height)

        # Opening a debug screen marks the machine.
        window.select_key("dev:10.1.50.65|inu_v3.15")
        pump()
        check("debug screen opened for the device",
              getattr(window, "auto_debug", None) is not None)
        check("focus follows the open screen",
              getattr(window, "focus_key", None) == ("10.1.50.65", "inu_v3.15"),
              repr(getattr(window, "focus_key", None)))

        # Folding the gateway keeps the mark and the screen.
        open_window = window.auto_debug
        window.tree_view.collapse_row(gateway)
        pump()
        check("folded row is still folded",
              not window.tree_view.row_expanded(gateway))
        check("the gateway takes the mark", key_of(window) == "gw:10.1.50.65",
              repr(key_of(window)))
        check("the debug screen stays open",
              open_window is not None and not open_window.removed)
        check("the device row is off screen",
              not window.row_visible(window.tree_store.get_path(child)))

        # A discovery reply rebuilds the tree: the fold must survive it.
        window.rebuild_tree()
        pump()
        check("rebuild keeps the gateway folded",
              not window.tree_view.row_expanded(gateway_row(window, "10.1.50.65")))
        check("rebuild keeps the other gateway open",
              window.tree_view.row_expanded(gateway_row(window, "10.1.51.90")))
        check("rebuild keeps the mark", key_of(window) == "gw:10.1.50.65",
              repr(key_of(window)))
        check("rebuild keeps the debug screen",
              window.auto_debug is not None and not window.auto_debug.removed)

        # Unfolding puts the mark back on the machine.
        window.tree_view.expand_row(gateway_row(window, "10.1.50.65"), False)
        pump()
        check("expanding restores the device row",
              key_of(window) == "dev:10.1.50.65|inu_v3.15", repr(key_of(window)))
        check("expanding keeps the debug screen",
              window.auto_debug is not None and not window.auto_debug.removed)

        # Folding a gateway nobody is working on must not steal the mark.
        window.tree_view.collapse_row(gateway_row(window, "10.1.51.90"))
        pump()
        check("an unrelated fold leaves the mark alone",
              key_of(window) == "dev:10.1.50.65|inu_v3.15", repr(key_of(window)))
        print("failures:", failures)
        application.quit()

    app.connect("activate", activate)
    GLib.timeout_add(30000, lambda: (app.quit(), False)[1])
    app.run([])
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
