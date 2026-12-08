"""Model-switch regression test: open windows must follow the new .dev.

Run under the lab display:  DISPLAY=:99 xvfb-run -a python3 _devtest/test_ui_model.py
"""

import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import observer_ui  # noqa: E402
from observer_link import DiscoveredDevice  # noqa: E402
from profiles import profile_dir  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent.parent / "龙源变频器Observer"
if not ROOT.is_dir():
    ROOT = Path(__file__).resolve().parent.parent / "software"


class ModelSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Gtk.Application(application_id="local.test.observer")
        cls.window = observer_ui.ObserverWindow(cls.app, ROOT)
        device = DiscoveredDevice("10.9.0.2", "afe_v2.0", 3, 32, "", "", None)
        cls.device = device
        cls.window.devices = (device,)
        cls.session = cls.window.session_for(device)
        layout = profile_dir(ROOT, cls.session.profile) / "debug" / "小平台调试界面.dbg"
        cls.debug = observer_ui.DebugWindow(cls.window, device.gateway, device.description, layout)
        cls.window.desktop.add_child(cls.debug)

    def test_default_profile_is_phase2(self):
        self.assertEqual(self.session.profile.key, "phase2-2mw")

    def test_switch_rebinds_open_window(self):
        before = self.debug.session_for("afe_v2.0")
        self.assertIs(before, self.window.sessions[("10.9.0.2", "afe_v2.0")])
        self.window.model_choice["afe_v2.0"] = "phase3-2mw"
        self.window.switch_model("afe_v2.0")
        after = self.debug.session_for("afe_v2.0")
        self.assertIsNot(after, before)
        self.assertEqual(after.profile.key, "phase3-2mw")
        self.assertIs(self.debug.registrations["afe_v2.0"][0], after)
        self.assertFalse(after.stopped)
        self.assertTrue(before.stopped)

    def test_diagram_uses_new_session(self):
        if self.window.model_choice.get("afe_v2.0") != "phase3-2mw":
            self.window.model_choice["afe_v2.0"] = "phase3-2mw"
            self.window.switch_model("afe_v2.0")
        session = self.debug.session_for("afe_v2.0")
        self.assertEqual(session.profile.key, "phase3-2mw")
        self.assertIs(self.debug.diagram._session("afe"), session)


class DeviceTreeTest(unittest.TestCase):
    """A gateway that answers twice must still own one row per side."""

    def test_duplicate_replies_collapse(self):
        afe = DiscoveredDevice("10.9.0.2", "afe_v2.0", 3, 32, "BZ01", "", None)
        inu = DiscoveredDevice("10.9.0.2", "inu_v2.0", 2, 32, "BZ01", "", None)
        duplicates = observer_ui.dedupe_devices([afe, inu, afe], [inu])
        self.assertEqual([device.description for device in duplicates],
                         ["afe_v2.0", "inu_v2.0"])

    def test_merge_keeps_manual_devices(self):
        app = Gtk.Application(application_id="local.test.observer.tree")
        window = observer_ui.ObserverWindow(app, ROOT)
        device = DiscoveredDevice("10.9.0.2", "afe_v2.0", 3, 32, "BZ01", "", None)
        window.discovered = (device,)
        window.merge_devices()
        window.merge_devices()
        self.assertEqual(window.devices, (device,))


class LampTest(unittest.TestCase):
    """A power unit in fault lights its lamp red, not green."""

    def block_colour(self, fault):
        from unittest import mock
        class Recorder:
            def __getattr__(self, name):
                return lambda *args, **kwargs: None

        view = observer_ui.DiagramView.__new__(observer_ui.DiagramView)
        view.value = lambda *args, **kwargs: (fault, "", {"address": 0x1818})
        calls = {}

        def lamp(_self, context, cx, cy, on, radius=5, color=None):
            calls.update(on=on, color=color)

        with mock.patch.object(observer_ui.DiagramView, "lamp_dot", lamp), \
                mock.patch.object(observer_ui.DiagramView, "round_rect"), \
                mock.patch.object(observer_ui.DiagramView, "igbt"), \
                mock.patch.object(observer_ui.DiagramView, "text",
                                  return_value=(40, 12)), \
                mock.patch.object(observer_ui.DiagramView, "text_width",
                                  return_value=40), \
                mock.patch.object(observer_ui.DiagramView, "fit_size",
                                  return_value=9):
            view.block(Recorder(), 0, 0, 96, 96, "网侧功率单元 AFE", "afe",
                       ["NPR_Fault_Word"], ("网侧", "故障"))
        return calls

    def test_fault_lamp_is_red(self):
        calls = self.block_colour(0x00A9)
        self.assertTrue(calls["on"])
        self.assertEqual(calls["color"], observer_ui.DiagramView.RED)

    def test_healthy_lamp_stays_green(self):
        calls = self.block_colour(0)
        self.assertFalse(calls["on"])
        self.assertIsNone(calls["color"])


if __name__ == "__main__":
    unittest.main()
