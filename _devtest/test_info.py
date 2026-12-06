#!/usr/bin/env python3
"""Details page: the original's field names and the config.ini values.

Runs headless:  xvfb-run -a python3 -m unittest _devtest.test_info
"""

from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import observer_ui  # noqa: E402
from observer_link import DiscoveredDevice  # noqa: E402
from profiles import PROFILES  # noqa: E402


class StubApp(object):
    def __init__(self):
        self.desktop = observer_ui.MdiDesktop()
        self.model_choice = {}
        self.sessions = {}
        self.devices = ()
        self.root = ROOT / "software"
        self.messages = []
        self.status = Gtk.Label()

    def show_message(self, text):
        self.messages.append(text)


def sishui_profile():
    return next(item for item in PROFILES if item.key == "sishui-2mw")


class InfoPageTest(unittest.TestCase):
    def setUp(self):
        # No FTP and no gateway in a unit test: the page must fall back to the
        # shipped config.ini and the DSP version read is stubbed.
        self._live = observer_ui.live_section
        self._clock = observer_ui.gateway_clock
        self._version = observer_ui.InfoDialog.read_version
        observer_ui.live_section = lambda *_args, **_kwargs: (None, None)
        observer_ui.gateway_clock = lambda *_args, **_kwargs: None
        observer_ui.InfoDialog.read_version = lambda self: "2.7"
        self.app = StubApp()
        self.parent = Gtk.Window()
        self.parent.root = ROOT / "software"
        self.device = DiscoveredDevice(
            gateway="127.0.0.1", description="inu_v3.20", device_id=2, family=32,
            serial="BZ02", firmware="1.01d", interface=None, clock=None)
        self.session = observer_ui.Session(self.app.root, self.device,
                                           sishui_profile(), self.app)

    def tearDown(self):
        observer_ui.live_section = self._live
        observer_ui.gateway_clock = self._clock
        observer_ui.InfoDialog.read_version = self._version
        self.parent.destroy()

    def tearDown_window(self, window):
        window._stopped = True
        window.destroy()

    def test_the_details_use_the_original_field_names(self):
        window = observer_ui.InfoDialog(self.parent, self.session, self.device)
        try:
            labels = window.field_labels
            # The original's own keys, recovered from Observer(full).exe.
            for name in ("设备名称", "设备说明", "网关版本", "DSP版本", "设备时钟",
                         "引用文件", "ID号", "参数个数", "变量个数",
                         "模拟通道个数", "模拟通道地址0", "模拟通道地址5",
                         "模拟数据地址0", "模拟数据地址5",
                         "数字通道个数", "数字数据地址",
                         "采样长度地址", "采样分频地址", "触发通道地址", "触发位置地址",
                         "触发值地址", "运行模式地址", "启动地址", "就绪地址"):
                self.assertIn(name, labels, name)
            # Invented labels from the previous layout must be gone, and so must
            # the summed rows: the original lists one row per channel.
            for name in ("机 型", "版本", "序列号", "参数 / 变量", "数据块起点",
                         "长度寄存器", "分频寄存器", "触发通道 / 位置",
                         "模拟通道地址", "模拟数据地址", "数字通道地址", "数字比特地址"):
                self.assertNotIn(name, labels, name)
        finally:
            self.tearDown_window(window)

    def test_scope_values_come_from_the_ini_not_the_dev(self):
        window = observer_ui.InfoDialog(self.parent, self.session, self.device)
        try:
            labels = window.field_labels
            self.assertEqual(labels["启动地址"].get_text(), "0xB807")
            # .dev carries ParScopeDigtalTrigChl 0x10BB on the AFE and no
            # trigger register on the INU; the original page shows the SD
            # card's trigidxaddr, which is the first channel register.
            self.assertEqual(labels["触发通道地址"].get_text(), "0x10C8")
            self.assertEqual(labels["数字通道个数"].get_text(), "0 个")
            self.assertEqual(labels["数字数据地址"].get_text(), "0x4000")
            self.assertEqual(labels["采样长度地址"].get_text(), "0x10DD")
            self.assertEqual(labels["DSP版本"].get_text(), "2.7")
        finally:
            self.tearDown_window(window)

    def test_numbered_data_addresses_are_shown(self):
        section = {
            "achlcount": "6", "achlbaseaddr": "0x10C8",
            "adatabaseaddr": "0x2000",
            "adatabaseaddr3": "0x2000", "adatabaseaddr4": "0x3000",
            "adatabaseaddr5": "0x3400", "ddatabaseaddr": "0x84A0",
            "dchlcount": "0", "dchlbaseaddr": "0x10C8", "dbitbaseaddr": "0x10C8",
        }
        saved = observer_ui.sd_section
        observer_ui.sd_section = lambda *_args, **_kwargs: (section, "test")
        try:
            window = observer_ui.InfoDialog(self.parent, self.session, self.device)
            try:
                labels = window.field_labels
                self.assertEqual(labels["模拟数据地址3"].get_text(), "0x2000")
                self.assertEqual(labels["模拟数据地址4"].get_text(), "0x3000")
                self.assertEqual(labels["模拟数据地址5"].get_text(), "0x3400")
                self.assertEqual(labels["数字数据地址"].get_text(), "0x84A0")
            finally:
                self.tearDown_window(window)
        finally:
            observer_ui.sd_section = saved


class VersionFormatTest(unittest.TestCase):
    def test_the_version_is_the_announcement_word(self):
        # The original printed 0 on every captured unit while SymSoftVer held
        # 57 / 408, so the word from announcement tag 512 is shown as it is.
        self.assertEqual(observer_ui.InfoDialog.format_version(0), "0")
        self.assertEqual(observer_ui.InfoDialog.format_version(27), "27")
        self.assertEqual(observer_ui.InfoDialog.format_version(None), "—")


if __name__ == "__main__":
    unittest.main(verbosity=2)
