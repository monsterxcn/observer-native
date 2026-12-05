#!/usr/bin/env python3
"""Fault browser: the right-hand cards follow the selected record.

Runs headless:  xvfb-run -a python3 -m unittest _devtest.test_fault_window
"""

from datetime import datetime
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import observer_ftp  # noqa: E402
import observer_ui  # noqa: E402


class StubApp(object):
    def __init__(self):
        self.desktop = observer_ui.MdiDesktop()
        self.model_choice = {}
        self.sessions = {}
        self.devices = ()
        self.root = ROOT / "software"
        self.messages = []
        self.status = Gtk.Label()

    def serial_for(self, *_args):
        return "XZ42"

    def show_message(self, text):
        self.messages.append(text)


RECORD = observer_ftp.FaultRecord(
    "afe", "BZ10 2026-11-08 14#55#03 0x0006.flt", "BZ10",
    datetime(2026, 11, 8, 14, 55, 3), 0x0006,
    "/afe/fault/BZ10 2026-11-08 14#55#03 0x0006.flt")


class FaultDetailTest(unittest.TestCase):
    def test_the_first_record_fills_the_details(self):
        # The list selects several rows for 下载, so its selection mode is
        # MULTIPLE — where Gtk.TreeSelection.get_selected() returns None. The
        # detail cards must still read the first selected row.
        window = observer_ui.FaultBrowserWindow(StubApp(), "127.0.0.1", "afe_v3.15")
        try:
            window._loaded("afe", [RECORD], None)
            self.assertIsNotNone(window.selected_record())
            self.assertEqual(window.detail_labels["故障名称"].get_text(), "网侧主滤波回路断开")
            self.assertEqual(window.detail_labels["故障代码"].get_text(), "0x0006（6）")
            self.assertIn("X11.7", window.advice.get_text())
            self.assertTrue(window.open_button.get_sensitive())
        finally:
            window.close()

    def test_an_empty_folder_shows_no_error(self):
        window = observer_ui.FaultBrowserWindow(StubApp(), "127.0.0.1", "afe_v3.15")
        try:
            window._loaded("afe", [], None)
            self.assertIsNone(window.selected_record())
            self.assertIn("没有故障记录", window.status.get_text())
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
