#!/usr/bin/env python3
"""Unit tests for discovery replies and unicast probing.

Run from the program directory:

    python3 -m unittest _devtest.test_link -v
"""

import socket
import struct
import unittest

import observer_link as link
from ipaddress import IPv4Address, IPv4Network


def announcement(sequence, description="afe_v3.15", device_id=3, family=32,
                 address="10.9.0.5", serial="S1", firmware="V1", with_address=True,
                 clock=None, extra=b"", scope_tags=b""):
    """Build a gateway discovery reply exactly as captured from the field."""
    tags = struct.pack("<HH", 2, 0)
    if with_address:
        tags += struct.pack("<HH", 4, 4) + socket.inet_aton(address)
    payload = description.encode("ascii") + b"\x00"
    tags += struct.pack("<HH", 5, len(payload)) + payload
    payload = serial.encode("ascii") + b"\x00"
    tags += struct.pack("<HH", 6, len(payload)) + payload
    tags += struct.pack("<HH", 7, 2) + struct.pack("<H", device_id)
    tags += struct.pack("<HH", 8, 2) + struct.pack("<H", family)
    if clock is not None:
        tags += struct.pack("<HH", 9, 6) + struct.pack("<3H", *clock)
    tags += struct.pack("<HH", 10, len(firmware) + 1) + firmware.encode("ascii") + b"\x00"
    tags += scope_tags
    return struct.pack("<HH", sequence, len(tags)) + tags + extra


class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.interface = link.BroadcastInterface(
            2, IPv4Address("10.9.0.1"), IPv4Network("10.9.0.0/24"),
            IPv4Address("10.9.0.255"), "eth0")

    def reply(self, data, source, notes=None):
        return link._discovery_reply(data, source, {7: self.interface}, notes)

    def test_accepts_a_normal_reply(self):
        host, device, interface, rejected = self.reply(
            announcement(7, address="10.9.0.5"), ("10.9.0.5", 8091))
        self.assertIsNone(rejected)
        self.assertEqual(str(host), "10.9.0.5")
        self.assertEqual(device.description, "afe_v3.15")
        self.assertEqual(device.family, 32)
        self.assertIs(interface, self.interface)

    def test_accepts_a_reply_from_another_source_port(self):
        notes = []
        host, device, _interface, rejected = self.reply(
            announcement(7, address="10.9.0.5"), ("10.9.0.5", 8090), notes)
        self.assertIsNone(rejected)
        self.assertEqual(device.description, "afe_v3.15")
        self.assertTrue(any("8090" in note for note in notes), notes)

    def test_accepts_a_gateway_outside_the_local_subnet(self):
        notes = []
        host, device, _interface, rejected = self.reply(
            announcement(7, address="10.8.4.9"), ("10.8.4.9", 8091), notes)
        self.assertIsNone(rejected)
        self.assertEqual(str(host), "10.8.4.9")
        self.assertTrue(any("网段" in note for note in notes), notes)

    def test_accepts_a_reply_that_echoes_the_local_address(self):
        packet = announcement(7, address="10.9.0.1")
        host, device, _interface, rejected = self.reply(packet, ("10.9.0.5", 8091))
        self.assertIsNone(rejected)
        self.assertEqual(str(host), "10.9.0.5")

    def test_accepts_a_reply_without_address_tag(self):
        packet = announcement(7, with_address=False)
        _host, device, _interface, rejected = self.reply(packet, ("10.9.0.5", 8091))
        self.assertIsNone(rejected)
        self.assertEqual(device.description, "afe_v3.15")

    def test_unsolicited_announcement_needs_a_matching_interface(self):
        # A gateway may announce without being asked; that frame has no pending
        # sequence, so it is accepted only when an interface owns its subnet.
        _host, device, _interface, rejected = self.reply(
            announcement(8, address="10.9.0.5"), ("10.9.0.5", 8091))
        self.assertIsNone(device)
        self.assertEqual(rejected, "不在本机网段")

    def test_unsolicited_announcement_is_accepted_with_a_route(self):
        notes = []
        host, device, interface, rejected = link._discovery_reply(
            announcement(8, address="10.9.0.5"), ("10.9.0.5", 8091), {}, notes,
            (self.interface,))
        self.assertIsNone(rejected)
        self.assertEqual(str(host), "10.9.0.5")
        self.assertEqual(device.description, "afe_v3.15")
        self.assertIs(interface, self.interface)
        self.assertTrue(any("主动上报" in note for note in notes), notes)

    def test_rejects_a_mismatched_address(self):
        _host, device, _interface, rejected = self.reply(
            announcement(7, address="10.9.0.9"), ("10.9.0.5", 8091))
        self.assertIsNone(device)
        self.assertEqual(rejected, "报文格式或网关地址")

    def test_rejects_a_truncated_packet(self):
        data = announcement(7, address="10.9.0.5")[:-3]
        _host, device, _interface, rejected = self.reply(data, ("10.9.0.5", 8091))
        self.assertIsNone(device)
        self.assertEqual(rejected, "报文格式或网关地址")

    def test_rejects_a_foreign_description(self):
        _host, device, _interface, rejected = self.reply(
            announcement(7, description="xyz_v1.0", address="10.9.0.5"),
            ("10.9.0.5", 8091))
        self.assertIsNone(device)
        self.assertEqual(rejected, "报文格式或网关地址")


