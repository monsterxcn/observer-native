#!/usr/bin/env python3
"""Drive the real debug window against a simulated gateway.

Confirms that pressing 复位 / 本地控制 / 远程控制 in the port builds the frame
the original program sends and that the gateway's echo comes back.
"""
import socket
import sys
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import gateway_sim  # noqa: E402
import observer_link  # noqa: E402
import observer_ui  # noqa: E402
from profiles import PROFILES, profile_dir  # noqa: E402

GATEWAY = "127.0.0.1"
SW = ROOT / "software"
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not condition:
        failures.append(name)


def main():
    profile = next(item for item in PROFILES if item.key == "phase3-2mw")
    sides = {}
    for index, side in enumerate(("afe", "inu")):
        sides[side] = gateway_sim.Side(SW, profile, side, 3 + index,
                                       "XZ28" if side == "afe" else "XZ29", "1.01c")
    inu = sides["inu"]

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", 8091))

    def serve():
        while True:
            data, _anc, _flags, source = sock.recvmsg(2048, 256)
            if len(data) < 12 or not int.from_bytes(data[2:4], "little") & 0x8000:
                continue
            device_id = int.from_bytes(data[4:6], "little")
            opcode = int.from_bytes(data[6:8], "little")
            for side in sides.values():
                if side.device_id != device_id:
                    continue
                if opcode == 2:
                    side.write(data)
                    echo = bytearray(data)
                    echo[3] &= 0x7F
                    sock.sendto(bytes(echo), source)
                else:
                    sock.sendto(side.reply(data), source)
                break

    threading.Thread(target=serve, daemon=True).start()

    # No modal dialogs in an automated run: confirm every command.
    class AutoConfirm:
        def __init__(self, *args, **kwargs):
            self.items = args[3]
            self.packet = args[4]

        def run(self):
            return Gtk.ResponseType.OK

        def destroy(self):
            pass

    observer_ui.CommandConfirmDialog = AutoConfirm
    reports = []

    def fake_report(_self, label, items, request, reply, error):
        reports.append((label, error, request, reply))
        return False

    observer_ui.DebugWindow.report = fake_report

    app = Gtk.Application(application_id="cn.longyuan.observer.cmdtest")
    result = {"done": False, "window": None, "debug": None}

    def activate(application):
        window = observer_ui.ObserverWindow(application, str(SW))
        window.set_default_size(1200, 780)
        window.show_all()
        device = observer_link.DiscoveredDevice(GATEWAY, inu.description, inu.device_id,
                                              inu.family, inu.serial, inu.firmware, None)
        window.add_manual_devices([device])
        window.rebuild_tree()
        result["window"] = window

        layout = sorted((profile_dir(SW, profile) / "debug").glob("*.dbg"))[0]
        debug = observer_ui.DebugWindow(window, GATEWAY, inu.description, layout)
        window.desktop.add_child(debug) if hasattr(window.desktop, "add_child") else None
        result["debug"] = debug

        def run():
            debug.dispatch_command(inu.description, 0xB802, "复位", 1)
            time.sleep(1.2)
            debug.dispatch_command(inu.description, 0x1082, "远程控制", 1)
            time.sleep(1.2)
            debug.dispatch_command(inu.description, 0x1082, "本地控制", 0)
            time.sleep(1.2)
            result["done"] = True
            return False

        GLib.timeout_add(300, run)

    app.connect("activate", activate)
    GLib.timeout_add(12000, lambda: (app.quit(), False)[1])
    app.run([])

    writes = getattr(inu, "writes", [])
    print("reports:", [(label, error) for label, error, _rq, _rp in reports])
    check("every command was confirmed", all(error is None for _l, error, _rq, _rp in reports),
          str([(label, error) for label, error, _rq, _rp in reports]))
    check("three commands were sent", len(reports) == 3, str(len(reports)))
    print("writes:", [(hex(a), v) for a, v in writes])
    check("reset button reached the gateway", (0xB802, 1) in writes)
    check("remote control reached the gateway", writes.count((0x1082, 1)) >= 1)
    check("local control reached the gateway", (0x1082, 0) in writes)
    check("gateway register state", inu.values.get(0xB802) == 1 and inu.values.get(0x1082) == 0)
    print("failures:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
