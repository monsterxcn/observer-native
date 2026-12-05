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
import observer_scope  # noqa: E402
import observer_ui  # noqa: E402
from observer_wave import WaveChannel, WaveData  # noqa: E402
from profiles import PROFILES, profile_dir  # noqa: E402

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

        # -- the scope block decoder ------------------------------------
        import struct
        floats = [0.0, 1.5, -2.25]
        words = [struct.unpack("<I", struct.pack("<f", value))[0] for value in floats]
        check("32-bit block decodes to floats",
              observer_scope.decode_samples(words, 32) == floats,
              repr(observer_scope.decode_samples(words, 32)))
        # A 16-bit card keeps the raw count in the low half of the word and
        # zero in the high half; the count is signed and scaled by its qbit.
        counts = [5260, 5237, 0xFFFF & -41, 8]
        check("16-bit block decodes signed counts",
              observer_scope.decode_samples(counts, 16) == [5260.0, 5237.0, -41.0, 8.0],
              repr(observer_scope.decode_samples(counts, 16)))
        check("16-bit counts are scaled by the qbit",
              observer_scope.decode_samples([5260, -41], 16, 3) == [657.5, -5.125],
              repr(observer_scope.decode_samples([5260, -41], 16, 3)))
        check("one address per sample on every card",
              observer_scope.words_per_sample(16) == 1
              and observer_scope.words_per_sample(32) == 1)
        config = observer_scope.load_config(
            profile_dir(ROOT / "software",
                        next(item for item in PROFILES if item.key == "phase3-15mw")),
            next(item for item in PROFILES if item.key == "phase3-15mw"), "afe")
        check("the 1.5 MW card has six analog channels and a data block",
              config.analog_count == 6 and config.analog_data == 0x2000,
              "{} {}".format(config.analog_count, hex(config.analog_data)))

        # The 1.5 MW and Sishui SD cards fill trigidxaddr with the first channel
        # register. Writing a trigger channel there erased channel 1 and the
        # drive never reported 就绪.
        fifteen = next(item for item in PROFILES if item.key == "phase3-15mw")
        sishui = next(item for item in PROFILES if item.key == "sishui-2mw")
        afe = observer_scope.load_config(profile_dir(ROOT / "software", fifteen), fifteen, "afe")
        inu = observer_scope.load_config(profile_dir(ROOT / "software", fifteen), fifteen, "inu")
        check("the 1.5 MW afe keeps its own trigger channel register",
              afe.trigger_channel_reg == 0x10A0, repr(afe.trigger_channel_reg))
        check("the 1.5 MW inu has no trigger channel register",
              inu.trigger_channel_reg is None, repr(inu.trigger_channel_reg))
        sishui_inu = observer_scope.load_config(profile_dir(ROOT / "software", sishui),
                                                sishui, "inu")
        check("the Sishui inu has no trigger channel register",
              sishui_inu.trigger_channel_reg is None, repr(sishui_inu.trigger_channel_reg))

        # A block that never moved is not a capture, a moving one is.
        check("a block of zeros is not a capture",
              not observer_scope._has_signal({0x2000: 0, 0x2001: 0}, [0x2000, 0x2001], 2))
        check("a moving block is a capture",
              observer_scope._has_signal({0x2000: 7, 0x2001: 0}, [0x2000, 0x2001], 2))

        # -- the start register -----------------------------------------
        # The start register is real on every card: 0x9007 on the 2.0 cards
        # and 0xB807 on the 3.15 / 3.20 cards (the original's 详细信息 page
        # names it 启动地址). The 3.x gateway acts on it but does not echo the
        # frame, so it must be sent without waiting; waiting produced
        # "网关未确认这条写命令" and skipping it produced "6 秒内设备没有就绪".
        import collections as _collections
        Fake = _collections.namedtuple("Fake", "description family")
        fields = dict(max_length=1024, analog_count=2, digital_count=0,
                      analog_regs=0x1000, digital_regs=0x1010, bit_regs=0x1020,
                      analog_data=0x2000, digital_data=0x3000,
                      length_reg=0x10A1, divider_reg=0x10A3,
                      trigger_channel_reg=None, trigger_position_reg=None,
                      trigger_value_reg=None, run_mode_reg=0x10A5,
                      start_reg=0xB807, ready_reg=0x1801, source="test")
        saved = (observer_scope._write_registers, observer_scope._write,
                 observer_scope._read_many)
        calls = {"registers": [], "writes": []}
        try:
            observer_scope._write_registers = (
                lambda gateway, device, items: calls["registers"].append(list(items)))
            observer_scope._write = (
                lambda gateway, device, items, expect_reply=True:
                calls["writes"].append((list(items), expect_reply)))
            observer_scope._read_many = (
                lambda gateway, device, addresses: {address: index % 7
                                                    for index, address in enumerate(addresses)})
            config = observer_scope.ScopeConfig(**fields)
            block = observer_scope.capture_block(None, Fake("inu_v3.15", 32), config,
                                                 [0x1800, 0x1801], 4, 1, timeout=0.0)
            check("a 3.x capture writes the 0xB807 start",
                  any(item == (0xB807, 1) for call, _reply in calls["writes"]
                      for item in call),
                  repr(calls["writes"]))
            check("the 3.x start is sent without waiting for an echo",
                  all(reply is False for call, reply in calls["writes"]
                      if (0xB807, 1) in call),
                  repr(calls["writes"]))
            written = [address for item in calls["registers"] for address, _value in item]
            check("0xB807 is not among the setup writes",
                  0xB807 not in written, repr([hex(item) for item in written]))
            check("the moving block is accepted", len(block) == 2 and len(block[0]) == 4,
                  repr(block))
            calls["writes"][:] = []
            config16 = observer_scope.ScopeConfig(**dict(fields, start_reg=0x9007))
            observer_scope.capture_block(None, Fake("afe_v2.0", 16), config16,
                                         [0x1800, 0x1801], 4, 1, timeout=0.0)
            check("a 2.0 capture still writes 0x9007 = 1",
                  any(item == (0x9007, 1)
                      for call, _reply in calls["writes"] for item in call),
                  repr(calls["writes"]))
        finally:
            (observer_scope._write_registers, observer_scope._write,
             observer_scope._read_many) = saved

        # -- stopping writes a named file -------------------------------
        window = bare_scope(folder)
        window.wave.channels[0].samples[:] = [1.0, 2.0, 3.0, 4.0]
        window.wave.channels[1].samples[:] = [False, True, False, True]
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
