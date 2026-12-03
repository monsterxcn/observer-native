#!/usr/bin/env python3
"""Loopback check: the real client code writes to the simulated gateway."""
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import gateway_sim  # noqa: E402
import observer_link  # noqa: E402
from profiles import PROFILES, device_file  # noqa: E402

GATEWAY = "127.0.0.1"
failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not condition:
        failures.append(name)


def main():
    profile = next(item for item in PROFILES if item.key == "phase3-2mw")
    sides = {}
    for index, side in enumerate(("afe", "inu")):
        sides[side] = gateway_sim.Side(ROOT / "software", profile, side, 3 + index,
                                       "XZ28" if side == "afe" else "XZ29", "1.01c")
    inu = sides["inu"]

    connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    connection.bind(("", 8091))

    def serve():
        while True:
            data, _anc, _flags, source = connection.recvmsg(2048, 256)
            if len(data) == 16 and data[4:8] == gateway_sim.DISCOVERY_PREFIX:
                sequence = int.from_bytes(data[:2], "little")
                local = socket.inet_aton(GATEWAY)
                for side in sides.values():
                    connection.sendto(side.announcement(sequence, local), source)
                continue
            if not (len(data) >= 12 and int.from_bytes(data[2:4], "little") & 0x8000):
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
                    connection.sendto(bytes(echo), source)
                else:
                    connection.sendto(side.reply(data), source)
                break

    threading.Thread(target=serve, daemon=True).start()
    time.sleep(0.2)

    # The discovery path is covered by protocol_test.py; here the device is
    # handed over directly so the write path is what this test exercises.
    device = observer_link.DiscoveredDevice(GATEWAY, inu.description, inu.device_id,
                                            inu.family, inu.serial, inu.firmware, None)
    check("simulated INU is family 32", device.family == 32, str(device))

    # 校时
    moment = datetime(2026, 12, 3, 14, 30, 22)
    items = tuple(zip(observer_link.SYSTEM_CLOCK, observer_link.clock_words(moment)))
    request, reply, _device = observer_link.write_variables(
        GATEWAY, device.description, items, device=device)
    check("clock frame sent", request.hex().startswith("1000") or len(request) == 26, request.hex())
    check("gateway echoed the clock frame", reply == observer_link.echo_of(request), reply.hex())
    written = inu.values
    check("clock registers stored",
          (written[0x0010], written[0x0011], written[0x0012]) ==
          (0x1E16, 0x030E, 0x7E0B),
          str([hex(written[address]) for address in (0x0010, 0x0011, 0x0012)]))

    # 本地控制 / 远程控制
    observer_link.write_variables(GATEWAY, device.description, ((0x1082, 1),), device=device)
    check("remote control stored", inu.values[0x1082] == 1, str(inu.values.get(0x1082)))
    observer_link.write_variables(GATEWAY, device.description, ((0x1082, 0),), device=device)
    check("local control stored", inu.values[0x1082] == 0, str(inu.values.get(0x1082)))

    # 复位 and 网关复位
    observer_link.write_variables(GATEWAY, device.description, ((0xB802, 1),), device=device)
    check("reset button stored", inu.values[0xB802] == 1)
    observer_link.write_variables(GATEWAY, device.description,
                                  ((observer_link.SYSTEM_GATEWAY_RESET, 1),), device=device)
    check("gateway reset stored", inu.values[observer_link.SYSTEM_GATEWAY_RESET] == 1)

    # A silent gateway must be reported, not treated as success.
    silent = observer_link.DiscoveredDevice("127.0.0.2", device.description, device.device_id,
                                            device.family, device.serial, device.firmware, None)
    try:
        observer_link.write_variables("127.0.0.2", device.description, ((0x1082, 1),),
                                      device=silent, timeout=0.4)
    except ValueError as error:
        check("silent gateway raises", "没有回显" in str(error), str(error))
    else:
        check("silent gateway raises", False)

    print("failures:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
