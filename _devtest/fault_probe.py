#!/usr/bin/env python3
"""Open a real FLT record in the fault window and report any exception.

Run headless:  xvfb-run -a python3 _devtest/fault_probe.py <file.flt> [profile]
"""

from pathlib import Path
import os
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import observer_data  # noqa: E402
import observer_ui  # noqa: E402
from observer_ftp import FaultRecord  # noqa: E402
from profiles import profile_dir  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "software"


def pump(times=30):
    for _ in range(times):
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)


def main():
    path = Path(sys.argv[1]).resolve()
    profile = sys.argv[2] if len(sys.argv) > 2 else "xiaoao-2mw"
    app = Gtk.Application(application_id="local.test.fault")
    app.register(None)
    view = observer_ui.ObserverWindow(app, ROOT)
    view.set_default_size(1000, 700)
    view.show_all()
    pump()

    definition = None
    try:
        from profiles import PROFILES, device_file
        chosen = next(p for p in PROFILES if p.key == profile)
        definition = observer_data.load_device(device_file(ROOT, chosen, "inu"))
    except Exception:
        traceback.print_exc()

    fault = observer_data.load_fault(path, definition)
    print("fault:", fault.device, fault.code, "channels", len(fault.channels),
          "points", len(fault.samples[0]) if fault.samples else 0)
    for name, unit, samples in zip(fault.channels, fault.units, fault.samples):
        first = list(samples[:4])
        print("  {!r:<24} unit={!r:<8} first={} min={} max={}".format(
            name, unit, first, min(samples), max(samples)))

    record = FaultRecord("inu", path.name, "", fault.timestamp, fault.code, path)
    try:
        window = observer_ui.FaultWindow(view, path, fault, profile_key=profile, browser=None)
        view.desktop.add_child(window)
        pump()
        print("FaultWindow built OK")
    except Exception:
        print("FaultWindow FAILED:")
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
