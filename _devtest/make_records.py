#!/usr/bin/env python3
"""Write representative FLT records for the mock card and the self test.

    python3 _devtest/make_records.py <out-root> <device .dev file> <afe|inu> \
        [count] [profile-key]

The waveform layout is the version 100 FLT read by observer_data.load_fault:
header, channel descriptors (address, then bit numbers), analog float32
samples, then one packed digital word per sample.
"""

import json
import math
from datetime import datetime, timedelta
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from observer_data import load_device  # noqa: E402

PREFIX = "BZ10 3"
TRIGGER = 220
POINTS = 320
DIVIDER = 20           # sample step recorded in the file, shown as 采样步骤

CODES = {
    "afe": (0x0006, 0x006C, 0x0040, 0x0051, 0x0071, 0x0029),
    "inu": (0x00A9, 0x00D1, 0x00C0, 0x00B4, 0x00DC, 0x00CC),
}


def pick_channels(definition, side):
    """Six analog channels with units plus two status bits, like a real record."""
    wanted = ("电流", "电压", "转速", "功率", "温度", "频率", "转矩")
    analog, digital = [], []
    for item in definition.variables:
        if len(analog) >= 6:
            break
        hint = item.get("hint", "")
        if item.get("type") in ("float", "signed", "unsigned") and any(word in hint for word in wanted):
            if all(item["address"] != other["address"] for other in analog):
                analog.append(item)
    for item in definition.variables:
        if len(digital) >= 2:
            break
        if item.get("type") == "bit" and item.get("qbit", 0) == 0:
            digital.append(item)
    if len(analog) < 3:
        for item in definition.variables:
            if item.get("type") == "float" and all(item["address"] != other["address"] for other in analog):
                analog.append(item)
            if len(analog) >= 3:
                break
    return analog[:6], digital[:2]


def analog_samples(index, points=POINTS, trigger=TRIGGER):
    """A fault-like shape: steady state, a step at the trigger, slow recovery."""
    scale = (120.0, 690.0, 1500.0, 800.0, 45.0, 50.0)[index % 6]
    phase = 0.7 * index
    result = []
    for sample in range(points):
        t = sample - trigger
        base = 0.72 + 0.05 * math.sin(sample * 0.035 + phase)
        if t < 0:
            value = base * scale
        else:
            spike = 1.9 * math.exp(-t / 26.0) * math.cos(t * 0.22 + 0.6 + index)
            value = (base + spike) * scale
        result.append(round(value, 4))
    return result


def digital_samples(bit, points=POINTS, trigger=TRIGGER):
    result = []
    for sample in range(points):
        if bit == 0:
            result.append(1 if sample >= trigger else 0)
        else:
            result.append(1 if trigger <= sample < trigger + 90 else 0)
    return result


def write_flt(path, device, code, when, channels, bits, width=32):
    addresses = [item["address"] for item, _samples in channels]
    addresses += [item["address"] for item, _samples in bits]
    bits_numbers = [int(item.get("qbit", 0)) for item, _samples in bits]
    header = struct.pack("<H12I", width, code, when.year, when.month, when.day,
                         when.hour, when.minute, when.second, POINTS, DIVIDER,
                         TRIGGER, len(channels), len(bits))
    body = struct.pack("<I", 100) + device.encode("gb18030") + b"\x00" + header
    body += struct.pack("<{}H".format(len(addresses) + len(bits_numbers)),
                        *(addresses + bits_numbers))
    for _item, samples in channels:
        body += struct.pack("<{}f".format(POINTS), *samples)
    words = []
    for sample in range(POINTS):
        word = 0
        for index, (_item, samples) in enumerate(bits):
            if samples[sample]:
                word |= 1 << index
        words.append(word)
    body += struct.pack("<{}I".format(POINTS), *words)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def build(root, device_file, side, count=6, profile_key=None):
    definition = load_device(device_file)
    analog, digital = pick_channels(definition, side)
    channels = [(item, analog_samples(index)) for index, item in enumerate(analog)]
    bits = [(item, digital_samples(index)) for index, item in enumerate(digital)]
    folder = Path(root) / side / "fault"
    base = datetime(2026, 11, 8, 14, 51, 5)
    written = []
    for index in range(count):
        code = CODES[side][index % len(CODES[side])]
        when = base + timedelta(minutes=index * 2, seconds=index * 7)
        name = "{} {} {:02d}#{:02d}#{:02d} 0x{:04X}.flt".format(
            PREFIX, when.strftime("%Y-%m-%d"), when.hour, when.minute, when.second, code)
        written.append(write_flt(folder / name, definition.metadata.get("name", side),
                                 code, when, channels, bits))
    return written


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    root, device_file, side = sys.argv[1], sys.argv[2], sys.argv[3]
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 6
    files = build(root, device_file, side, count)
    print("wrote {} files to {}".format(len(files), Path(root) / side / "fault"))
    for item in files:
        print(" ", item.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
