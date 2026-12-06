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
import observer_log

ScopeConfig = namedtuple(
    "ScopeConfig",
    "max_length analog_count digital_count analog_regs digital_regs bit_regs "
    "analog_data digital_data length_reg divider_reg trigger_channel_reg "
    "trigger_position_reg trigger_value_reg run_mode_reg start_reg ready_reg source "
    "analog_regs_list analog_data_list",
    defaults=((), ()))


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


def _parse_config_text(text, side, source):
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
            source=source)
    except TypeError:
        return None


def _config_from_file(path, side):
    try:
        text = path.read_text(encoding="gb18030", errors="replace")
    except OSError:
        return None
    return _parse_config_text(text, side, str(path))


def _sd_candidates(root, side):
    return (
        (Path(root) / "SD" / "config.ini", side),
        (Path(root) / "SD卡" / "新网关SD卡" / "config.ini", side),
        (Path(root) / "SD卡" / "老网关SD卡" / "{}.ini".format(side), "scope"),
        (Path(root) / "{}.ini".format(side), "scope"),
    )


def _config_from_sd(root, side):
    """The SD-card layout, when the model folder ships one."""
    for path, section_side in _sd_candidates(root, side):
        found = _config_from_file(path, section_side if section_side != "scope" else side)
        if found is not None and found.get("analog_data") is not None:
            return found
    return None


def _section_from_text(text, side):
    config = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        config.read_string(text)
    except configparser.Error:
        return None
    return _section(config, ("{}_scope".format(side), "scope"))


def sd_section(root, profile, side):
    """Raw [<side>_scope] keys/values from the shipped SD config.ini.

    The original 详细信息 page lists these keys by name (模拟通道个数,
    采样长度地址, 启动地址 …), so the page must show the file's raw values,
    not the merged ScopeConfig used by the recorder.
    """
    root = _model_dir(root, profile)
    for path, _section_side in _sd_candidates(root, side):
        try:
            text = path.read_text(encoding="gb18030", errors="replace")
        except OSError:
            continue
        fields = _section_from_text(text, side)
        if fields:
            return fields, str(path)
    return None, None


LIVE_CONFIG_PATHS = ("config/config.ini", "/config/config.ini",
                     "config.ini", "/config.ini",
                     "disk/config.ini", "/disk/config.ini",
                     "sd/config.ini", "/sd/config.ini")

# Keys that hold a count rather than an address.
_COUNT_KEYS = ("achlcount", "dchlcount", "maxsamplelen")


def announced_section(device):
    """The announced layout with the card's config.ini key names.

    The original 详细信息 page prints these keys one for one, with an index
    after 模拟通道地址 / 模拟数据地址 / 数字通道地址 / 数字比特地址, so the
    page can show the same thing without reading a file. Values stay strings
    so the page's hex/decimal formatting matches the config.ini path.
    """
    layout = getattr(device, "scope", None)
    if not layout:
        return None
    result = {}
    for key, value in layout.items():
        name = key.lower()
        if isinstance(value, tuple):
            for index, item in enumerate(value):
                if item is not None:
                    result["{}{}".format(name, index)] = "0x{:04X}".format(int(item))
            if value and value[0] is not None:
                result[name] = "0x{:04X}".format(int(value[0]))
        elif value is None:
            continue
        elif name in _COUNT_KEYS:
            result[name] = str(int(value))
        else:
            result[name] = "0x{:04X}".format(int(value))
    return result


def live_section(gateway, side, timeout=3.0):
    """Read [<side>_scope] from the gateway card's config.ini over FTP.

    The field units do not match the shipped template (数字数据地址 0x84A0
    against 0x4000 in the copy we ship), and the original page's labels map
    one-for-one onto the config.ini keys, so the card is the authority. The
    caller falls back to the shipped copy when FTP is unavailable.
    """
    try:
        from observer_ftp import FaultClient, FaultError
    except ImportError:
        return None, None
    client = FaultClient(gateway, timeout=timeout)
    try:
        for path in LIVE_CONFIG_PATHS:
            try:
                text = client.read_text(path)
            except FaultError as exc:
                observer_log.info("读取 SD 卡 {} 失败 · {}".format(path, exc), tag="info")
                if "无法连接" in str(exc):
                    break
                continue
            fields = _section_from_text(text, side)
            if fields:
                observer_log.info("SD 卡 config.ini 已读取 · {} [{}_scope] · {}".format(
                    path, side, ", ".join("{}={}".format(key, value)
                                          for key, value in sorted(fields.items()))),
                    tag="info")
                return fields, "ftp://{}/{}".format(gateway, path.lstrip("/"))
            observer_log.warning("SD 卡 {} 没有 [{}_scope]".format(path, side), tag="info")
    finally:
        client.close()
    return None, None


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


