#!/usr/bin/env python3
"""Recorder: fixed-grid sampling and the SCP file it writes when stopped.

Runs headless:  python3 _devtest/test_recorder.py
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import observer_data  # noqa: E402
import observer_ui  # noqa: E402
from observer_wave import WaveChannel, WaveData  # noqa: E402

failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not condition:
        failures.append(name)


class Stub(object):
    def __init__(self):
        self.messages = []

    def queue_draw(self):
        pass

    def set_text(self, text):
        pass

    def show_message(self, text):
        self.messages.append(text)


def bare_scope(directory):
    window = observer_ui.ScopeWindow.__new__(observer_ui.ScopeWindow)
    window.description = "afe_v3.15"
    window.interval = 500
    window.duration = 0
    window.length = 4
    window.recording = True
    window.started = 0.0
    window.latest = {}
    window.show_values = True
    window.value_labels = {}
    window.channels = []
    window.plot = Stub()
    window.footer = Stub()
    window.update_ruler = lambda: None
    window.app = Stub()
    window.wave = WaveData("t", [WaveChannel("T_given", [], (0, 0, 0), "N.m"),
                                 WaveChannel("ready", [], (0, 0, 0), digital=True)])
    window.wave.channels[0].address = 0x1010
    window.wave.channels[1].address = 0x1800
    observer_ui.recording_dir = lambda: directory
    return window


def main():
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)

        # -- file format round trip -------------------------------------
        path = folder / "round.scp"
        observer_data.write_scope(path, "afe_v3.15",
                                  [("T_given", [1.5, 2.5, 3.5])],
                                  [("ready", [0, 1, 0]), ("fault", [0, 0, 1])])
        scope = observer_data.load_scope(path)
        check("device survives", scope.device == "afe_v3.15", scope.device)
        check("channel names survive", scope.channels == ["T_given", "ready", "fault"],
              repr(scope.channels))
        check("analog samples survive", list(scope.samples[0]) == [1.5, 2.5, 3.5],
              repr(scope.samples[0]))
        check("digital bit 0 survives", list(scope.samples[1]) == [0, 1, 0],
              repr(scope.samples[1]))
        check("digital bit 1 survives", list(scope.samples[2]) == [0, 0, 1],
              repr(scope.samples[2]))

        # -- short channels are padded, not rejected ---------------------
        path = folder / "padded.scp"
        observer_data.write_scope(path, "inu_v3.15",
                                  [("a", [1.0, 2.0]), ("b", [9.0])], [])
        scope = observer_data.load_scope(path)
        check("short channel is padded to the record length",
              list(scope.samples[0]) == [1.0, 2.0] and list(scope.samples[1]) == [9.0, 9.0],
              repr(scope.samples))

        # -- rejected input ---------------------------------------------
        for name, analog, digital in (("empty", [], []),
                                      ("too long", [("x", [0.0] * 4097)], [])):
            try:
                observer_data.write_scope(folder / (name + ".scp"), "d", analog, digital)
                check("{} is rejected".format(name), False)
            except ValueError:
                check("{} is rejected".format(name), True)

        # -- fixed grid keeps every channel aligned ---------------------
        window = bare_scope(folder)
        window.latest = {0x1010: 5.0, 0x1800: True}
        for _ in range(3):
            observer_ui.ScopeWindow.append_sample(window)
        check("one sample per tick per channel",
              [len(ch.samples) for ch in window.wave.channels] == [3, 3],
              repr([len(ch.samples) for ch in window.wave.channels]))
        # A missing reply holds the last value instead of shortening the array.
        window.latest = {}
        observer_ui.ScopeWindow.append_sample(window)
        check("a missed reply holds the last value",
              window.wave.channels[0].samples[-1] == 5.0
              and window.wave.channels[1].samples[-1] is True,
              repr(window.wave.channels[0].samples))
        # The ring buffer keeps only the newest `length` points.
        for _ in range(3):
            observer_ui.ScopeWindow.append_sample(window)
        check("the ring buffer trims to length",
              all(len(ch.samples) == window.length for ch in window.wave.channels),
              repr([len(ch.samples) for ch in window.wave.channels]))

        # -- stopping writes a named file -------------------------------
        saved = observer_ui.ScopeWindow.save_recording(window, "时长到 · ")
        check("a recording is written", saved is not None and Path(saved).is_file(), repr(saved))
        check("the file is named after the device",
              saved is not None and Path(saved).name.startswith("afe_v3.15 "),
              Path(saved).name if saved else "")
        if saved is not None:
            scope = observer_data.load_scope(saved)
            check("the saved record reloads", len(scope.channels) == 2, repr(scope.channels))
            check("the saved record keeps every point",
                  all(len(row) == window.length for row in scope.samples),
                  repr([len(row) for row in scope.samples]))
            check("a status message is shown", bool(window.app.messages),
                  repr(window.app.messages))

    print("failures:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
