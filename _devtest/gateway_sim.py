#!/usr/bin/env python3
"""A fake Observer gateway for the UI self-test.

Answers discovery broadcasts on UDP 8091 and every read request with values
encoded from the real `.dev` definitions, so the ported program can be driven
without a wind turbine on the desk.

    python3 gateway_sim.py --profiles-root /path/to/software [--profile phase3-15mw]
"""

import argparse
import math
from pathlib import Path
import socket
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from profiles import PROFILES, device_file, profile_dir  # noqa: E402
from observer_data import load_debug, load_device  # noqa: E402
import observer_scope  # noqa: E402

ALLOCATION_UNITS = struct.Struct("<HH")
DISCOVERY_PREFIX = b"\x01\x00\x00\x00"
IP_PKTINFO = 8
VERBOSE = False


def _destination(ancdata):
    """The local address a datagram was sent to, from IP_PKTINFO."""
    for level, kind, payload in ancdata:
        if level == socket.IPPROTO_IP and kind == IP_PKTINFO and len(payload) >= 12:
            return socket.inet_ntoa(payload[8:12])
    return None

# Engineering values the screen should show; everything else is synthesised.
TARGETS = {
    "mpr_ugqp_flt": 120.3,
    "mpr_zhuansu": 39.21,
    "npr_uglp_rms": 75.16,
    "mpr_GridPower": 106.0,
    "mpr_GridRepower": 106.2,
    "npr_udc_sample": 31.08,
    "npr_ibdp_flt": 40.39,
    "npr_ibqp_flt": 40.77,
    "mpr_ibdp_flt": 76.26,
    "mpr_ibqp_flt": 76.87,
    "npr_runstatus": 706,
    "mpr_status": 633,
    "npr_temphigh": 30.7,
    "npr_templow": 16.3,
    "mpr_TempH": 24.7,
    "mpr_TempL": 18.2,
    "npr_omegag": 89.16,
    "mpr_omegag": 28.54,
    "mpr_errtheta": 58.95,
    "mpr_torque_ref": 0.0,
    "Q_given": 0.0,
    "Q_givenMonitor": 0.0,
    "ParTQControlMode": 0,
    "框断状态位": 1,
    "主接触器状态位": 1,
    "io_feedback": 1,
    "StatorBrkOnFlag": 1,
    "tongbu_ok": 0,
    "NPR_Fault_Word": 0,
    "mpr_SystemFault": 0,
    "NPR_Fault": 0,
    "mpr_Fault": 0,
}

ON_WORDS = ("io_feedback", "StatorBrkOnFlag")


def synthetic(name, item):
    """A stable, plausible number for a variable nobody asked about."""
    low, high = item.get("min"), item.get("max")
    span = 100.0
    if isinstance(low, (int, float)) and isinstance(high, (int, float)) and high > low:
        span = min(high - low, 1000.0) or 100.0
        base = low + span * 0.35
        if span > 10000 or abs(base) > 10000:
            # Several .dev files give floats a ±5e8 placeholder range; a real
            # converter never reads that, so show a normal engineering value.
            span, base = 100.0, 0.0
    else:
        base = 0.0
    jitter = (sum(name.encode("utf-8")) % 1000) / 1000.0
    return base + span * jitter * 0.3


def engineering(name, item):
    if name in TARGETS:
        return TARGETS[name]
    if item.get("type") == "bit":
        return 1.0 if any(word in name for word in ON_WORDS) else 0.0
    return synthetic(name, item)


def encode(value, item, family):
    kind = item.get("type")
    qbit = int(item.get("qbit", 0) or 0)
    if kind == "float" and family == 32:
        return struct.unpack("<I", struct.pack("<f", float(value)))[0]
    if kind == "bit":
        return (1 << qbit) if value else 0
    raw = int(round(float(value) * (1 << qbit)))
    return raw & ((1 << family) - 1)