def _first(sequence):
    return int(sequence[0]) if sequence else None


def _config_from_announcement(layout):
    """ScopeConfig fields from the gateway's own announcement (tags 256-270).

    These are the values the original prints in 详细信息, and they are what the
    card actually runs with: 启动地址 0x9007 on the 2.0 cards, 0xB807 on the
    3.15 / 3.20 cards, and a per-unit 数字数据地址. The .dev and the shipped
    config.ini can only be templates, so the announcement wins.
    """
    if not layout:
        return None
    analog_regs = tuple(layout.get("Achlbaseaddr") or ())
    analog_data = tuple(layout.get("Adatabaseaddr") or ())
    digital_regs = tuple(layout.get("Dchlbaseaddr") or ())
    bit_regs = tuple(layout.get("Dbitbaseaddr") or ())
    fields = dict(
        analog_count=int(layout.get("Achlcount") or 0),
        digital_count=int(layout.get("Dchlcount") or 0),
        analog_regs=_first(analog_regs),
        digital_regs=_first(digital_regs),
        bit_regs=_first(bit_regs),
        analog_data=_first(analog_data),
        digital_data=layout.get("Ddatabaseaddr"),
        length_reg=layout.get("samplelenaddr"),
        divider_reg=layout.get("sampledivaddr"),
        trigger_channel_reg=layout.get("trigidxaddr"),
        trigger_position_reg=layout.get("trigposaddr"),
        trigger_value_reg=layout.get("trigvaladdr"),
        run_mode_reg=layout.get("runmodeaddr"),
        start_reg=layout.get("startaddr"),
        ready_reg=layout.get("readyaddr"),
        analog_regs_list=analog_regs,
        analog_data_list=analog_data,
        source="设备公告",
    )
    return fields


def load_config(root, profile, side, device=None):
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
    # Last, the layout the card announced itself. This is the only source that
    # knows the unit's own 启动地址 (0x9007 on the 2.0 cards, 0xB807 on the
    # 3.15 / 3.20 cards) and its real 数字数据地址, and it is what the original
    # uses: the values match its 详细信息 page field for field.
    live = _config_from_announcement(getattr(device, "scope", None))
    if live:
        for key, value in live.items():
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
    # The 1.5 MW and the Sishui 2 MW put their SD-card `trigidxaddr` on the
    # first analog channel register (inu: trigidxaddr == Achlbaseaddr). Writing
    # a trigger channel there replaces the channel's variable address, so the
    # drive can never finish the capture and 就绪 never appears. Those cards
    # have no separate trigger channel register at all — their .dev carries no
    # ParScopeDigtalTrigChl — so treat any trigger register that overlaps the
    # channel block as absent.
    analog_regs = fields.get("analog_regs")
    analog_count = int(fields.get("analog_count") or 0)
    if analog_regs is not None and analog_count:
        channel_block = range(int(analog_regs), int(analog_regs) + analog_count)
        for key in ("trigger_channel_reg", "trigger_position_reg", "trigger_value_reg"):
            value = fields.get(key)
            if value is not None and value in channel_block:
                fields[key] = None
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



def _write(gateway, device, items, expect_reply=True):
    if items:
        with NET:
            write_variables(gateway, device.description, tuple(items), device=device,
                            expect_reply=expect_reply)


def _write_registers(gateway, device, items):
    """Send the scope setup: one register per frame on the 3.x cards.

    The field captures of the original program show every scope register
    written in its own 14-byte frame (length, divider, run mode, start). The
    2.0 cards also take a multi-entry frame — the port has used one for years —
    but a multi-entry write on the 3.15 / 3.20 gateway is not the sequence the
    firmware expects, so those cards get the original's one-per-frame form.
    """
    items = [(int(address) & 0xFFFF, int(value) & 0xFFFF) for address, value in items
             if address is not None and 0 <= int(address) <= 0xFFFF]
    if device.family == 32:
        for item in items:
            _write(gateway, device, [item])
    else:
        _write(gateway, device, items)


def _has_signal(raw, addresses, length):
    """True when at least one channel's block moved (a real capture, not zeros)."""
    for start in range(0, len(addresses), length):
        block = addresses[start:start + length]
        first = raw.get(block[0], 0)
        if any(raw.get(address, 0) != first for address in block[1:]):
            return True
        if first:
            return True
    return False


