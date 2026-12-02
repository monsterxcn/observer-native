#!/usr/bin/env python3
"""Replace ScopeWindow with the recording-aware version (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

NEW = r'''class ChannelPickerDialog(Gtk.Dialog):
    """Pick the live points the scope should record."""

    def __init__(self, parent, sessions, existing):
        Gtk.Dialog.__init__(self, title="选择录波点", parent=parent, modal=True)
        self.set_default_size(780, 560)
        self.add_button("取消（Cancel）", Gtk.ResponseType.CANCEL)
        self.add_button("添加（Add）", Gtk.ResponseType.OK)
        self.sessions = sessions
        self.existing = set(existing)
        self.entries = []

        box = self.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)

        hint = Gtk.Label(label="勾选要录波的变量；网侧和机侧的变量都可以选。", xalign=0)
        hint.get_style_context().add_class("hint")
        box.pack_start(hint, False, False, 0)

        self.search = Gtk.Entry()
        self.search.set_placeholder_text("按名称、说明或地址筛选…")
        self.search.connect("changed", lambda _e: self.fill())
        box.pack_start(self.search, False, False, 0)

        self.store = Gtk.TreeStore(bool, str, str, str, str, str)
        view = Gtk.TreeView(model=self.store)
        view.set_headers_visible(True)
        toggle = Gtk.CellRendererToggle()
        toggle.set_property("xpad", 6)
        toggle.connect("toggled", self._toggled)
        column = Gtk.TreeViewColumn("", toggle, active=0)
        column.set_fixed_width(36)
        view.append_column(column)
        for index, (title, width) in enumerate((("设备", 90), ("名称", 220), ("地址", 80),
                                                ("单位", 60), ("说明", 240)), start=1):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell = Gtk.TreeViewColumn(title, renderer, text=index)
            cell.set_resizable(True)
            cell.set_fixed_width(width)
            view.append_column(cell)
        view.connect("row-activated", self._activated)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(view)
        box.pack_start(scroller, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        for session in sessions:
            label = {"afe": "网侧", "inu": "机侧"}.get(session.side, session.side)
            for item in session.definition.variables:
                self.entries.append((session, item, label))
        self.fill()
        self.show_all()

    def fill(self):
        needle = self.search.get_text().strip().lower()
        self.store.clear()
        shown = 0
        for session, item, label in self.entries:
            name = item.get("name", "")
            hint = item.get("hint", "") or ""
            address = "0x{:04X}".format(item.get("address", 0))
            haystack = "{} {} {} {}".format(name, hint, address, label).lower()
            if needle and needle not in haystack:
                continue
            key = (session.description, item.get("address"))
            self.store.append(None, [key in self.existing, label, hint or name, address,
                                     item.get("unit", ""), name])
            shown += 1
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), shown, len(self.existing)))

    def _key_at(self, path):
        row = self.store[path]
        for session, item, _label in self.entries:
            if session.description != row[1]:
                continue
            if "0x{:04X}".format(item.get("address", 0)) != row[3]:
                continue
            if (item.get("hint") or item.get("name")) != row[2]:
                continue
            return session, item
        return None, None

    def _toggled(self, _renderer, path):
        row = self.store[path]
        row[0] = not row[0]
        count = sum(1 for item in self.store if item[0]) + len(self.existing)
        self.status.set_text("共 {} 个变量，显示 {} 个；已选 {} 个。".format(
            len(self.entries), len(self.store), count))

    def _activated(self, _view, path, _column):
        self.store[path][0] = not self.store[path][0]

    def selected(self):
        result = []
        for row in self.store:
            if not row[0]:
                continue
            session, item = self._key_at(row.path)
            if session is not None:
                result.append((session, item))
        return result


class ScopeWindow(WaveViewer):
    """Live capture: pick points, record, and scale the vertical axis freely."""

    def __init__(self, app, gateway, description):
        self.app = app
        self.gateway = gateway
        self.description = description
        self.length = 1200
        self.channels = []
        self.recording = True
        self.registrations = {}
        self.show_values = True
        wave = WaveData("示波器 : {}/{}".format(gateway, description), [])
        WaveViewer.__init__(self, app, "示波器 : {}/{}".format(gateway, description), wave,
                            width=1060, height=620,
                            footer="点“添加通道…”选择要录波的变量。")

    # -- toolbar ---------------------------------------------------------
    def build_view_toolbar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("toolbar")
        self.state_pill = Gtk.Label(label="")
        self.state_pill.get_style_context().add_class("pill")
        bar.pack_start(self.state_pill, False, False, 2)
        self.record_button = Gtk.Button()
        self.record_button.connect("clicked", self.toggle_recording)
        bar.pack_start(self.record_button, False, False, 0)
        add = Gtk.Button(label="添加通道…")
        add.connect("clicked", lambda _b: self.pick_channels())
        bar.pack_start(add, False, False, 0)
        clear = Gtk.Button(label="清空")
        clear.connect("clicked", lambda _b: self.clear_wave())
        bar.pack_start(clear, False, False, 0)
        self.mode_label = Gtk.Label(label="", xalign=1)
        self.mode_label.get_style_context().add_class("hint")
        bar.pack_end(self.mode_label, False, False, 4)
        self.refresh_recording_ui()
        return bar

    def refresh_recording_ui(self):
        if not hasattr(self, "record_button"):
            return
        if self.recording:
            self.record_button.set_label("暂停录波")
            self.state_pill.set_text("● 录波中")
            self.state_pill.get_style_context().add_class("recording")
        else:
            self.record_button.set_label("继续录波")
            self.state_pill.set_text("已暂停")
            self.state_pill.get_style_context().remove_class("recording")
        if hasattr(self, "mode_label"):
            self.mode_label.set_text("{} 个通道 · 采样 {} ms · 保留 {} 点".format(
                len(self.wave.channels), self.cycle_ms(), self.length))

    def cycle_ms(self):
        sessions = self.picker_sessions()
        return max([session.cycle for session in sessions] or [500])

    def toggle_recording(self, *_args):
        self.recording = not self.recording
        self.refresh_recording_ui()

    def clear_wave(self, *_args):
        for channel in self.wave.channels:
            del channel.samples[:]
        self.plot.reset_view()
        self.plot.queue_draw()
        self.update_ruler()

    # -- channels --------------------------------------------------------
    def picker_sessions(self):
        result, seen = [], set()
        for device in self.app.devices:
            if device.gateway != self.gateway or device.description in seen:
                continue
            session = self.app.session_for(device)
            if session is None:
                continue
            seen.add(device.description)
            result.append(session)
        return result

    def pick_channels(self):
        sessions = self.picker_sessions()
        if not sessions:
            self.app.show_message("这个网关还没有可用的设备定义。")
            return
        existing = {(owner.description, item.get("address")) for owner, item in self.channels}
        dialog = ChannelPickerDialog(self.app, sessions, existing)
        response = dialog.run()
        picked = dialog.selected() if response == Gtk.ResponseType.OK else []
        dialog.destroy()
        for session, item in picked:
            self.add_channel(session, item)

    def add_channel(self, session, item):
        if any(existing is item for _session, existing in self.channels):
            return
        if len(self.channels) >= 8:
            self.app.show_message("示波器最多显示 8 个通道。")
            return
        self.channels.append((session, item))
        label = item.get("hint") or item["name"]
        channel = WaveChannel(label, [],
                              CHANNEL_COLORS[len(self.wave.channels) % len(CHANNEL_COLORS)],
                              item.get("unit", ""))
        channel.address = item["address"]
        self.wave.channels.append(channel)
        self.plot.set_data(self.wave)
        self.rebuild_panel()
        self.footer_text = "{} 个通道　滚轮缩放时间轴 · Ctrl+滚轮缩放纵轴 · 拖动平移 · 双击复位".format(
            len(self.wave.channels))
        self.footer.set_text(self.footer_text)
        self.ensure(session)
        self.refresh_recording_ui()

    def rebuild_panel(self):
        # the viewer built its panel before any channel existed; rebuild it
        body = self.body.get_children()
        if not body:
            return
        old = self.body.get_children()[0]
        self.body.remove(old)
        parent = self.plot.get_parent()
        if parent is not None:
            parent.remove(self.plot)
        self.channel_lists = []
        self.ruler = {}
        self.value_labels = {}
        self.body.pack_start(self.build_body(), True, True, 0)
        self.body.show_all()

    def ensure(self, session):
        if id(session) in self.registrations:
            return
        key = "scope-{}".format(id(self))
        session.listen(key, lambda s=session: self.addresses_for(s),
                       lambda payload, error, s=session: self._values_for(s, payload, error))
        self.registrations[id(session)] = (session, key)

    def rebind(self):
        """Move existing channels onto the new Sessions after a model switch."""
        for session, key in self.registrations.values():
            try:
                session.unlisten(key)
            except Exception:
                pass
        self.registrations = {}
        moved = []
        for session, item in self.channels:
            replacement = None
            for candidate in list(self.app.sessions.values()):
                if candidate.description == session.description:
                    replacement = candidate
                    break
            if replacement is None:
                for device in self.app.devices:
                    if device.description == session.description:
                        replacement = self.app.session_for(device)
                        break
            moved.append((replacement or session, item))
        self.channels = moved
        for session, _item in moved:
            self.ensure(session)
        return False

    def addresses_for(self, session):
        return [item["address"] for owner, item in self.channels if owner is session]

    def _values_for(self, session, payload, _error):
        if not payload or self.removed or not self.recording:
            return
        for owner, item in self.channels:
            if owner is not session:
                continue
            raw = payload.get(item["address"])
            if raw is None:
                continue
            value = decode_value(raw, item, session.family)
            if value is None:
                continue
            channel = None
            for candidate in self.wave.channels:
                if getattr(candidate, "address", None) == item["address"]:
                    channel = candidate
                    break
            if channel is None:
                continue
            channel.samples.append(value)
            if len(channel.samples) > self.length:
                del channel.samples[:len(channel.samples) - self.length]
            label = self.value_labels.get(item["address"])
            if label is not None:
                label.set_text(fmt_value(value))
        self.plot.queue_draw()
        self.update_ruler()

    def close(self):
        for session, key in getattr(self, "registrations", {}).values():
            session.unlisten(key)
        self.registrations.clear()
        WaveViewer.close(self)


'''


def main():
    source = PATH.read_text(encoding="utf-8")
    start = source.index("class ScopeWindow(WaveViewer):")
    end = source.index("class FaultWindow(WaveViewer):")
    PATH.write_text(source[:start] + NEW + source[end:], encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
