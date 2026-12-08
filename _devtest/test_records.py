#!/usr/bin/env python3
"""Data-layer self test: fault names, card records, FTP client, FLT reader.

    python3 _devtest/test_records.py
"""

import struct
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import fault_codes            # noqa: E402
import observer_ftp           # noqa: E402
from observer_data import Device, load_device, load_fault, load_fault_bytes  # noqa: E402
import make_records           # noqa: E402
from mock_ftp import Server   # noqa: E402

SITE = ROOT.parent / "龙源变频器Observer"
if not SITE.is_dir():
    SITE = ROOT / "software"


def device_path(folder, name):
    path = SITE / folder / "devices" / name
    if not path.is_file():
        # The shipped copy names the model folders without the Chinese suffix.
        path = next(iter(sorted(SITE.glob("*/devices/" + name))), path)
    return path


class RecordNameTest(unittest.TestCase):
    def test_site_example(self):
        record = observer_ftp.parse_record_name("afe", "BZ10 3 2026-11-08 14#55#03 0x0006.flt")
        self.assertIsNotNone(record)
        self.assertEqual(record.prefix, "BZ10 3")
        self.assertEqual(record.when, datetime(2026, 11, 8, 14, 55, 3))
        self.assertEqual(record.code, 6)
        self.assertEqual(record.side, "afe")

    def test_colons_and_other_prefix(self):
        record = observer_ftp.parse_record_name("inu", "8号风机 2026-10-03 08#21#20 0x00A9.flt")
        self.assertIsNotNone(record)
        self.assertEqual(record.code, 0xA9)
        record = observer_ftp.parse_record_name("inu", "W1 2026-10-03 08:21:20 0xD1.FLT")
        self.assertIsNotNone(record)
        self.assertEqual(record.code, 0xD1)

    def test_rejects_other_names(self):
        for name in ("README.TXT", "BZ10 3 2026-13-08 14#55#03 0x0006.flt",
                     "BZ10 3 2026-11-08 14#55#03.flt", "notes.flt"):
            self.assertIsNone(observer_ftp.parse_record_name("afe", name), name)


class FaultCodeTest(unittest.TestCase):
    def test_new_manual(self):
        entry = fault_codes.describe("phase3-15mw", "afe", 0x0006)
        self.assertEqual(entry["name"], "网侧主滤波回路断开")
        self.assertIn("X11.7", entry["advice"])
        entry = fault_codes.describe("sishui-2mw", "inu", 0x00A9)
        self.assertEqual(entry["name"], "并网接触器故障")

    def test_phase2_and_phase3_differ(self):
        p2 = fault_codes.describe("phase2-2mw", "afe", 0x0006)
        p3 = fault_codes.describe("phase3-2mw", "afe", 0x0006)
        self.assertEqual(p2["name"], "主滤波回路故障")
        self.assertEqual(p3["name"], "主滤波回路故障")
        self.assertIn("2QS631", p2["advice"])
        self.assertNotEqual(p2["manual"], p3["manual"])

    def test_unknown_code(self):
        self.assertIsNone(fault_codes.describe("phase3-15mw", "afe", 0x7777))
        self.assertIsNotNone(fault_codes.describe_any("afe", 0x0006))

    def test_every_profile_maps_to_a_manual(self):
        from profiles import PROFILES
        for profile in PROFILES:
            manual = fault_codes.manual_for(profile.key)
            self.assertIn(manual, ("new", "p2", "p3"), profile.key)
            self.assertTrue(fault_codes.known_codes(manual, "afe"))
            self.assertTrue(fault_codes.known_codes(manual, "inu"))


class RecordFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="observer-test-")
        cls.device_file = device_path("Observer15_V2.2（三期1.5MW）", "afe_v3.15.dev")
        cls.files = make_records.build(cls.folder, cls.device_file, "afe", 3)

    def test_files_written(self):
        self.assertEqual(len(self.files), 3)
        for path in self.files:
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 320 * 4 * 3)

    def test_fault_reader(self):
        definition = load_device(self.device_file)
        path = sorted(Path(self.folder, "afe", "fault").glob("*.flt"))[0]
        fault = load_fault(path, definition)
        self.assertEqual(fault.code, 6)
        self.assertEqual(fault.timestamp, datetime(2026, 11, 8, 14, 51, 5))
        self.assertEqual(fault.trigger_index, make_records.TRIGGER)
        self.assertEqual(fault.sample_divider, make_records.DIVIDER)
        self.assertEqual(len(fault.samples), len(fault.channels))
        self.assertGreaterEqual(len(fault.samples), 5)
        self.assertEqual(len(fault.samples[0]), make_records.POINTS)
        self.assertTrue(any(not channel.isascii() for channel in fault.channels))

    def test_ftp_client(self):
        server = Server(self.folder).start()
        client = observer_ftp.FaultClient("127.0.0.1", port=server.port,
                                          user="anonymous", password="x", timeout=3)
        try:
            records = client.list_faults("afe")
            self.assertEqual(len(records), 3)
            self.assertEqual(records[-1].code, 0x0006)
            self.assertEqual({record.code for record in records}, {0x0006, 0x006C, 0x0040})
            self.assertGreaterEqual(records[0].when, records[-1].when)
            downloaded = client.download(records[0], Path(self.folder) / "download")
            self.assertEqual(downloaded.read_bytes(),
                             (Path(self.folder) / "afe" / "fault" / records[0].name).read_bytes())
        finally:
            client.close()
            server.stop()

    def test_ftp_without_cwd(self):
        # The card in the field answers 500 to CWD but lists afe/fault fine;
        # the 1.8.4 probe turned that into "目录不存在" and the page came up
        # empty. Listing must not depend on CWD.
        server = Server(self.folder, supports_cwd=False).start()
        client = observer_ftp.FaultClient("127.0.0.1", port=server.port,
                                          user="anonymous", password="x", timeout=3)
        try:
            records = client.list_faults("afe")
            self.assertEqual(len(records), 3)
        finally:
            client.close()
            server.stop()

    def test_missing_directory_is_empty(self):
        # The cards answer 550 both for "no records" and "no such folder"; the
        # page shows an empty list either way instead of an error nobody can
        # act on. Probing with CWD (1.8.4) broke cards that refuse CWD.
        server = Server(Path(self.folder) / "empty").start()
        (Path(self.folder) / "empty").mkdir(exist_ok=True)
        client = observer_ftp.FaultClient("127.0.0.1", port=server.port, timeout=3)
        try:
            self.assertEqual(client.list_faults("afe"), [])
        finally:
            client.close()
            server.stop()


class FaultPathTest(unittest.TestCase):
    """The fault folder is found from the gateway's own file, /disk or not."""

    def test_disk_level_is_dropped(self):
        # inu.ini on the card: [dir] fault=/disk/inu/fault. The card dump keeps
        # inu/fault at the root, so the FTP path must not carry the disk level.
        paths = observer_ftp.fault_paths("inu", "/disk/inu/fault")
        self.assertIn("inu/fault", paths)
        self.assertIn("/inu/fault", paths)
        self.assertIn("disk/inu/fault", paths)
        # Whatever the gateway names first, the /disk level is always offered
        # both with and without, so one generation's layout cannot hide the other.
        self.assertEqual({path.lstrip("/") for path in paths},
                         {"disk/inu/fault", "inu/fault"})

    def test_without_a_gateway_file_the_old_layout_still_works(self):
        paths = observer_ftp.fault_paths("afe")
        self.assertIn("afe/fault", paths)
        self.assertIn("disk/afe/fault", paths)
        self.assertNotIn("", paths)

    def test_ini_value_reads_the_dir_section(self):
        text = "[device]\r\nname=inu_v2.0\r\n[dir]\r\nfault=/disk/inu/fault\r\nevent=x\r\n"
        self.assertEqual(observer_ftp._ini_value(text, "dir", "fault"), "/disk/inu/fault")
        self.assertIsNone(observer_ftp._ini_value(text, "scope", "fault"))


class FaultChannel16Test(unittest.TestCase):
    """16-bit records carry a big-endian int16 in the first two of four bytes."""

    def record(self, raw_samples, definition):
        preamble = struct.pack("<I", 100) + b"inu_v2.0\x00"
        header = struct.pack("<H12I", 16, 0x0001, 2021, 1, 27, 11, 39, 57,
                             800, 1, 400, 1, 0)
        descriptor = struct.pack("<H", 0x1818)
        data = preamble + header + descriptor + raw_samples
        if definition is not None:
            definition = Device({}, [], [dict(definition, address=0x1818)])
        return load_fault_bytes(data, definition)

    def test_big_endian_sample(self):
        # value -8448 (= 0xDF00 as a signed 16-bit) with qbit 3 -> -1056.
        # Bytes 00 DF 00 00 read little-endian would give 57088 -> 7136 V,
        # the jagged axis the field reported.
        definition = {"name": "mpr_ugab", "type": "signed", "qbit": 3, "unit": "V"}
        samples = b"".join(struct.pack(">h", value) + b"\x00\x00"
                           for value in (-8448, 0, 223) * 267)
        samples = samples[:800 * 4]
        fault = self.record(samples, definition)
        self.assertEqual(fault.units[0], "V")
        self.assertAlmostEqual(fault.samples[0][0], -1056.0)
        self.assertAlmostEqual(fault.samples[0][1], 0.0)
        self.assertAlmostEqual(fault.samples[0][2], 223 / 8.0)

    def test_missing_definition_stays_a_signed_integer(self):
        # An address the .dev does not define used to come back as raw 32-bit
        # words labelled 原始值; it must stay one sample per address.
        samples = b"".join(struct.pack(">h", value) + b"\x00\x00"
                           for value in (-2, 300, 0) * 267)
        samples = samples[:800 * 4]
        fault = self.record(samples, None)
        self.assertEqual(fault.samples[0][:3], (-2, 300, 0))
        self.assertEqual(fault.units[0], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
