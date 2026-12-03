"""Device-side recorder: configure, start, and download one sample block.

The original scope window does not stream variables. It writes the selected
variable addresses into the converter's channel registers, sets the sample
length and divider, starts the recorder and then downloads the whole block
from the converter's RAM (模拟数据地址). A 500 ms variable poll cannot show a
mains sine; a block captured by the drive at 采样分频 can.

The register layout is the one the card ships in its SD-card configuration
(`config.ini`, sections `afe_scope` / `inu_scope`), which is also what the
original 详细信息 dialog lists.
"""

from collections import namedtuple
import configparser
import math
from pathlib import Path
import struct
import time

from observer_link import ADDRESS_LIMITS, NET, read_variables, write_variables

ScopeConfig = namedtuple(
    "ScopeConfig",
    "max_length analog_count digital_count analog_regs digital_regs bit_regs "
    "analog_data digital_data length_reg divider_reg trigger_channel_reg "
    "trigger_position_reg trigger_value_reg run_mode_reg start_reg ready_reg source")


# The 2.0 MW cards built before the SD-card configuration existed: the values
# are the ones the original program prints on its 详细信息 page for inu_v2.0.
_DEFAULT_2MW = dict(max_length=1024, analog_count=4, digital_count=8,
                    analog_regs=0x10C8, digital_regs=0x10CC, bit_regs=0x10D4,
                    analog_data=0x2000, digital_data=0x3000,
                    length_reg=0x10DD, divider_reg=0x10DF,
                    trigger_channel_reg=0x10DC, trigger_position_reg=0x10DE,
                    trigger_value_reg=0x10000, run_mode_reg=0x10E0,
                    start_reg=0x9007, ready_reg=0x1801)


def _number(fields, key):
    value = fields.get(key)
    if value is None:
        return None
    return int(str(value).strip(), 0)


def _section(config, names):
    for name in names:
        if config.has_section(name):
            return {key.lower(): value for key, value in config.items(name)}
    return None


def _config_from_file(path, side):
    try:
        text = path.read_text(encoding="gb18030", errors="replace")
    except OSError:
        return None
    config = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        config.read_string(text)
    except configparser.Error:
        return None
    fields = _section(config, ("{}_scope".format(side), "scope"))
    if fields is None:
        return None
    try:
        return ScopeConfig(
            max_length=_number(fields, "maxsamplelen") or 1024,
            analog_count=_number(fields, "achlcount") or 0,
            digital_count=_number(fields, "dchlcount") or 0,
            analog_regs=_number(fields, "achlbaseaddr"),
            digital_regs=_number(fields, "dchlbaseaddr"),
            bit_regs=_number(fields, "dbitbaseaddr"),
            analog_data=_number(fields, "adatabaseaddr"),
            digital_data=_number(fields, "ddatabaseaddr"),
            length_reg=_number(fields, "samplelenaddr"),
            divider_reg=_number(fields, "sampledivaddr"),
            trigger_channel_reg=_number(fields, "trigidxaddr"),
            trigger_position_reg=_number(fields, "trigposaddr"),
            trigger_value_reg=_number(fields, "trigvaladdr"),
            run_mode_reg=_number(fields, "runmodeaddr"),
            start_reg=_number(fields, "startaddr"),
            ready_reg=_number(fields, "readyaddr"),
            source=str(path))
    except TypeError:
        return None


def load_config(root, profile, side):
    """The scope layout of one model folder, or the 2.0 MW default."""
    root = Path(root)
    candidates = (
        (root / "SD" / "config.ini", side),
        (root / "SD卡" / "新网关SD卡" / "config.ini", side),
        (root / "SD卡" / "老网关SD卡" / "{}.ini".format(side), "scope"),
        (root / "{}.ini".format(side), "scope"),
    )
    for path, section_side in candidates:
        found = _config_from_file(path, section_side if section_side != "scope" else side)
        if found is not None and found.analog_data is not None:
            return found
    fields = dict(_DEFAULT_2MW)
    fields["source"] = "内置（2.0 MW 旧网关）"
    return ScopeConfig(**fields)


def words_per_sample(family):
    """32-bit cards store one float per address; 16-bit cards two words."""
    return 1 if family == 32 else 2