def capture_block(gateway, device, config, channel_addresses, length, divider,
                  run_mode=0, trigger_channel=None, trigger_position=None,
                  trigger_value=None, qbits=None, timeout=6.0):
    """Configure one capture, start it and download the block.

    Returns a list of sample lists, one per selected channel, already scaled by
    each channel's qbit. Raises ValueError when the drive never reports ready
    and the data area never moved, which is what the original program shows as
    a timeout.
    """
    if not channel_addresses:
        raise ValueError("没有选择录波通道。")
    if len(channel_addresses) > config.analog_count:
        raise ValueError("这台设备最多录 {} 个模拟通道。".format(config.analog_count))
    length = max(1, min(int(length), int(config.max_length)))
    divider = max(1, int(divider))

    setup = []
    for index, address in enumerate(channel_addresses):
        # The announcement lists one register per channel; fall back to the
        # contiguous block only when the layout came from a file.
        if index < len(config.analog_regs_list):
            register = config.analog_regs_list[index]
        else:
            register = config.analog_regs + index
        setup.append((register, int(address) & 0xFFFF))
    setup.append((config.length_reg, length))
    setup.append((config.divider_reg, divider))
    if config.run_mode_reg is not None:
        setup.append((config.run_mode_reg, int(run_mode) & 0xFFFF))
    # Trigger registers are only written when an operator picked a trigger
    # channel: the original leaves them alone, and on the cards whose trigger
    # register shares the first channel register (see load_config) writing them
    # would erase a channel.
    if trigger_channel is not None and config.trigger_channel_reg is not None:
        # The register holds the digital channel number (0-7), not a variable
        # address: the field capture writes 0 there while the channels sit in
        # their own registers.
        setup.append((config.trigger_channel_reg, int(trigger_channel) & 0xFFFF))
        if config.trigger_position_reg is not None and trigger_position is not None:
            setup.append((config.trigger_position_reg, int(trigger_position) & 0xFFFF))
        if config.trigger_value_reg is not None and trigger_value is not None:
            setup.append((config.trigger_value_reg, int(trigger_value) & 0xFFFF))
    _write_registers(gateway, device, setup)
    # The start register is real on every card: 0x9007 on the 2.0 cards and
    # 0xB807 on the 3.15 / 3.20 cards, where the original's 详细信息 page names
    # it 启动地址. The 3.x gateway acts on 0xB807 but does not echo the frame:
    # waiting for the echo produced "网关未确认这条写命令", while skipping the
    # write (1.8.5) left the recorder stopped and produced "6 秒内设备没有就绪".
    # Send it without waiting; the ready flag below decides whether it worked.
    start_reg = config.start_reg
    start_write = None
    if start_reg is not None:
        start_write = (int(start_reg), 1)
        _write(gateway, device, [start_write],
               expect_reply=(device.family == 16))
    observer_log.info("录波启动 dev={} family={} 地址={} 长度={} 分频={} 运行={} 启动={}".format(
        device.description, device.family,
        ",".join("0x{:04X}".format(address) for address in channel_addresses),
        length, divider, run_mode,
        ("0x{:04X}=1（不等回显）".format(start_write[0]) if start_write else "无")),
        tag="scope")

    # One address per sample, and the channels sit max_length apart in RAM.
    addresses = []
    for index in range(len(channel_addresses)):
        if index < len(config.analog_data_list):
            base = config.analog_data_list[index]
        else:
            base = config.analog_data + index * config.max_length
        addresses.extend(range(base, base + length))

    # The 3.15 / 3.20 cards do not always raise ScopeReadyFlag for an untriggered
    # capture even though the block is filled. Wait a short while for the flag,
    # then look at the data itself; only a block that never moved is a timeout.
    deadline = time.monotonic() + timeout
    flags_deadline = min(deadline, time.monotonic() + 2.0)
    ready = False
    while time.monotonic() < flags_deadline:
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

    raw = _read_many(gateway, device, addresses)
    if not ready and not _has_signal(raw, addresses, length):
        # Give a slow card the rest of the timeout, then look once more.
        time.sleep(max(0.0, min(1.0, deadline - time.monotonic())))
        raw = _read_many(gateway, device, addresses)
        if not _has_signal(raw, addresses, length):
            raise ValueError("录波超时：{} 秒内设备没有就绪。".format(timeout))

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
