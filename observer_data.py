"""Readers for Observer device definitions, layouts, and offline records."""

from collections import namedtuple
from datetime import datetime
import math
from pathlib import Path
import struct


Device = namedtuple("Device", "metadata parameters variables")
DebugLayout = namedtuple("DebugLayout", "image items")
ParameterSnapshot = namedtuple("ParameterSnapshot", "metadata parameters")
Scope = namedtuple("Scope", "device channels samples")
Fault = namedtuple("Fault", "device channels samples code timestamp sample_divider trigger_index addresses units")


def _blocks(path):
    """Yield repeated INI sections in file order."""
    data = path.read_bytes()
    try:
        if data.startswith(b"\xef\xbb\xbf"):
            source = data.decode("utf-8-sig")
        else:
            source = data.decode("gb18030")
    except UnicodeError as error:
        raise ValueError("{} 文本编码无效".format(path.name)) from error

    section = None
    fields = {}
    start = 0
    for number, line in enumerate(source.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            if section is not None:
                yield section, fields, start
            section = line[1:-1].strip().lower()
            fields = {}
            start = number
            continue
        key, equals, value = line.partition("=")
        key = key.strip().lower()
        if section is None or not equals or not key:
            raise ValueError("{} 第 {} 行格式无效".format(path.name, number))
        # One supplied V15 layout omits [item] before a Lamp block.
        if section == "item" and key == "class" and key in fields:
            yield section, fields, start
            fields = {}
            start = number
        if key in fields:
            raise ValueError("{} 第 {} 行字段重复：{}".format(path.name, number, key))
        fields[key] = value.strip()
    if section is not None:
        yield section, fields, start


def _required(fields, keys, path, line):
    missing = [key for key in keys if not fields.get(key)]
    if missing:
        raise ValueError("{} 第 {} 行缺少字段 {}".format(path.name, line, "、".join(missing)))


def _number(value):
    try:
        return int(value, 10)
    except ValueError:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("数值不是有限值")
        return result


def load_device(path):
    """Read a DEV file, preserving entries with duplicate names or addresses."""
    path = Path(path)
    metadata, parameters, variables = {}, [], []
    columns = ("name", "address", "type", "qbit")
    for section, fields, line in _blocks(path):
        if section == "device":
            metadata.update(fields)
        elif section in ("par", "var"):
            _required(fields, columns, path, line)
            address = fields["address"]
            try:
                fields["address"] = int(address, 16 if address.lower().startswith("0x") else 10)
                fields["qbit"] = int(fields["qbit"], 10)
                for key in ("min", "max"):
                    if key in fields:
                        fields[key] = _number(fields[key])
            except ValueError as error:
                raise ValueError("{} 第 {} 行数值无效".format(path.name, line)) from error
            fields["type"] = fields["type"].lower()
            if section == "par":
                parameters.append(fields)
            else:
                variables.append(fields)
    if not parameters and not variables:
        raise ValueError("{} 缺少参数或变量定义".format(path.name))
    return Device(metadata, parameters, variables)


def load_debug(path):
    """Read the background image and item metadata of a DBG file."""
    path = Path(path)
    image, items = None, []
    for section, fields, line in _blocks(path):
        if section == "image":
            _required(fields, ("file",), path, line)
            filename = fields["file"]
            if filename in (".", "..") or any(char in filename for char in "/\\:\x00"):
                raise ValueError("{} 第 {} 行的图片应位于同一目录".format(path.name, line))
            image = path.parent / filename
        elif section == "item":
            positions = ("left", "top", "width", "height")
            _required(fields, ("class", "device", "name") + positions, path, line)
            try:
                for key in positions:
                    fields[key] = int(fields[key], 10)
                if fields["width"] <= 0 or fields["height"] <= 0:
                    raise ValueError("控件宽度或高度无效")
                if "scale" in fields:
                    fields["scale"] = float(_number(fields["scale"]))
                if "reversed" in fields:
                    if fields["reversed"] not in ("0", "1"):
                        raise ValueError("控件反相设置无效")
                    fields["reversed"] = fields["reversed"] == "1"
            except ValueError as error:
                raise ValueError("{} 第 {} 行布局数值无效".format(path.name, line)) from error
            fields["class"] = fields["class"].lower()
            items.append(fields)
    if image is None and not items:
        raise ValueError("{} 缺少有效布局".format(path.name))
    return DebugLayout(image, items)


def load_parameters(path):
    """Read PAR snapshot values as text to preserve their stored precision."""
    path = Path(path)
    metadata, parameters = {}, []
    for section, fields, line in _blocks(path):
        if section == "device":
            metadata.update(fields)
        elif section == "par":
            _required(fields, ("name", "value"), path, line)
            parameters.append(fields)
    if not parameters:
        raise ValueError("{} 缺少保存的参数值".format(path.name))
    return ParameterSnapshot(metadata, parameters)


def _scope_string(data, start):
    end = data.index(b"\x00", start)
    value = data[start:end].decode("gb18030")
    if not value or not value.isprintable():
        raise ValueError("通道名称无效")
    return value, end + 1


def write_scope(path, device, analog, digital):
    """Write a version 100 SCP file from live captures.

    ``analog`` and ``digital`` are (name, samples) pairs. Every channel is
    padded to the longest one so the reader always sees a rectangular record;
    the original writer does the same and stores one packed digital word per
    sample even when there is no digital channel.
    """
    pairs = list(analog) + list(digital)
    points = max((len(values) for _name, values in pairs), default=0)
    if not pairs:
        raise ValueError("没有可保存的通道")
    if not 1 <= points <= 4096:
        raise ValueError("录波点数应在 1 到 4096 之间")
    out = bytearray()
    out += struct.pack("<I", 100)
    out += str(device).encode("gb18030", "replace") + b"\x00"
    out += struct.pack("<7I", points, 0, 0, 0, 0, len(analog), len(digital))
    for name, _values in pairs:
        out += str(name).encode("gb18030", "replace") + b"\x00"
    for _name, values in analog:
        row = [float(value) if value is not None else 0.0 for value in values]
        if len(row) < points:
            row += [row[-1] if row else 0.0] * (points - len(row))
        out += struct.pack("<{}f".format(points), *row[:points])
    rows = []
    for _name, values in digital:
        row = [1 if value else 0 for value in values]
        row += [0] * (points - len(row))
        rows.append(row)
    words = [sum(row[index] << bit for bit, row in enumerate(rows))
             for index in range(points)] if rows else [0] * points
    out += struct.pack("<{}I".format(points), *words)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path


def load_scope(path):
    """Read version 100 SCP analog samples and packed digital samples."""
    path = Path(path)
    data = path.read_bytes()
    try:
        if struct.unpack_from("<I", data)[0] != 100:
            raise ValueError("波形版本无效")
        device, start = _scope_string(data, 4)
        points, _, _, _, _, analog_count, digital_count = struct.unpack_from("<7I", data, start)
        start += 28
        if not 1 <= points <= 4096 or max(analog_count, digital_count) > 32 or analog_count + digital_count == 0:
            raise ValueError("采样点数或通道数无效")
        channels = []
        for _ in range(analog_count + digital_count):
            channel, start = _scope_string(data, start)
            channels.append(channel)
        channel_bytes = points * 4
        if len(data) - start != (analog_count + 1) * channel_bytes:
            raise ValueError("采样数据长度无效")
        samples = []
        for index in range(analog_count):
            channel = struct.unpack_from("<{}f".format(points), data, start + index * channel_bytes)
            if not all(math.isfinite(sample) for sample in channel):
                raise ValueError("采样数据包含非有限数值")
            samples.append(channel)
        # The original writer stores a packed 32-bit digital word per sample,
        # even after a recording with zero digital channels.
        digital = struct.unpack_from("<{}I".format(points), data, start + analog_count * channel_bytes)
        for index in range(digital_count):
            samples.append(tuple(sample >> index & 1 for sample in digital))
    except (ValueError, struct.error) as error:
        raise ValueError("{} 的波形格式无法读取".format(path.name)) from error
    return Scope(device, channels, samples)


def _fault_channel(data, start, points, width, definition):
    """Decode one channel of ``points`` samples from a version 100 FLT record.

    Every sample occupies four bytes whatever the converter generation. The
    32-bit cards write a native little-endian float or integer. The 16-bit
    cards (Observer15/20, v2.3.1b) write a big-endian 16-bit integer into the
    first two bytes of the slot and leave the rest zero — checked byte by byte
    on the XZ04 and BZ12 records: bytes 2 and 3 are zero everywhere, and only
    the big-endian read turns the bridge currents into a smooth trace
    (lag-5 autocorrelation 0.87 against 0.17 for the little-endian read) and
    puts 直流母线电压 at its real ~1.1 kV level. Reading the little-endian low
    half, as 1.5–1.8.7 did, multiplied every 16-bit sample by 256: that is the
    jagged trace and the absurd volt axis.
    """
    channel_type = definition.get("type")
    qbit = definition.get("qbit", 0)
    unit = definition.get("unit") or ""
    if width == 32:
        if channel_type == "float":
            values = struct.unpack_from("<{}f".format(points), data, start)
            # A slot the drive saved as a plain integer, in a variable the .dev
            # declares as float, decodes to a denormal (e.g. 6 -> 4.2e-45) in
            # the 2026 XZ27 records. Treat the whole channel as int32 then.
            usable = all(math.isfinite(value) for value in values)
            denormal = sum(1 for value in values if value and abs(value) < 1e-30)
            if usable and denormal * 2 <= points:
                return values, unit
        words = struct.unpack_from("<{}i".format(points), data, start)
    else:
        # Big-endian int16 in the first half of each four-byte slot.
        words = struct.unpack_from(">{}h".format(points * 2), data, start)[0::2]
    if channel_type == "unsigned":
        mask = (1 << width) - 1
        words = tuple(word & mask for word in words)
    if qbit and 0 <= qbit <= 31:
        words = tuple(math.ldexp(value, -qbit) for value in words)
    return tuple(words), unit


def _fault_definitions(device_definition):
    if device_definition is None:
        return {}, {}
    analog, digital = {}, {}
    for item in device_definition.variables + device_definition.parameters:
        address = item["address"]
        if item["type"] == "bit":
            digital.setdefault((address, item["qbit"]), item)
        else:
            analog.setdefault(address, item)
    return analog, digital


def load_fault(path, device_definition=None):
    """Read version 100 FLT, using the corresponding DEV to decode analog types."""
    path = Path(path)
    return load_fault_bytes(path.read_bytes(), device_definition, path.name)


def load_fault_bytes(data, device_definition=None, name="record"):
    """``load_fault`` for bytes already in memory (also used by the tests)."""
    try:
        if struct.unpack_from("<I", data)[0] != 100:
            raise ValueError("故障录波版本无效")
        device, start = _scope_string(data, 4)
        header = struct.Struct("<H12I")
        fields = header.unpack_from(data, start)
        width, code = fields[:2]
        timestamp = datetime(*fields[2:8])
        points, sample_divider, trigger_index, analog_count, digital_count = fields[8:]
        start += header.size
        if width not in (16, 32) or not 1 <= points <= 4096 or max(analog_count, digital_count) > 32:
            raise ValueError("故障录波采样参数无效")
        if analog_count + digital_count == 0 or trigger_index > points:
            raise ValueError("故障录波通道或触发点无效")
        descriptors = analog_count + 2 * digital_count
        sample_start = start + 2 * descriptors
        channel_bytes = points * 4
        sample_size = len(data) - sample_start
        has_digital_words = sample_size == (analog_count + 1) * channel_bytes
        if not has_digital_words and (digital_count or sample_size != analog_count * channel_bytes):
            raise ValueError("故障录波数据长度无效")
        descriptor_words = struct.unpack_from("<{}H".format(descriptors), data, start)
    except (ValueError, struct.error, OverflowError) as error:
        raise ValueError("{} 的故障录波格式无法读取".format(name)) from error

    analog_definitions, digital_definitions = _fault_definitions(device_definition)
    addresses = list(descriptor_words[:analog_count + digital_count])
    bits = descriptor_words[analog_count + digital_count:]
    channels, samples, units = [], [], []
    for index, address in enumerate(addresses[:analog_count]):
        definition = analog_definitions.get(address, {})
        channel, unit = _fault_channel(data, sample_start + index * channel_bytes, points, width, definition)
        label = definition.get("hint") or definition.get("name")
        channels.append(label or "0x{:04X}".format(address))
        samples.append(channel)
        units.append(unit)

    if digital_count:
        digital_words = struct.unpack_from("<{}I".format(points), data, sample_start + analog_count * channel_bytes)
        for index, (address, bit) in enumerate(zip(addresses[analog_count:], bits)):
            definition = digital_definitions.get((address, bit), {})
            label = definition.get("hint") or definition.get("name")
            channels.append(label or "0x{:04X}.{}".format(address, bit))
            samples.append(tuple(word >> index & 1 for word in digital_words))
            units.append("")
    return Fault(device, channels, samples, code, timestamp, sample_divider, trigger_index, addresses, units)
