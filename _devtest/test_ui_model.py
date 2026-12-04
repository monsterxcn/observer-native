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


if __name__ == "__main__":
    unittest.main()
