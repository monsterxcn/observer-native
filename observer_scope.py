"""Device-side recorder: configure, start, and download one sample block.

The original scope window does not stream variables. It writes the selected
variable addresses into the converter's channel registers, sets the sample
length and divider, starts the recorder and then downloads the whole block
from the converter's RAM (模拟数据地址). A 500 ms variable poll cannot show a
mains sine; a block captured by the drive at 采样分频 can.

Two sources describe that layout, and they agree: the .dev file the model
ships (ParScopeCh1Index, ParScopeDataLen, ParScopeFreqDiv, ScopeRunMode,
ScopeReadyFlag …) and the SD-card `config.ini` (`afe_scope` / `inu_scope`),
which additionally names the RAM window (Adatabaseaddr). The .dev wins where
both exist because it is per side: 网侧 keeps its channel registers at 0x10A7
while 机侧 keeps them at 0x10C8, and writing the wrong side's base put the
channels on top of another parameter block.

Samples are 16-bit signed counts on the v2.0 cards and float32 on the 3.15 /
3.20 cards. The counts are scaled by the recorded variable's qbit, which is
what the field captures show the original doing (0x1817 = 5260 counts,
qbit 3 → 657 V).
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


# The 2.0 MW cards built before the SD-card configuration existed. The channel,
# length, divider and trigger registers are overwritten by the device's .dev
# file; 0x2000 / 1024 and the 0x9007 start command come from the field captures
# (the original writes 0x9007 = 1 and then reads four 1024-address channels at
# 0x2000, 0x2400, 0x2800 and 0x2c00).
_DEFAULT_2MW = dict(max_length=1024, analog_count=4, digital_count=8,
                    analog_regs=0x10C8, digital_regs=0x10CC, bit_regs=0x10D4,
                    analog_data=0x2000, digital_data=0x4000,
                    length_reg=0x10DD, divider_reg=0x10DF,
                    trigger_channel_reg=0x10DC, trigger_position_reg=0x10DE,
                    trigger_value_reg=None, run_mode_reg=0x10E0,
                    start_reg=0x9007, ready_reg=0x1801)

# .dev parameter name -> ScopeConfig field. The v2.0 cards keep these in the
# parameter block; the 3.15 / 3.20 cards keep the same names.
_SCOPE_PARAMS = (
    ("ParScopeCh1Index", "analog_regs"),
    ("ParScopeDigtalTrig1", "digital_regs"),
    ("ParScopeDigtalBit1", "bit_regs"),
    ("ParScopeDigtalTrigChl", "trigger_channel_reg"),
    ("ParScopeDataLen", "length_reg"),
    ("ParScopeDataSaveDly", "trigger_position_reg"),
    ("ParScopeFreqDiv", "divider_reg"),
    ("ScopeRunMode", "run_mode_reg"),
    ("ScopeReadyFlag", "ready_reg"),
)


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
        return dict(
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


def _config_from_sd(root, side):
    """The SD-card layout, when the model folder ships one."""
    candidates = (
        (Path(root) / "SD" / "config.ini", side),
        (Path(root) / "SD卡" / "新网关SD卡" / "config.ini", side),
        (Path(root) / "SD卡" / "老网关SD卡" / "{}.ini".format(side), "scope"),
        (Path(root) / "{}.ini".format(side), "scope"),
    )
    for path, section_side in candidates:
        found = _config_from_file(path, section_side if section_side != "scope" else side)
        if found is not None and found.get("analog_data") is not None:
            return found
    return None


def _model_dir(root, profile):
    """The model folder, whether the caller passed it or the models root.

    The UI and the simulator hand over `profile_dir(root, profile)`; nothing
    distinguishes that from a models root, so try both spellings.
    """
    root = Path(root)
    if (root / "devices").is_dir() or (root / "SD").is_dir() or (root / "SD卡").is_dir():
        return root
    from profiles import profile_dir
    return profile_dir(root, profile)


def _config_from_dev(root, profile, side):
    """Scope registers from the .dev the model ships, which is per side.

    ``root`` may be the models root or an already-resolved model folder.
    """
    root = _model_dir(root, profile)
    try:
        from observer_data import load_device
    except ImportError:
        return None
    path = root / "devices" / "{}_v{}.dev".format(side, profile.revision)
    if not path.is_file():
        return None
    try:
        definition = load_device(path)
    except (OSError, ValueError):
        return None
    names = {}
    for item in definition.parameters + definition.variables:
        name = item.get("name")
        if name and name not in names:
            names[name] = item.get("address")
    if names.get("ParScopeCh1Index") is None:
        return None
    fields = {}
    for name, key in _SCOPE_PARAMS:
        address = names.get(name)
        if address is not None:
            fields[key] = address
    analog_count = 0
    while names.get("ParScopeCh{}Index".format(analog_count + 1)) is not None:
        analog_count += 1
    digital_count = 0
    while names.get("ParScopeDigtalTrig{}".format(digital_count + 1)) is not None:
        digital_count += 1
    if analog_count:
        fields["analog_count"] = analog_count
    if digital_count:
        fields["digital_count"] = digital_count
    return fields


def load_config(root, profile, side):
    """The scope layout of one model's side: .dev first, SD card, then default.

    ``root`` may be the models root or an already-resolved model folder.
    """
    root = _model_dir(root, profile)
    fields = dict(_DEFAULT_2MW)
    fields["source"] = "内置（2.0 MW 旧网关）"
    sd = _config_from_sd(root, side)
    if sd is not None:
        fields.update({key: value for key, value in sd.items() if value is not None})
        fields["source"] = sd["source"]
    dev = _config_from_dev(root, profile, side)
    if dev:
        # The .dev is per side and names every channel register, so it wins
        # for the registers and the channel counts alike; the SD card only
        # supplied the RAM window and the counts when no .dev exists.
        for key, value in dev.items():
            if value is not None:
                fields[key] = value
    # No v2.0 / 3.15 / 3.20 definition carries a trigger-value register. The
    # old default (0x10000) is not a valid address and made every recording
    # stop at once with 写地址超出范围.
    if fields.get("trigger_value_reg") is not None:
        try:
            if not 0 <= int(fields["trigger_value_reg"]) <= 0xFFFF:
                fields["trigger_value_reg"] = None
        except (TypeError, ValueError):
            fields["trigger_value_reg"] = None
    return ScopeConfig(**fields)


def sample_width(family):
    """Bytes per sample: 16-bit cards keep counts, 32-bit cards keep floats."""
    return 2 if family == 16 else 4


def words_per_sample(_family=16):
    """Every card keeps one address per sample; kept for the callers that ask."""
    return 1


def decode_samples(words, family, qbit=0):
    """Raw address values -> engineering numbers for one channel.

    A 16-bit card stores the variable's raw count in the low half of the word
    and zero in the high half; the count is signed and scaled by its qbit.
    Pairing the two halves into a float (the 1.8.x behaviour) is what turned a
    clean sine into the sawtooth the field reported.
    """
    if family == 32:
        values = [struct.unpack("<f", struct.pack("<I", word & 0xFFFFFFFF))[0]
                  for word in words]
        return [value if math.isfinite(value) else 0.0 for value in values]
    values = []
    for word in words:
        raw = word & 0xFFFF
        if raw & 0x8000:
            raw -= 0x10000
        values.append(math.ldexp(raw, -int(qbit)) if qbit else float(raw))
    return values



def _write(gateway, device, items):
    if items:
        with NET:
            write_variables(gateway, device.description, tuple(items), device=device)


def capture_block(gateway, device, config, channel_addresses, length, divider,
                  run_mode=0, trigger_channel=None, trigger_position=None,
                  trigger_value=None, qbits=None, timeout=6.0):
    """Configure one capture, start it and download the block.

    Returns a list of sample lists, one per selected channel, already scaled by
    each channel's qbit. Raises ValueError when the drive never reports ready,
    which is what the original program shows as a timeout.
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
    if config.trigger_channel_reg is not None and trigger_channel is not None:
        # The register holds the digital channel number (0-7), not a variable
        # address: the field capture writes 0 there while the channels sit in
        # their own registers.
        setup.append((config.trigger_channel_reg, int(trigger_channel) & 0xFFFF))
    if config.trigger_position_reg is not None and trigger_position is not None:
        setup.append((config.trigger_position_reg, int(trigger_position) & 0xFFFF))
    if config.trigger_value_reg is not None and trigger_value is not None:
        setup.append((config.trigger_value_reg, int(trigger_value) & 0xFFFF))
    # Every address has to fit the write frame; one bad register (the old
    # 0x10000 placeholder) used to abort the whole recording.
    setup = [(address, value) for address, value in setup
             if address is not None and 0 <= int(address) <= 0xFFFF]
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

    # One address per sample, and the channels sit max_length apart in RAM.
    addresses = []
    for index in range(len(channel_addresses)):
        base = config.analog_data + index * config.max_length
        addresses.extend(range(base, base + length))
    raw = _read_many(gateway, device, addresses)
    result = []
    qbits = list(qbits or [])
    for index in range(len(channel_addresses)):
        words = [raw.get(address, 0) for address in addresses[index * length:(index + 1) * length]]
        qbit = qbits[index] if index < len(qbits) else 0
        result.append(decode_samples(words, device.family, qbit))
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
