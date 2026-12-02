#!/usr/bin/env python3
"""Loopback protocol check: simulated gateway + the shipped client code."""
import socket
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, "/mnt/e/Monstx/Desktop/工作/SCADA改造/龙源变频器Observer/_work/tools")

import gateway_sim  # noqa: E402
import observer_link  # noqa: E402

GATEWAY = sys.argv[1] if len(sys.argv) > 1 else "172.27.219.140"
SOURCE = sys.argv[2] if len(sys.argv) > 2 else GATEWAY


def main():
    if "--external" not in sys.argv:
        sim = gateway_sim.Gateway(GATEWAY, SOURCE)
        sim.sock.settimeout(0.2)
        thread = threading.Thread(target=sim.run, daemon=True)
        thread.start()
        time.sleep(0.3)

    devices = observer_link.discover_devices(timeout=1.2, trace=lambda line: print("trace:", line))
    print("discovered", len(devices))
    for device in devices:
        print(" ", device.gateway, device.description, device.family, device.serial, device.firmware)
    if not devices:
        return 1
    device = devices[0]
    values, family = observer_link.read_variables(
        device.gateway, device.description, [0x1800, 0x1801, 0x1802], device=device)
    print("read", family, {hex(key): hex(value) for key, value in values.items()})
    values, family = observer_link.read_variables(
        device.gateway, device.description, list(range(0x1800, 0x1800 + 300)), device=device)
    print("batch", len(values), "of 300")
    return 0


if __name__ == "__main__":
    sys.exit(main())
