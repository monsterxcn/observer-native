"""Native UDP device discovery and read-only Observer variable queries."""

import binascii
from collections import Counter, namedtuple
import ctypes
from datetime import datetime
import errno
from ipaddress import IPv4Address, IPv4Network
import fcntl
import math
from random import SystemRandom
import re
import select
import socket
import struct
import threading
import time


LOCAL_PORT = 8090
# One UDP socket on 8090 may exist at a time (the gateway answers one client).
# Every caller — polling sessions, the scope block download and the network
# diagnosis — takes this lock, or two threads collide with EADDRINUSE.
NET = threading.Lock()
GATEWAY_PORT = 8091
LINK_REQUEST = struct.Struct("<6H4s")
FRAME_HEADER = struct.Struct("<HH")
READ_HEADER = struct.Struct("<4H")
READ_ENTRY = {16: struct.Struct("<HH"), 32: struct.Struct("<HI")}
# Both sizes fit the 1472-byte UDP payload observed on the original client.
ADDRESS_LIMITS = {16: 366, 32: 244}
Device = namedtuple("Device", "description device_id family serial firmware clock scope dsp",
                    defaults=(None, None, None))
DiscoveredDevice = namedtuple("DiscoveredDevice",
                              "gateway description device_id family serial firmware "
                              "interface clock scope dsp",
                              defaults=(None, None, None))
BroadcastInterface = namedtuple("BroadcastInterface", "index address subnet broadcast name")

# Linux interface flags and IP ancillary-message type.
IFF_UP = 0x01
IFF_BROADCAST = 0x02
IFF_LOOPBACK = 0x08
IP_PKTINFO = 8
PACKET_INFO = struct.Struct("=I4s4s")
LIMITED_BROADCAST = IPv4Address("255.255.255.255")


class _SockaddrIPv4(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("port", ctypes.c_ushort),
                ("address", ctypes.c_ubyte * 4)]


class _InterfaceAddress(ctypes.Structure):
    pass


_InterfaceAddress._fields_ = [
    ("next", ctypes.POINTER(_InterfaceAddress)), ("name", ctypes.c_char_p),
    ("flags", ctypes.c_uint), ("address", ctypes.POINTER(_SockaddrIPv4)),
    ("netmask", ctypes.POINTER(_SockaddrIPv4)), ("broadcast", ctypes.POINTER(_SockaddrIPv4)),
    ("data", ctypes.c_void_p),
]


def engineering_value(raw, width, value_type, qbit):
    """Decode a raw word using the original Observer display conventions."""
    if value_type == "float" and width == 32:
        value = struct.unpack("<f", struct.pack("<I", raw))[0]
        return value if math.isfinite(value) else None
    if value_type == "bit" and 0 <= qbit < width:
        return 1 if raw & (1 << qbit) else -1
    if value_type in ("signed", "unsigned") and 0 <= qbit <= 31:
        if value_type == "signed" and raw & (1 << (width - 1)):
            raw -= 1 << width
        return math.ldexp(raw, -qbit)
    return None


def _announcement_fields(data, sequence):
    """Split an announcement into its tag fields; (None, reason) when malformed."""
    if len(data) < FRAME_HEADER.size:
        return None, "报文长度不足"
    reply_sequence, flags = FRAME_HEADER.unpack_from(data)
    if reply_sequence != sequence:
        return None, "请求编号不符"
    if flags != len(data) - FRAME_HEADER.size:
        return None, "长度字段不符"
    offset = FRAME_HEADER.size
    fields = {}
    while offset < len(data):
        if len(data) - offset < FRAME_HEADER.size:
            return None, "标签不完整"
        tag, size = FRAME_HEADER.unpack_from(data, offset)
        offset += FRAME_HEADER.size
        if offset + size > len(data):
            return None, "标签 {} 越界".format(tag)
        if tag in fields:
            return None, "标签 {} 重复".format(tag)
        fields[tag] = data[offset:offset + size]
        offset += size
    return fields, None


def _word(fields, tag):
    raw = fields.get(tag)
    if raw is None or len(raw) < 2:
        return None
    return struct.unpack_from("<H", raw)[0]