def decode_samples(words, family):
    """Raw address values -> engineering numbers for one channel."""
    if family == 32:
        values = [struct.unpack("<f", struct.pack("<I", word & 0xFFFFFFFF))[0]
                  for word in words]
    else:
        values = []
        for index in range(0, len(words) - 1, 2):
            packed = struct.pack("<HH", words[index] & 0xFFFF, words[index + 1] & 0xFFFF)
            values.append(struct.unpack("<f", packed)[0])
        # A 16-bit card that keeps signed counts instead of floats shows up as
        # non-finite floats or absurd engineering values; fall back to int16.
        if any(not math.isfinite(value) or abs(value) > 1e7 for value in values):
            values = []
            for word in words:
                word &= 0xFFFF
                values.append(float(word - 0x10000 if word & 0x8000 else word))
    return [value if math.isfinite(value) else 0.0 for value in values]


def _write(gateway, device, items):
    if items:
        with NET:
            write_variables(gateway, device.description, tuple(items), device=device)


def capture_block(gateway, device, config, channel_addresses, length, divider,
                  run_mode=0, trigger_channel=0, trigger_position=0,
                  trigger_value=0, timeout=6.0):
    """Configure one capture, start it and download the block.

    Returns a list of sample lists, one per selected channel. Raises ValueError
    when the drive never reports ready, which is what the original program
    shows as a timeout.
    """
    if not channel_addresses:
        raise ValueError("没有选择录波通道。")
    if len(channel_addresses) > config.analog_count:
        raise ValueError("这台设备最多录 {} 个模拟通道。".format(config.analog_count))
    length = max(1, min(int(length), int(config.max_length)))
    divider = max(1, int(divider))

    setup = []
    for index, address in enumerate(channel_addresses):
        setup.append((config.analog_regs + index, int(address) & 0xFFFF))
    setup.append((config.length_reg, length))
    setup.append((config.divider_reg, divider))
    if config.run_mode_reg is not None:
        setup.append((config.run_mode_reg, int(run_mode) & 0xFFFF))
    if config.trigger_channel_reg is not None:
        # The trigger register shares the first channel register in both SD
        # card layouts, so it wants the selected channel's variable address,
        # not its index.
        index = max(0, min(int(trigger_channel), len(channel_addresses) - 1))
        setup.append((config.trigger_channel_reg, int(channel_addresses[index]) & 0xFFFF))
    if config.trigger_position_reg is not None:
        setup.append((config.trigger_position_reg, int(trigger_position) & 0xFFFF))
    if config.trigger_value_reg is not None:
        setup.append((config.trigger_value_reg, int(trigger_value) & 0xFFFF))
    _write(gateway, device, setup)
    _write(gateway, device, [(config.start_reg, 1)])

    deadline = time.monotonic() + timeout
    ready = False
    while time.monotonic() < deadline:
        try:
            with NET:
                reply, _family = read_variables(gateway, device.description,
                                                [config.ready_reg], device=device)
        except (OSError, ValueError):
            reply = None
        if reply and reply.get(config.ready_reg):
            ready = True
            break
        time.sleep(0.05)
    if not ready:
        raise ValueError("录波超时：{} 秒内设备没有就绪。".format(timeout))

    per_channel = words_per_sample(device.family) * length
    addresses = []
    for index in range(len(channel_addresses)):
        base = config.analog_data + index * config.max_length
        addresses.extend(range(base, base + per_channel))
    raw = _read_many(gateway, device, addresses)
    result = []
    width = words_per_sample(device.family)
    for index in range(len(channel_addresses)):
        start = index * per_channel
        words = [raw.get(address, 0) for address in addresses[start:start + per_channel]]
        result.append(decode_samples(words, device.family))
    return result


def _read_many(gateway, device, addresses):
    """Read addresses in chunks the 1472-byte UDP payload can carry."""
    limit = ADDRESS_LIMITS[device.family]
    values = {}
    for offset in range(0, len(addresses), limit):
        chunk = addresses[offset:offset + limit]
        with NET:
            reply, _family = read_variables(gateway, device.description, chunk, device=device)
        values.update(reply or {})
    return values
