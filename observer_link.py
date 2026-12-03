"""Native UDP device discovery and read-only Observer variable queries."""

import binascii
from collections import Counter, namedtuple
import ctypes
import errno
from ipaddress import IPv4Address, IPv4Network
import fcntl
import math
from random import SystemRandom
import re
import select
import socket
import struct
import time


LOCAL_PORT = 8090
GATEWAY_PORT = 8091
LINK_REQUEST = struct.Struct("<6H4s")
FRAME_HEADER = struct.Struct("<HH")
READ_HEADER = struct.Struct("<4H")
READ_ENTRY = {16: struct.Struct("<HH"), 32: struct.Struct("<HI")}
# Both sizes fit the 1472-byte UDP payload observed on the original client.
ADDRESS_LIMITS = {16: 366, 32: 244}
Device = namedtuple("Device", "description device_id family serial firmware")
DiscoveredDevice = namedtuple("DiscoveredDevice",
                              "gateway description device_id family serial firmware interface")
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
    return Device(description, struct.unpack("<H", fields[7])[0], family, serial, firmware)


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
                                                    reply_interface)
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
                                                pending.get(reply_sequence))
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


def read_variables(gateway, description, addresses, device=None):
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

            device = _receive(connection, time.monotonic() + 2, peer, match_device)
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
            reply = _receive(connection, time.monotonic() + 2, peer,
                             lambda data: parse_read_batch(data, sequence, device, batch))
            if reply is None:
                raise ValueError("网关未返回与所选变量匹配的读取回复。")
            values.update(reply)
        return values, device.family


def read_variable(gateway, description, address):
    values, family = read_variables(gateway, description, (address,))
    return values[address], family


# ---------------------------------------------------------------- commands
#
# The read channel is fully evidenced by the field captures. The write frames
# the original program sends when a debug button is pressed were never
# captured, so a command frame is not built from guesses: the program learns
# the layout from one captured original frame and then patches only the
# sequence number, the command address and the value.

class CommandTemplate(object):
    """Layout of one original command frame, with the target left as a hole."""

    def __init__(self, frame, address_offset, value_size=2):
        self.frame = bytes(frame)
        self.address_offset = int(address_offset)
        self.value_size = int(value_size)
        if self.value_size not in (2, 4):
            raise ValueError("命令数值只能是 2 或 4 字节。")
        if len(self.frame) < self.address_offset + 2 + self.value_size:
            raise ValueError("命令帧长度不足以容纳地址和数值。")

    @property
    def length(self):
        return len(self.frame)

    @classmethod
    def learn(cls, data, address, value_size=2):
        """Zero the command address and value so any command can reuse the frame."""
        data = bytes(data)
        if len(data) < 12:
            raise ValueError("命令帧太短，至少需要 12 字节。")
        needle = struct.pack("<H", address)
        offset = data.find(needle, 8)
        if offset < 0:
            raise ValueError("报文里找不到命令地址 0x{:04X}。".format(address))
        if len(data) < offset + 2 + value_size:
            raise ValueError("报文在地址后面缺少 {} 字节数值。".format(value_size))
        frame = bytearray(data)
        frame[offset:offset + 2] = b"\x00\x00"
        frame[offset + 2:offset + 2 + value_size] = b"\x00" * value_size
        return cls(bytes(frame), offset, value_size)

    def build(self, sequence, address, value):
        if not 0 <= address <= 0xFFFF:
            raise ValueError("命令地址超出范围。")
        data = bytearray(self.frame)
        struct.pack_into("<H", data, 0, int(sequence) & 0xFFFF)
        struct.pack_into("<H", data, self.address_offset, address)
        if self.value_size == 4:
            struct.pack_into("<I", data, self.address_offset + 2, int(value) & 0xFFFFFFFF)
        else:
            struct.pack_into("<H", data, self.address_offset + 2, int(value) & 0xFFFF)
        return bytes(data)

    def as_setting(self):
        return {"frame": binascii.hexlify(self.frame).decode("ascii"),
                "address_offset": self.address_offset,
                "value_size": self.value_size}

    @classmethod
    def from_setting(cls, data):
        if not isinstance(data, dict) or "frame" not in data:
            raise ValueError("命令帧设置不完整。")
        try:
            frame = binascii.unhexlify(str(data["frame"]).strip())
            offset = int(data["address_offset"])
            size = int(data.get("value_size", 2))
        except (TypeError, ValueError) as error:
            raise ValueError("命令帧设置无效。") from error
        return cls(frame, offset, size)


def parse_hex_text(text):
    """Bytes from a pasted hex dump, a plain hex string or 0x separated bytes."""
    text = str(text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    dump = any(re.match(r"^[0-9a-fA-F]{4,8}\s{2}", line) for line in lines)
    if dump:
        data = bytearray()
        for line in lines:
            parts = line.split("  ")
            if not re.match(r"^[0-9a-fA-F]{4,8}$", parts[0]):
                continue
            for part in parts[1:]:
                tokens = part.split()
                if not tokens:
                    continue
                if not all(re.match(r"^[0-9a-fA-F]{2}$", token) for token in tokens):
                    break
                data.extend(int(token, 16) for token in tokens)
    else:
        cleaned = re.sub(r"0x|,|;|:|\||\\x", " ", text, flags=re.IGNORECASE)
        chunks = cleaned.split()
        if not chunks:
            raise ValueError("没有可解析的十六进制内容。")
        data = bytearray()
        for chunk in chunks:
            if not re.match(r"^[0-9a-fA-F]+$", chunk) or len(chunk) % 2:
                raise ValueError("“{}” 不是完整的十六进制字节。".format(chunk))
            data.extend(binascii.unhexlify(chunk))
    if not data:
        raise ValueError("没有解析出任何字节。")
    return bytes(data)


def send_command(gateway, packet, timeout=1.5):
    """Send one command frame to the gateway and return the raw reply or None."""
    try:
        ip = IPv4Address(gateway)
    except ValueError as error:
        raise ValueError("请输入网关的 IPv4 地址。") from error
    if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
        raise ValueError("请输入单台网关的 IPv4 地址。")
    peer = (str(ip), GATEWAY_PORT)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.bind(("", 0))
        connection.sendto(packet, peer)
        return _receive(connection, time.monotonic() + timeout, peer, lambda data: data)