class FieldTests(unittest.TestCase):
    def test_duplicate_tags_are_reported(self):
        packet = announcement(7)
        fields, error = link._announcement_fields(packet, 7)
        self.assertIsNone(error)
        self.assertEqual(fields[7], struct.pack("<H", 3))
        broken = packet + struct.pack("<HH", 7, 2) + struct.pack("<H", 3)
        # the length word now disagrees, so the packet must simply be refused
        fields, error = link._announcement_fields(broken, 7)
        self.assertIsNone(fields)
        self.assertIsNotNone(error)

    def test_length_field_is_checked(self):
        packet = bytearray(announcement(7))
        struct.pack_into("<H", packet, 2, 1)
        fields, error = link._announcement_fields(bytes(packet), 7)
        self.assertIsNone(fields)
        self.assertEqual(error, "长度字段不符")

    def test_announcement_carries_the_gateway_clock(self):
        # Words taken from the 2026-12-04 capture: 19:57:32 on 2026-12-04. The
        # drive's own vRTC_* variables read 2001-03-132 54:140:140 there, which
        # is why the page now uses tag 9.
        words = (0x3920, 0x0413, 0x7E0B)
        found = link.parse_announcement(announcement(0, clock=words), 0,
                                        source_ip="10.9.0.5")
        self.assertIsNotNone(found)
        self.assertEqual(found.clock, words)
        self.assertEqual(link.parse_clock(found.clock), (57, 32, 4, 19, 12, 2026))

    def test_announcement_without_a_clock(self):
        found = link.parse_announcement(announcement(0), 0, source_ip="10.9.0.5")
        self.assertIsNotNone(found)
        self.assertIsNone(found.clock)

    def test_announcement_carries_the_scope_layout(self):
        # Tags 256-270 and 512 as captured from an afe_v3.15 gateway. These are
        # the exact values the original 详细信息 page prints, including the
        # 0xB807 start register the 3.x cards act on but do not echo.
        def tag(number, payload):
            return struct.pack("<HH", number, len(payload)) + payload

        def words(*values):
            return struct.pack("<{}H".format(len(values)), *values)

        extra = b"".join((
            tag(256, words(6)),
            tag(257, words(0)),
            tag(258, words(0x108C, 0x108D, 0x108E, 0x108F, 0x1090, 0x1091)),
            tag(259, b""),
            tag(260, b""),
            tag(261, words(0x2000, 0x2400, 0x2800, 0x2C00, 0x3000, 0x3400)),
            tag(262, words(0x4000)),
            tag(263, words(0x10A1)),
            tag(264, words(0x10A3)),
            tag(265, words(0x108C)),
            tag(266, words(0x10A2)),
            tag(267, words(0)),
            tag(268, words(0x10A5)),
            tag(269, words(0xB807)),
            tag(270, words(0x1803)),
            tag(512, words(0)),
        ))
        found = link.parse_announcement(announcement(0, scope_tags=extra), 0,
                                        source_ip="10.9.0.5")
        self.assertIsNotNone(found)
        layout = found.scope
        self.assertEqual(layout["Achlcount"], 6)
        self.assertEqual(layout["Dchlcount"], 0)
        self.assertEqual(layout["Achlbaseaddr"][0], 0x108C)
        self.assertEqual(layout["Adatabaseaddr"],
                         (0x2000, 0x2400, 0x2800, 0x2C00, 0x3000, 0x3400))
        self.assertEqual(layout["startaddr"], 0xB807)
        self.assertEqual(layout["readyaddr"], 0x1803)
        self.assertEqual(found.dsp, 0)


class TargetTests(unittest.TestCase):
    def test_targets_are_validated_and_deduplicated(self):
        targets = link._parse_targets(["10.1.51.154", " 10.1.51.154 ", "10.1.51.155"])
        self.assertEqual([str(item) for item in targets], ["10.1.51.154", "10.1.51.155"])
        for bad in ("255.255.255.255", "224.0.0.1", "0.0.0.0", "abc"):
            with self.assertRaises(ValueError):
                link._parse_targets([bad])

    def test_probe_destinations_cover_broadcasts_and_targets(self):
        interface = link.BroadcastInterface(
            2, IPv4Address("10.1.51.246"), IPv4Network("10.1.51.0/24"),
            IPv4Address("10.1.51.255"), "enp2s0")
        destinations = link._probe_destinations(interface, [IPv4Address("10.1.51.154")])
        self.assertEqual(str(destinations[0]), "10.1.51.255")
        self.assertIn("255.255.255.255", [str(item) for item in destinations])
        self.assertIn("10.1.51.154", [str(item) for item in destinations])
        self.assertEqual(len(destinations), len(set(destinations)))

    def test_probe_destinations_guess_a_24_bit_broadcast(self):
        # A /16 netmask would hide the real broadcast address of the gateway.
        interface = link.BroadcastInterface(
            2, IPv4Address("10.1.51.246"), IPv4Network("10.1.0.0/16"),
            IPv4Address("10.1.255.255"), "enp2s0")
        destinations = [str(item) for item in link._probe_destinations(interface, [])]
        self.assertIn("10.1.51.255", destinations)


if __name__ == "__main__":
    unittest.main()