def _words(fields, tag):
    raw = fields.get(tag) or b""
    if len(raw) < 2:
        return ()
    return struct.unpack("<{}H".format(len(raw) // 2), raw)


def announced_scope(fields):
    """The recorder layout the gateway puts in its own announcement.

    Tags 256-270 carried the same values the original 详细信息 page prints,
    and they are per card: one unit announced 数字数据地址 0x78E0 where the
    shipped template says 0x4000, and 启动地址 is 0x9007 on the 2.0 cards but
    0xB807 on the 3.15 / 3.20 cards. Reading the layout from here is what the
    original does; no file on disk can be right for every unit.

    The keys are spelled like the card's config.ini, because the 详细信息
    page shows them under those names.
    """
    count = _word(fields, 256)
    if count is None:
        return None
    analog_regs = _words(fields, 258)
    analog_data = _words(fields, 261)
    layout = {
        "Achlcount": count,
        "Dchlcount": _word(fields, 257) or 0,
        "Achlbaseaddr": analog_regs,
        "Dchlbaseaddr": _words(fields, 259),
        "Dbitbaseaddr": _words(fields, 260),
        "Adatabaseaddr": analog_data,
        "Ddatabaseaddr": _word(fields, 262),
        "samplelenaddr": _word(fields, 263),
        "sampledivaddr": _word(fields, 264),
        "trigidxaddr": _word(fields, 265),
        "trigposaddr": _word(fields, 266),
        "trigvaladdr": _word(fields, 267),
        "runmodeaddr": _word(fields, 268),
        "startaddr": _word(fields, 269),
        "readyaddr": _word(fields, 270),
    }
    return layout


def parse_announcement(data, sequence, source_ip=None, local_ip=None):
    fields, error = _announcement_fields(data, sequence)
    if fields is None:
        return None
    if fields.get(2) != b"" or len(fields.get(7, b"")) != 2 or len(fields.get(8, b"")) != 2:
        return None
    # Some gateways echo the request's own address, others their own address.
    # Accept either so a real gateway is not dropped over this one word.
    expected = set()
    for candidate in (source_ip, local_ip):
        if candidate is not None:
            expected.add(IPv4Address(candidate).packed)
    address = fields.get(4)
    if expected and address is not None and address not in expected:
        return None
    try:
        description = fields.get(5, b"").split(b"\x00", 1)[0].decode("ascii").lower()
    except UnicodeDecodeError:
        return None
    if not description.startswith(("afe_v", "inu_v")):
        return None
    family = struct.unpack("<H", fields[8])[0]
    if family not in READ_ENTRY:
        return None
    serial = fields.get(6, b"").split(b"\x00", 1)[0].decode("ascii", "replace")
    firmware = fields.get(10, b"").split(b"\x00", 1)[0].decode("ascii", "replace")
    # Tag 9 is the gateway's own clock: three words with the same packing the
    # 校时 command writes (minute/second, day/hour, year/month). The drive's
    # vRTC_* variables are not maintained on the 3.x cards — the capture of
    # 2026-12-04 read 2001-03-132 54:140:140 there while tag 9 read the real
    # time — so this is the clock the 详细信息 page shows.
    clock = None
    raw_clock = fields.get(9)
    if raw_clock is not None and len(raw_clock) == 6:
        clock = struct.unpack("<3H", raw_clock)
    # Tag 512 is the one announcement word the 详细信息 page needs that tags
    # 256-270 do not carry: 0 on every unit captured so far (afe_v2.0,
    # afe_v3.15, inu_v2.0, inu_v3.15), which is exactly what the original
    # printed in DSP版本 while the .dev's SymSoftVer held 57 / 408. The
    # original therefore does not read SymSoftVer for that box.
    dsp = _word(fields, 512)
    return Device(description, struct.unpack("<H", fields[7])[0], family, serial,
                  firmware, clock, announced_scope(fields), dsp)


def parse_read_batch(data, sequence, device, addresses):
    entry = READ_ENTRY[device.family]
    if len(data) != READ_HEADER.size + len(addresses) * entry.size:
        return None
    reply_flags = (device.family << 8) | (len(data) - FRAME_HEADER.size)
    if READ_HEADER.unpack_from(data) != (sequence, reply_flags, device.device_id, 1):
        return None
    entries = list(entry.iter_unpack(data[READ_HEADER.size:]))
    values = dict(entries)
    if len(values) != len(entries) or values.keys() != set(addresses):
        return None
    return values


def parse_read(data, sequence, device, address):
    values = parse_read_batch(data, sequence, device, (address,))
    return None if values is None else values[address]


def read_request(sequence, device, addresses):
    payload = struct.pack("<{}H".format(len(addresses)), *addresses)
    flags = 0x8000 | (device.family << 8) | (4 + len(payload))
    return READ_HEADER.pack(sequence, flags, device.device_id, 1) + payload


def discovery_request(sequence, local_ip):
    return LINK_REQUEST.pack(sequence, 0x800C, 1, 0, 3, 4, IPv4Address(local_ip).packed)


def list_discovery_interfaces():
    """List active IPv4 addresses on interfaces that support broadcasting."""
    libc = ctypes.CDLL(None, use_errno=True)
    entries = ctypes.POINTER(_InterfaceAddress)()
    if libc.getifaddrs(ctypes.byref(entries)) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, "无法列出本机网卡地址。")

    selected = {}
    required = IFF_UP | IFF_BROADCAST
    try:
        indices = {name: index for index, name in socket.if_nameindex()}
        item_pointer = entries
        while item_pointer:
            item = item_pointer.contents
            item_pointer = item.next
            if item.flags & (required | IFF_LOOPBACK) != required:
                continue
            if not item.address or not item.netmask:
                continue
            if item.address.contents.family != socket.AF_INET:
                continue
            name = item.name.decode(errors="surrogateescape").split(":", 1)[0]
            index = indices.get(name)
            if index is None:
                continue
            address = IPv4Address(bytes(item.address.contents.address))
            netmask = IPv4Address(bytes(item.netmask.contents.address))
            try:
                subnet = IPv4Network((str(address), str(netmask)), strict=False)
            except ValueError:
                continue
            if (subnet.prefixlen >= 31 or address.is_unspecified or address.is_loopback or
                    address.is_multicast or address in (subnet.network_address, subnet.broadcast_address)):
                continue
            broadcast = LIMITED_BROADCAST
            if item.broadcast and item.broadcast.contents.family == socket.AF_INET:
                configured = IPv4Address(bytes(item.broadcast.contents.address))
                if configured == subnet.broadcast_address:
                    broadcast = configured
            selected.setdefault((index, address, subnet), BroadcastInterface(index, address, subnet, broadcast, name))
    finally:
        libc.freeifaddrs(entries)
    return tuple(selected.values())


def _discovery_reply(data, source, pending, notes=None, fallback=()):
    if len(data) < FRAME_HEADER.size:
        return None, None, None, "报文过短"
    sequence = FRAME_HEADER.unpack_from(data)[0]
    interface = pending.get(sequence)
    try:
        host = IPv4Address(source[0])
    except ValueError:
        return None, None, None, "来源地址"
    if host.is_multicast or host.is_unspecified:
        return None, None, None, "来源地址"
    if interface is None:
        # Some gateways announce on their own instead of only answering. Accept
        # such a frame when it is a well-formed announcement; the original
        # client listens for these all the time.
        device = parse_announcement(data, sequence, source_ip=host)
        if device is None:
            return None, None, None, "请求编号"
        interface = next((item for item in fallback if host in item.subnet), None)
        if interface is None:
            return None, None, None, "不在本机网段"
        if notes is not None:
            notes.append("网关 {} 主动上报，未收到对应请求。".format(host))
        return host, device, interface, None
    device = parse_announcement(data, sequence, source_ip=host, local_ip=interface.address)
    if device is None:
        return None, None, None, "报文格式或网关地址"
    if notes is not None:
        if source[1] != GATEWAY_PORT:
            notes.append("网关应答来自 UDP {} 端口".format(source[1]))
        if host not in interface.subnet:
            notes.append("网关 {} 不在本机地址 {} 的网段内".format(host, interface.address))
    return host, device, interface, None


def _send_from(connection, packet, target, interface, flags=0):
    packet_info = PACKET_INFO.pack(interface.index, interface.address.packed, b"\x00" * 4)
    connection.sendmsg([packet], [(socket.IPPROTO_IP, IP_PKTINFO, packet_info)], flags, target)


def _parse_targets(targets):
    """Validate unicast gateways entered by the operator."""
    result = []
    for value in targets or ():
        try:
            address = IPv4Address(str(value).strip())
        except ValueError as error:
            raise ValueError("设备地址 {} 无效。".format(value)) from error
        if address.is_multicast or address.is_unspecified or int(address) == 0xFFFFFFFF:
            raise ValueError("设备地址 {} 不能是广播或组播地址。".format(value))
        if address not in result:
            result.append(address)
    return result


def _probe_destinations(interface, targets):
    """The subnet broadcast, the limited broadcast, a /24 guess and any unicast gateways."""
    destinations = [interface.broadcast, LIMITED_BROADCAST]
    # A wrong netmask on the debug PC would otherwise hide the real broadcast address.
    wide = IPv4Network("{}/24".format(interface.address), strict=False).broadcast_address
    if wide not in destinations:
        destinations.append(wide)
    for address in targets:
        if address not in destinations:
            destinations.append(address)
    return destinations


def _sweep_hosts(interface):
    """Host addresses worth a unicast probe on this interface.

    Plant switches and several gateway firmwares drop broadcasts, so a converter
    that is not already known never answers the discovery broadcast: on site only
    the one v2.0 gateway appeared at start-up while the three v3.15 gateways
    stayed invisible until they were typed in by hand. A /24 is 254 datagrams of
    twenty bytes, far cheaper than a converter that cannot be reached.
    """
    subnet = interface.subnet
    if subnet.prefixlen < 24:
        # A /16 (or wider) carries tens of thousands of hosts. Sweep only the
        # /24 around this address instead of flooding the plant network.
        subnet = IPv4Network("{}/24".format(interface.address), strict=False)
    return tuple(host for host in subnet.hosts() if host != interface.address)


def discover_devices(timeout=3.0, description=None, interface=None, trace=None, local_ip=None,
                     targets=(), on_device=None, sweep=True):
    """Search from each eligible IPv4 address, or from the selected interface or address.

    Three rounds: the broadcast addresses and every gateway the operator already
    knows, then one unicast probe per host address of each /24 (the only kind of
    request some firmwares answer), then a reminder broadcast while the rest of
    the window is spent listening.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("搜索等待时间须为正数。")
    if description is not None:
        description = description.lower()
    targets = _parse_targets(targets)
    interfaces = list_discovery_interfaces()
    if interface is not None:
        interfaces = tuple(item for item in interfaces if item.name == interface)
    if local_ip is not None:
        address = IPv4Address(local_ip)
        interfaces = tuple(item for item in interfaces if item.address == address)
    if not interfaces:
        message = ("所选本机地址 {} 已不可用，请重新选择网络适配器。".format(local_ip)
                   if local_ip is not None else "没有可用的 IPv4 广播网卡。请检查连接和网卡地址。")
        if trace is not None:
            trace(message)
        raise ValueError(message)

    # Sixteen sequences per sweep batch keeps a slow gateway from being hit by a
    # wall of frames at once while still finishing a /24 in well under a second.
    sequences = SystemRandom().sample(range(65536), 8192)
    pending = {}
    devices = {}
    received = Counter()
    notes = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            connection.bind(("", LOCAL_PORT))
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            message = "本机 UDP {} 端口已被占用。请关闭正在运行的 Observer 或其他调试程序。".format(LOCAL_PORT)
            if trace is not None:
                trace(message)
            raise ValueError(message) from error
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        # A sweep leaves one datagram per unknown neighbour queued in the kernel
        # until its ARP lookup fails. The default 200 KB send buffer overflows
        # after a few dozen hosts, so give the sweep room to finish.
        try:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * 1024 * 1024)
        except OSError:
            pass
        # The socket stays non-blocking: a sweep of unknown neighbours must never
        # stall the search while the kernel waits for ARP. Waits happen in
        # select() instead.
        connection.setblocking(False)
        started = time.monotonic()
        deadline = started + timeout

        def listen(until):
            """Collect answers until ``until`` or until every request has a reply."""
            while True:
                remaining = until - time.monotonic()
                if remaining <= 0:
                    return
                readable, _, _ = select.select([connection], [], [], remaining)
                if not readable:
                    return
                try:
                    data, source = connection.recvfrom(2052)
                except BlockingIOError:
                    continue
                received["收到"] += 1
                host, device, reply_interface, rejected = _discovery_reply(
                    data, source, pending, notes, interfaces)
                if rejected is not None:
                    received[rejected] += 1
                    continue
                if description is not None and device.description != description:
                    received["机型"] += 1
                    continue
                key = (host, device.description)
                if key not in devices:
                    devices[key] = DiscoveredDevice(str(host), device.description, device.device_id,
                                                    device.family, device.serial, device.firmware,
                                                    reply_interface, device.clock,
                                                    device.scope, device.dsp)
                    if trace is not None:
                        trace("发现 {} {}，使用 {} 的本机地址 {}。".format(
                            host, device.description, reply_interface.name, reply_interface.address))
                    if on_device is not None:
                        # Report each answer immediately: the UI must not wait for the
                        # whole listen window before it can show a converter.
                        try:
                            on_device(devices[key])
                        except Exception:
                            pass

        def probe(item, destination, quiet=False, nonblocking=False):
            sequence = sequences.pop()
            if not quiet and trace is not None:
                name = "".join(character if character.isprintable() else "?" for character in item.name)
                trace("{} {} {} /{}，UDP {} → {}:{}".format(
                    "单播" if destination not in (item.broadcast, LIMITED_BROADCAST) else "广播",
                    name, item.address, item.subnet.prefixlen, LOCAL_PORT, destination, GATEWAY_PORT))
            try:
                _send_from(connection, discovery_request(sequence, item.address),
                           (str(destination), GATEWAY_PORT), item,
                           socket.MSG_DONTWAIT if nonblocking else 0)
            except OSError as error:
                if not quiet and trace is not None:
                    trace("发送到 {} 失败，系统错误码 {}。".format(destination, error.errno))
                return False
            pending[sequence] = item
            return True

        # Round 1: the broadcast addresses and every gateway already known.
        for item in interfaces:
            for destination in _probe_destinations(item, targets):
                probe(item, destination)
        listen(min(deadline, time.monotonic() + timeout * 0.3))

        # Round 2: one unicast request per host address. A gateway that ignores
        # broadcast still answers here, which is what makes an unseen converter
        # show up on the first start. Sends are non-blocking and paced: a full
        # /24 of unknown neighbours otherwise stalls the socket on ARP.
        sweep = [(item, host) for item in interfaces for host in _sweep_hosts(item)] if sweep else []
        failed = []
        for index in range(0, len(sweep), 16):
            for item, host in sweep[index:index + 16]:
                if not probe(item, host, quiet=True, nonblocking=True):
                    failed.append((item, host))
            listen(min(deadline, time.monotonic() + 0.01))
        # A datagram dropped while the neighbour table was busy gets one more
        # chance; the failed lookup is cached, so the retry is immediate.
        for item, host in failed[:256]:
            probe(item, host, quiet=True, nonblocking=True)
            listen(min(deadline, time.monotonic() + 0.005))
        if trace is not None and sweep:
            trace("已向 {} 个单播地址逐个发送搜索请求{}。".format(
                len(sweep), "，其中 {} 个重发一次".format(min(len(failed), 256)) if failed else ""))

        # Round 3: a reminder broadcast, then keep the socket open for the rest
        # of the window so a slow gateway still lands in this search.
        for item in interfaces:
            probe(item, item.broadcast)
        listen(deadline)

    if trace is not None:
        rejected = ["{} {} 个".format(reason, count) for reason, count in sorted(received.items())
                    if reason != "收到"]
        trace("已发送 {} 个请求，收到 {} 个报文，发现 {} 个匹配设备。".format(
            len(pending), received["收到"], len(devices)))
        if rejected:
            trace("过滤原因：{}。".format("、".join(rejected)))
        for note in dict.fromkeys(notes):
            trace(note)
    if not pending:
        raise ValueError("所有可用网卡均无法发送 Observer 搜索请求。")
    return tuple(devices[key] for key in sorted(devices))


def _hex_atom(data):
    return " ".join("{:02X}".format(byte) for byte in data)


def diagnose_network(target=None, timeout=2.5):
    """Probe every local address and describe each answer, for the diagnosis window.

    Returns ``(lines, devices)``; ``lines`` is a plain text report the operator can
    copy, which is what makes an unreachable gateway explainable on site.
    """
    lines = []

    def emit(text):
        lines.append(text)

    try:
        interfaces = list_discovery_interfaces()
    except OSError as error:
        emit("无法读取网卡：{}".format(error))
        return lines, ()
    if not interfaces:
        emit("没有可用的 IPv4 广播网卡。请检查网线、网卡地址或“网络适配器”设置。")
        return lines, ()
    try:
        targets = _parse_targets([target] if target else [])
    except ValueError as error:
        emit(str(error))
        return lines, ()
    emit("本机可广播地址：")
    for item in interfaces:
        emit("  {} (#{})  {} /{}  广播 {}".format(item.name, item.index, item.address,
                                                  item.subnet.prefixlen, item.broadcast))
    if targets:
        emit("指定设备地址：{}".format("、".join(str(item) for item in targets)))
    devices = {}
    received = 0
    deadline = time.monotonic() + max(timeout, 0.5)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            connection.bind(("", LOCAL_PORT))
        except OSError as error:
            emit("本机 UDP {} 端口被占用：{}".format(LOCAL_PORT, error))
            emit("请关闭正在运行的 Observer 或其它调试程序后重试。")
            return lines, ()
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        pending = {}
        sequence = SystemRandom().randrange(65536)
        for item in interfaces:
            for destination in _probe_destinations(item, targets):
                sequence = (sequence + 1) & 0xFFFF
                try:
                    _send_from(connection, discovery_request(sequence, item.address),
                               (str(destination), GATEWAY_PORT), item)
                except OSError as error:
                    emit("发送到 {} 失败：{}".format(destination, error))
                    continue
                pending[sequence] = item
                emit("发送 #{}  {} → {}:{}".format(sequence, item.address, destination, GATEWAY_PORT))
        emit("等待回复 {} 秒…".format(max(timeout, 0.5)))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            connection.settimeout(remaining)
            try:
                data, source = connection.recvfrom(2052)
            except socket.timeout:
                break
            except OSError as error:
                emit("接收失败：{}".format(error))
                break
            received += 1
            emit("")
            emit("收到 {}:{} 的 {} 字节".format(source[0], source[1], len(data)))
            emit("  " + _hex_atom(data[:64]))
            if len(data) < FRAME_HEADER.size:
                emit("  报文过短，无法解读。")
                continue
            reply_sequence = FRAME_HEADER.unpack_from(data)[0]
            fields, error = _announcement_fields(data, reply_sequence)
            if fields is None:
                emit("  无法解读：{}。".format(error))
                continue
            description = fields.get(5, b"").split(b"\x00", 1)[0].decode("ascii", "replace")
            device_id = (struct.unpack("<H", fields[7])[0]
                         if len(fields.get(7, b"")) == 2 else "?")
            family = (struct.unpack("<H", fields[8])[0]
                      if len(fields.get(8, b"")) == 2 else "?")
            serial = fields.get(6, b"").split(b"\x00", 1)[0].decode("ascii", "replace")
            emit("  描述 {}，设备号 {}，类型 {}，序列号 {}".format(
                description or "?", device_id, family, serial or "?"))
            address = fields.get(4, b"")
            if len(address) == 4:
                emit("  报文中的地址字段 {}".format(".".join(str(byte) for byte in address)))
            device = parse_announcement(data, reply_sequence)
            if device is None:
                emit("  不符合发现回复格式（描述需为 afe_v*/inu_v*，类型需为 16/32）。")
                continue
            key = (source[0], device.description)
            if key not in devices:
                devices[key] = DiscoveredDevice(source[0], device.description, device.device_id,
                                                device.family, device.serial, device.firmware,
                                                pending.get(reply_sequence), device.clock,
                                                device.scope, device.dsp)
                emit("  识别为 {} {}".format(source[0], device.description))
            else:
                emit("  与前面的回复重复。")
    emit("")
    emit("共发送 {} 个请求，收到 {} 个报文。".format(len(pending), received))
    if not received:
        emit("没有收到任何回包，按以下顺序检查：")
        emit("  1. 调试电脑的防火墙是否放行本机 UDP {}；".format(LOCAL_PORT))
        emit("     （麒麟可在“安全中心 / 防火墙”里放开该端口，或临时关闭防火墙验证）")
        emit("  2. 变频器网关与本机是否在同一广播域；")
        emit("  3. 是否还有其它 Observer 程序占用本机 UDP {}。".format(LOCAL_PORT))
        emit("若已知网关地址，可在上方填入该地址后点“添加为设备”。")
    elif not devices:
        emit("收到了回包，但没有识别为变频器，请把上面的报文行反馈给维护人员。")
    return lines, tuple(devices.values())


def _receive(connection, deadline, peer, parse):
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        connection.settimeout(remaining)
        try:
            data, source = connection.recvfrom(2052)
        except socket.timeout:
            return None
        if source != peer:
            continue
        result = parse(data)
        if result is not None:
            return result


def _discovery_destination(gateway, local_ip):
    """Use the route's local subnet broadcast if the gateway is on that subnet."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        for _, name in socket.if_nameindex():
            interface = struct.pack("256s", name.encode())
            try:
                address = fcntl.ioctl(probe.fileno(), 0x8915, interface)[20:24]  # SIOCGIFADDR
                if IPv4Address(address) != IPv4Address(local_ip):
                    continue
                mask = fcntl.ioctl(probe.fileno(), 0x891B, interface)[20:24]  # SIOCGIFNETMASK
                subnet = IPv4Network((local_ip, str(IPv4Address(mask))), strict=False)
            except (OSError, ValueError):
                continue
            if subnet.prefixlen < 31 and gateway in subnet and not gateway.is_loopback:
                if gateway == subnet.broadcast_address or gateway == subnet.network_address:
                    raise ValueError("请输入设备网关地址，不能使用广播地址或网段地址。")
                return str(subnet.broadcast_address)
            break
    return str(gateway)


def read_variables(gateway, description, addresses, device=None, timeout=2.0):
    """Discover the requested DEV on one gateway and read only its selected addresses."""
    try:
        ip = IPv4Address(gateway)
    except ValueError as error:
        raise ValueError("请输入网关的 IPv4 地址。") from error
    if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
        raise ValueError("请输入单台网关的 IPv4 地址。")
    if device is not None and (str(ip), description.lower()) != (device.gateway, device.description):
        raise ValueError("所选网关与搜索到的设备不匹配。")
    addresses = tuple(sorted(set(addresses)))
    if not addresses or addresses[0] < 0 or addresses[-1] > 0xFFFF:
        raise ValueError("变量地址超出当前读请求的范围。")
    peer = (str(ip), GATEWAY_PORT)
    sequence = SystemRandom().randrange(65536)
    interface = device.interface if device is not None else None
    if interface is None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route_probe:
            route_probe.connect(peer)
            local_ip = route_probe.getsockname()[0]
    else:
        local_ip = str(interface.address)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        try:
            connection.bind((local_ip, LOCAL_PORT))
        except OSError as error:
            if error.errno == errno.EADDRNOTAVAIL and interface is not None:
                raise ValueError("搜索时的本机地址 {} 已不可用，请重新搜索变频器。".format(local_ip)) from error
            raise
        if device is None:
            discovery = (_discovery_destination(ip, local_ip), GATEWAY_PORT)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            connection.sendto(discovery_request(sequence, local_ip), discovery)

            def match_device(data):
                found = parse_announcement(data, sequence)
                return found if found and found.description == description.lower() else None

            device = _receive(connection, time.monotonic() + timeout, peer, match_device)
            if device is None:
                raise ValueError("网关未返回与所选设备描述匹配的发现回复。")
        size = ADDRESS_LIMITS[device.family]
        values = {}
        for start in range(0, len(addresses), size):
            batch = addresses[start:start + size]
            sequence = (sequence + 1) & 0xFFFF
            request = read_request(sequence, device, batch)
            if interface is None:
                connection.sendto(request, peer)
            else:
                _send_from(connection, request, peer, interface)
            reply = _receive(connection, time.monotonic() + timeout, peer,
                             lambda data: parse_read_batch(data, sequence, device, batch))
            if reply is None:
                raise ValueError("网关未返回与所选变量匹配的读取回复。")
            values.update(reply)
        return values, device.family


def read_variable(gateway, description, address):
    values, family = read_variables(gateway, description, (address,))
    return values[address], family


def gateway_clock(gateway, description="", device=None, timeout=0.8):
    """The gateway's own clock, decoded from announcement tag 9.

    The 详细信息 page used to read the drive's vRTC_* variables. Those are not
    maintained on the 3.x cards: the 2026-12-04 capture reads year 2001, day
    132, minute 140 there, which is where "2020-02-133 04:85:85" came from. The
    announcement carries the real clock in tag 9 — the same three words 校时
    writes and the same ones our own clock_words() produces — and a unicast
    discovery request answers with a current copy.

    Returns parse_clock()'s (minute, second, day, hour, month, year), or None
    when the gateway did not answer within `timeout`.
    """
    try:
        ip = IPv4Address(gateway)
    except ValueError as error:
        raise ValueError("请输入网关的 IPv4 地址。") from error
    if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
        raise ValueError("请输入单台网关的 IPv4 地址。")
    interface = device.interface if device is not None else None
    if interface is None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route_probe:
            route_probe.connect((str(ip), GATEWAY_PORT))
            local_ip = route_probe.getsockname()[0]
    else:
        local_ip = str(interface.address)
    sequence = SystemRandom().randrange(65536)
    peer = (str(ip), GATEWAY_PORT)
    wanted = (description or "").lower()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        try:
            connection.bind((local_ip, LOCAL_PORT))
        except OSError as error:
            if error.errno == errno.EADDRNOTAVAIL and interface is not None:
                raise ValueError("搜索时的本机地址 {} 已不可用，请重新搜索变频器。".format(
                    local_ip)) from error
            raise
        request = discovery_request(sequence, local_ip)
        if interface is None:
            connection.sendto(request, peer)
        else:
            _send_from(connection, request, peer, interface)

        def match(data):
            # Gateways answer a unicast probe with the request's sequence and
            # also broadcast beacons with sequence 0; accept either.
            for number in (sequence, 0):
                found = parse_announcement(data, number, source_ip=str(ip), local_ip=local_ip)
                if found is None:
                    continue
                if wanted and found.description != wanted and found.description != "gateway":
                    continue
                return found
            return None

        found = _receive(connection, time.monotonic() + timeout, peer, match)
    if found is None or not found.clock:
        return None
    return parse_clock(found.clock)


# ------------------------------------------------------------------ writes
#
# The 2026-12-03 field captures (二期 2 MW, 三期 2 MW, 三期 1.5 MW) contain
# every command the original program can send, and they share one layout with
# the read channel:
#
#   sequence | 0x8000 | family << 8 | (length - 4) | device | 2 | (address, value)…
#
# The fourth word is 1 for a read and 2 for a write. Every write entry carries
# a value: two bytes wide on the 2.0 family and four on 2.0/3.15/3.20, with the
# upper half zero. The gateway answers by echoing the whole body with the
# 0x8000 bit cleared, so a missing echo means the frame did not get through.
#
# Everything the original program can drive is addressed the same way. The
# debug layout files carry the address in the item name (0x9000, 0xB802…) and
# the value in "value=", and the control-mode buttons carry the parameter name
# that the .dev file resolves to an address — which is why the captured
# 本地/远程 traffic writes 0x1082, the ParTQControlMode address of inu_v2.0.

WRITE_OPCODE = 2
# Gateway-level system registers, in the same block as the clock (0x0010).
SYSTEM_GATEWAY_RESET = 0x0002
SYSTEM_CLOCK = (0x0010, 0x0011, 0x0012)


def write_request(sequence, device, items):
    """One write frame carrying [(address, value), …] in a single datagram."""
    if not items:
        raise ValueError("写命令至少要有一个地址。")
    width = 4 if device.family == 32 else 2
    limit = 0xFFFFFFFF if width == 4 else 0xFFFF
    payload = bytearray()
    for address, value in items:
        if not 0 <= address <= 0xFFFF:
            raise ValueError("写地址超出范围。")
        value = int(value)
        if not -32768 <= value <= limit:
            raise ValueError("写数值超出范围。")
        payload += struct.pack("<H", address)
        payload += struct.pack("<I" if width == 4 else "<H", value & limit)
    flags = 0x8000 | (device.family << 8) | (4 + len(payload))
    return (READ_HEADER.pack(sequence, flags, device.device_id, WRITE_OPCODE)
            + bytes(payload))


def echo_of(frame):
    """The reply the gateway sends for a write frame: the same body, no 0x8000."""
    data = bytearray(frame)
    flags = struct.unpack_from("<H", data, 2)[0]
    struct.pack_into("<H", data, 2, flags & 0x7FFF)
    return bytes(data)


def parse_write_reply(data, sequence, device, items):
    try:
        return bytes(data) == echo_of(write_request(sequence, device, items))
    except ValueError:
        return None


def clock_words(moment=None):
    """The three words the original program writes when 校时 is clicked.

    The gateway keeps its clock in three consecutive system registers and
    publishes the same three words as announcement tag 9. Decoding the field
    captures against their own timestamps gives

        0x0010 = (minute << 8) | second
        0x0011 = (day << 8) | hour
        0x0012 = ((year - 1900) << 8) | (month - 1)

    and the device's tag 9 jumps to the PC's time right after each 校时, which
    is what pins the layout down (see 报文分析.md).
    """
    moment = datetime.now() if moment is None else moment
    return ((moment.minute << 8) | moment.second,
            (moment.day << 8) | moment.hour,
            ((moment.year - 1900) << 8) | (moment.month - 1))


def parse_clock(words):
    """Decode the three clock words back into minute/second/day/hour/month/year."""
    if words is None or len(words) != 3:
        return None
    minute, second = (words[0] >> 8) & 0xFF, words[0] & 0xFF
    day, hour = (words[1] >> 8) & 0xFF, words[1] & 0xFF
    year, month = 1900 + ((words[2] >> 8) & 0xFF), (words[2] & 0xFF) + 1
    return minute, second, day, hour, month, year


def write_variables(gateway, description, items, device=None, timeout=2.0,
                    expect_reply=True):
    """Send one write frame to a converter.

    Most registers are confirmed by the gateway echoing the frame. A few (the
    scope start register 0xB807 on the 3.x cards) are acted on without an echo,
    so ``expect_reply=False`` sends the frame and returns at once; the caller
    then watches the ready flag instead.
    """
    try:
        ip = IPv4Address(gateway)
    except ValueError as error:
        raise ValueError("请输入网关的 IPv4 地址。") from error
    if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
        raise ValueError("请输入单台网关的 IPv4 地址。")
    if device is not None and (str(ip), description.lower()) != (device.gateway, device.description):
        raise ValueError("所选网关与搜索到的设备不匹配。")
    items = tuple((int(address), int(value)) for address, value in items)
    peer = (str(ip), GATEWAY_PORT)
    interface = device.interface if device is not None else None
    if interface is None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route_probe:
            route_probe.connect(peer)
            local_ip = route_probe.getsockname()[0]
    else:
        local_ip = str(interface.address)
    sequence = SystemRandom().randrange(65536)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        try:
            connection.bind((local_ip, LOCAL_PORT))
        except OSError as error:
            if error.errno == errno.EADDRNOTAVAIL and interface is not None:
                raise ValueError("搜索时的本机地址 {} 已不可用，请重新搜索变频器。".format(local_ip)) from error
            raise
        if device is None:
            discovery = (_discovery_destination(ip, local_ip), GATEWAY_PORT)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            connection.sendto(discovery_request(sequence, local_ip))

            def match_device(data):
                found = parse_announcement(data, sequence)
                return found if found and found.description == description.lower() else None

            device = _receive(connection, time.monotonic() + 2, peer, match_device)
            if device is None:
                raise ValueError("网关未返回与所选设备描述匹配的发现回复。")
            sequence = (sequence + 1) & 0xFFFF
        request = write_request(sequence, device, items)
        if interface is None:
            connection.sendto(request, peer)
        else:
            _send_from(connection, request, peer, interface)
        if not expect_reply:
            return request, None, device
        reply = _receive(connection, time.monotonic() + timeout, peer,
                         lambda data: data if parse_write_reply(data, sequence, device, items) else None)
        if reply is None:
            raise ValueError("网关未确认这条写命令（{} 秒内没有回显）。".format(timeout))
        return request, reply, device
