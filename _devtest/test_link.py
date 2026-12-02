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
                 extra=b""):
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
    tags += struct.pack("<HH", 10, len(firmware) + 1) + firmware.encode("ascii") + b"\x00"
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

    def test_rejects_an_unknown_sequence(self):
        _host, device, _interface, rejected = self.reply(
            announcement(8, address="10.9.0.5"), ("10.9.0.5", 8091))
        self.assertIsNone(device)
        self.assertEqual(rejected, "请求编号")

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


class CommandTests(unittest.TestCase):
    def test_frame_layout_is_learned_and_rebuilt(self):
        captured = bytes.fromhex("08000e900200010002b80100")
        template = link.CommandTemplate.learn(captured, 0xB802)
        self.assertEqual(template.address_offset, 8)
        self.assertEqual(template.value_size, 2)
        # the learned frame keeps everything except the target address and value
        self.assertEqual(template.frame.hex(), "08000e900200010000000000")
        built = template.build(0x1234, 0xB809, 5)
        self.assertEqual(built, bytes.fromhex("34120e900200010009b80500"))

    def test_setting_round_trip(self):
        template = link.CommandTemplate.learn(bytes.fromhex("08000e900200010002b80100"), 0xB802)
        again = link.CommandTemplate.from_setting(template.as_setting())
        self.assertEqual(again.build(7, 0xB801, 1), template.build(7, 0xB801, 1))

    def test_unknown_address_is_refused(self):
        with self.assertRaises(ValueError):
            link.CommandTemplate.learn(bytes.fromhex("08000e900200010002b80100"), 0xB801)

    def test_short_frame_is_refused(self):
        with self.assertRaises(ValueError):
            link.CommandTemplate.learn(b"\x00\x01\x02\x03", 0xB802)

    def test_hex_dump_and_plain_text_are_parsed(self):
        dump = ("0000  08 00 0e 90 02 00 01 00  02 b8 01 00   ................")
        self.assertEqual(link.parse_hex_text(dump), bytes.fromhex("08000e900200010002b80100"))
        self.assertEqual(link.parse_hex_text("0x08,0x00,0x0e,0x90"), bytes.fromhex("08000e90"))
        self.assertEqual(link.parse_hex_text("08 00 0e 90"), bytes.fromhex("08000e90"))

    def test_odd_hex_is_refused(self):
        with self.assertRaises(ValueError):
            link.parse_hex_text("08 0 0e 90")