class Side:
    def __init__(self, root, profile, side, device_id, serial, firmware):
        self.description = "{}_v{}".format(side, profile.revision)
        self.device_id = device_id
        self.family = 32
        self.serial = serial
        self.firmware = firmware
        self.scope = observer_scope.load_config(profile_dir(root, profile), profile, side)
        path = Path(device_file(root, profile, side))
        device = load_device(path)
        self.scale = {}
        for debug in sorted((path.parent.parent / "debug").glob("*.dbg")):
            try:
                layout = load_debug(debug)
            except ValueError:
                continue
            for item in layout.items:
                if item.get("name") and item.get("scale") is not None:
                    try:
                        self.scale[item["name"]] = float(item.get("scale") or 1)
                    except (TypeError, ValueError):
                        pass
            break
        self.by_address = {}
        for item in device.parameters + device.variables:
            self.by_address.setdefault(item["address"], item)
        # Many bit flags share one register, so they are merged, not overwritten.
        self.values = {}
        everything = device.parameters + device.variables
        # Positions the .dev declares as bit flags: a synthetic whole-word value
        # must not set them by accident, or a cleared flag reads as 1.
        masks = {}
        for item in everything:
            if item.get("type") == "bit":
                qbit = int(item.get("qbit", 0) or 0)
                if 0 <= qbit < 32:
                    masks[item["address"]] = masks.get(item["address"], 0) | (1 << qbit)
        # Whole-word variables first, bit flags last.
        for item in everything:
            if item.get("type") == "bit":
                continue
            address = item["address"]
            name = item.get("name", "")
            value = engineering(name, item) / (self.scale.get(name, 1.0) or 1.0)
            raw = encode(value, item, self.family) & ~masks.get(address, 0)
            self.values[address] = raw
        # A fixed gateway clock for 详细信息: 2026-11-08 15:01:40.
        self.values[0x0010] = (1 << 8) | 40
        self.values[0x0011] = (8 << 8) | 15
        self.values[0x0012] = ((2026 - 1900) << 8) | (11 - 1)
        for item in everything:
            if item.get("type") != "bit":
                continue
            address = item["address"]
            name = item.get("name", "")
            raw = encode(engineering(name, item), item, self.family)
            self.values[address] = self.values.get(address, 0) | raw

    def announcement(self, sequence, address):
        fields = (
            (2, b""),
            (4, address),
            (5, self.description.encode("ascii") + b"\x00"),
            (6, self.serial.encode("ascii") + b"\x00"),
            (7, struct.pack("<H", self.device_id)),
            (8, struct.pack("<H", self.family)),
            (10, self.firmware.encode("ascii") + b"\x00"),
        )
        body = b"".join(ALLOCATION_UNITS.pack(tag, len(value)) + value for tag, value in fields)
        return struct.pack("<HH", sequence, len(body)) + body

    def reply(self, data):
        sequence, _flags, _device_id, _sub = struct.unpack_from("<4H", data, 0)
        count = (len(data) - 8) // 2
        addresses = struct.unpack_from("<{}H".format(count), data, 8)
        entries = b"".join(struct.pack("<HI", address, self.values.get(address, 0))
                           for address in addresses)
        length = len(entries) + 4
        return struct.pack("<4H", sequence, (self.family << 8) | length, self.device_id, 1) + entries

    def write(self, data):
        """Apply a write frame: (address, value) pairs, value width from the family."""
        width = 4 if self.family == 32 else 2
        body = data[8:]
        self.writes = getattr(self, "writes", [])
        for offset in range(0, len(body) - 1, 2 + width):
            address = struct.unpack_from("<H", body, offset)[0]
            value = struct.unpack_from("<I" if width == 4 else "<H", body, offset + 2)[0]
            self.writes.append((address, value))
            self.values[address] = value
            if VERBOSE:
                print("write {} {:#06x} = {}".format(self.description, address, value), flush=True)
        self._capture()
        return self.writes

    def _capture(self):
        """Fill the scope RAM when 启动 is written, the way the card does."""
        scope = getattr(self, "scope", None)
        if scope is None or scope.start_reg is None:
            return
        if not self.values.get(scope.start_reg):
            return
        length = int(self.values.get(scope.length_reg, 200) or 200) & 0xFFFF
        length = max(2, min(length, scope.max_length))
        for index in range(scope.analog_count):
            channel = self.values.get(scope.analog_regs + index)
            if not channel:
                continue
            frequency = 2 + index
            amplitude = 120.0 + 40.0 * index
            phase = index * 1.9
            base = scope.analog_data + index * scope.max_length
            for point in range(length):
                value = amplitude * math.sin(
                    2 * math.pi * frequency * point / float(length) + phase)
                if self.family == 32:
                    self.values[base + point] = struct.unpack(
                        "<I", struct.pack("<f", value))[0]
                else:
                    # 16-bit cards keep the raw signed count, one per address;
                    # decode_samples scales it back by the channel's qbit.
                    self.values[base + point] = int(round(value)) & 0xFFFF
        self.values[scope.ready_reg] = 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles-root", type=Path, required=True)
    parser.add_argument("--profile", default="phase3-15mw")
    parser.add_argument("--ip", default=None, help="gateway address to announce")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--open", action="store_true",
                        help="report the frame breaker and main contactor as open")
    parser.add_argument("--unicast-only", action="store_true",
                        help="ignore broadcast discovery like the v3.x firmware does")
    args = parser.parse_args()
    global VERBOSE
    VERBOSE = args.verbose
    if args.open:
        TARGETS["框断状态位"] = 0
        TARGETS["主接触器状态位"] = 0

    profile = next((item for item in PROFILES if item.key == args.profile), PROFILES[0])
    sides = {}
    for index, side in enumerate(("afe", "inu")):
        sides[side] = Side(args.profiles_root, profile, side, 3 + index,
                           "XZ28" if side == "afe" else "XZ29", "1.01c")
    for side in sides.values():
        print("simulating {} device_id={} addresses={}".format(
            side.description, side.device_id, len(side.values)))

    connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    if args.unicast_only:
        connection.setsockopt(socket.IPPROTO_IP, IP_PKTINFO, 1)
    connection.bind(("", args.port))
    print("listening on UDP", args.port, flush=True)
    while True:
        data, ancdata, _flags, source = connection.recvmsg(2048, 256)
        if VERBOSE:
            print("rx", len(data), source, data[:12].hex(), flush=True)
        # A read request for four addresses is also 16 bytes long, so the
        # discovery frame is recognised by its fixed first four words, not by size.
        if len(data) == 16 and data[4:8] == DISCOVERY_PREFIX:
            if args.unicast_only:
                destination = _destination(ancdata) or ""
                if destination.endswith(".255") or destination == "255.255.255.255":
                    if VERBOSE:
                        print("ignoring broadcast discovery to", destination, flush=True)
                    continue
            sequence = struct.unpack_from("<H", data, 0)[0]
            local = socket.inet_aton(args.ip) if args.ip else socket.inet_aton(source[0])
            for side in sides.values():
                connection.sendto(side.announcement(sequence, local), source)
        elif len(data) >= 8 and struct.unpack_from("<H", data, 2)[0] & 0x8000:
            device_id = struct.unpack_from("<H", data, 4)[0]
            opcode = struct.unpack_from("<H", data, 6)[0]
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


if __name__ == "__main__":
    main()
