#!/usr/bin/env python3
"""Write frames checked byte for byte against the 2026-12-03 field captures.

Every expected value here is a datagram captured from the original program; if
the builder drifts, one of these comparisons fails.
"""
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import observer_link  # noqa: E402
from observer_link import (DiscoveredDevice, clock_words, parse_clock,  # noqa: E402
                           parse_write_reply, write_request)

failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not condition:
        failures.append(name)


def device(family, device_id=2, address="10.1.51.177"):
    return DiscoveredDevice(address, "inu_v2.0" if family == 16 else "inu_v3.15",
                            device_id, family, "XZ28", "1.01d", None)


# --- 校时, 三期 2 MW (family 16, v2.0): 14:27:47 ---------------------------
moment = datetime(2026, 12, 3, 14, 27, 47)
frame = write_request(0x0131, device(16), ((0x0010, 0x1B2F), (0x0011, 0x030E), (0x0012, 0x7E0B)))
check("clock frame v2.0 matches capture a",
      frame.hex() == "3101109002000200" + "1000" + "2f1b" + "1100" + "0e03" + "1200" + "0b7e",
      frame.hex())
check("clock words v2.0", clock_words(moment) == (0x1B2F, 0x030E, 0x7E0B),
      str(tuple(hex(word) for word in clock_words(moment))))

# --- 校时, 三期 1.5 MW (family 32, v3.15): 14:30:22 -----------------------
moment = datetime(2026, 12, 3, 14, 30, 22)
frame = write_request(0x0199, device(32), tuple(zip((0x0010, 0x0011, 0x0012), clock_words(moment))))
check("clock frame v3.15 matches capture b",
      frame.hex() == "990116a002000200" + "1000" + "161e0000" + "1100" + "0e030000"
      + "1200" + "0b7e0000", frame.hex())

# --- 校时, 二期 2 MW (family 16): 14:40:20 --------------------------------
moment = datetime(2026, 12, 3, 14, 40, 20)
frame = write_request(0x4626, device(16, address="10.1.50.83"),
                      tuple(zip((0x0010, 0x0011, 0x0012), clock_words(moment))))
check("clock frame 二期 matches capture c",
      frame.hex() == "2646109002000200" + "1000" + "1428" + "1100" + "0e03" + "1200" + "0b7e",
      frame.hex())

# --- 网关复位 (system register 0x0002 = 1), family 16 ---------------------
frame = write_request(0x4EBF, device(16, address="10.1.50.83"), ((observer_link.SYSTEM_GATEWAY_RESET, 1),))
check("gateway reset frame matches capture c", frame.hex() == "bf4e089002000200" + "0200" + "0100",
      frame.hex())

# --- 网关复位, family 32 (三期 1.5 MW, .177) ------------------------------
frame = write_request(0x0243, device(32), ((0x0002, 1),))
check("gateway reset frame matches capture b",
      frame.hex() == "43020aa002000200" + "0200" + "01000000", frame.hex())

# --- 本地控制 / 远程控制: ParTQControlMode -> 0x1082 -----------------------
for sequence, value, expected in ((0x9D86, 0, "869d089002000200" + "8210" + "0000"),
                                  (0xA641, 1, "41a6089002000200" + "8210" + "0100")):
    frame = write_request(sequence, device(16, address="10.1.50.90"), ((0x1082, value),))
    check("control mode {} matches capture".format(value), frame.hex() == expected, frame.hex())

# --- 复位: 0x9000 = 1 (v2.0 INU button) -----------------------------------
frame = write_request(0x1248, device(16, address="10.1.50.90"), ((0x9000, 1),))
check("reset frame matches capture e", frame.hex() == "4812089002000200" + "0090" + "0100", frame.hex())

# --- the reply the gateway sends is the frame with 0x8000 cleared ---------
frame = write_request(0x0131, device(16), ((0x0010, 0x1B2F), (0x0011, 0x030E), (0x0012, 0x7E0B)))
echo = bytearray(frame)
echo[3] &= 0x7F
check("echo accepted", parse_write_reply(bytes(echo), 0x0131, device(16),
                                         ((0x0010, 0x1B2F), (0x0011, 0x030E), (0x0012, 0x7E0B))))
check("truncated echo rejected", not parse_write_reply(bytes(echo[:-1]), 0x0131, device(16),
                                                       ((0x0010, 0x1B2F), (0x0011, 0x030E), (0x0012, 0x7E0B))))
check("wrong value rejected", not parse_write_reply(bytes(echo), 0x0131, device(16),
                                                    ((0x0010, 0x1B2F), (0x0011, 0x030E), (0x0012, 0x7E0C))))

# --- clock round trip and month/year bounds -------------------------------
for moment in (datetime(2026, 1, 1, 0, 0, 0), datetime(2026, 12, 31, 23, 59, 59),
               datetime(2027, 3, 5, 9, 8, 7)):
    words = clock_words(moment)
    minute, second, day, hour, month, year = parse_clock(words)
    check("clock round trip {}".format(moment.isoformat()),
          (minute, second, day, hour, month, year) ==
          (moment.minute, moment.second, moment.day, moment.hour, moment.month, moment.year),
          str(parse_clock(words)))

# --- rejected input -------------------------------------------------------
for name, items in (("empty", ()), ("address too large", ((0x10000, 1),)),
                    ("value too large", ((0x9000, 0x10000),))):
    try:
        write_request(1, device(16), items)
    except ValueError:
        check("rejects " + name, True)
    else:
        check("rejects " + name, False)

print("failures:", failures)
sys.exit(1 if failures else 0)
