#!/usr/bin/env python3
"""Add the command bar and command dialogs to observer_ui.py (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

IMPORT_OLD = """from observer_link import (diagnose_network, discover_devices, list_discovery_interfaces,  # noqa: E402
                           read_variables)"""
IMPORT_NEW = """from observer_link import (CommandTemplate, diagnose_network, discover_devices,  # noqa: E402
                           list_discovery_interfaces, parse_hex_text, read_variables,
                           send_command)"""

HELPERS = '''def hex_bytes(data):
    return " ".join("{:02X}".format(byte) for byte in data)


def load_command_frames():
    """Command frame layouts learned from captured original command frames."""
    frames = load_settings().get("command_frames", {})
    result = {}
    if not isinstance(frames, dict):
        return result
    for key, value in frames.items():
        try:
            result[str(key)] = CommandTemplate.from_setting(value)
        except ValueError:
            continue
    return result


def save_command_frame(device, template):
    data = load_settings()
    frames = data.get("command_frames")
    if not isinstance(frames, dict):
        frames = {}
    frames[str(device)] = template.as_setting()
    data["command_frames"] = frames
    save_settings(data)


class CommandFrameDialog(Gtk.Dialog):
    """Learn the command frame layout from one captured original frame."""

    def __init__(self, parent, device, address):
        Gtk.Dialog.__init__(self, title="命令帧校准 : {}".format(device),
                            parent=parent, modal=True)
        self.device = device
        self.template = None
        self.set_default_size(760, 560)
        self.add_button("关闭(&Close)", Gtk.ResponseType.CLOSE)
        box = self.get_content_area()
        box.set_border_width(10)
        box.set_spacing(8)

        intro = Gtk.Label(xalign=0)
        intro.set_line_wrap(True)
        intro.set_text(
            "读数据用的协议已经按现场抓包逐字节核对过；原版程序按下操作按钮时发出的写命令帧，"
            "目前还没有抓包依据。猜测的格式可能被设备当成别的命令执行，所以这里不猜。\\n\\n"
            "做法：在运行原版程序的电脑上执行 capture\\\\Capture-Observer.cmd 抓包，"
            "在机组允许调试的状态下点一次与下面地址对应的按钮，然后在 Wireshark 里选中那一帧，"
            "右键 Copy → as Hex Dump，粘贴到下面。程序只学习帧的结构，之后每个按钮只替换"
            "序号、命令地址和数值。每个机型（网侧、机侧）各校准一次即可。")
        box.pack_start(intro, False, False, 0)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(Gtk.Label(label="命令地址", xalign=0), False, False, 0)
        self.address_entry = Gtk.Entry()
        self.address_entry.set_width_chars(10)
        self.address_entry.set_text("0x{:04X}".format(address))
        top.pack_start(self.address_entry, False, False, 0)
        top.pack_start(Gtk.Label(label="数值宽度", xalign=0), False, False, 0)
        self.size_combo = Gtk.ComboBoxText()
        self.size_combo.append("2", "2 字节")
        self.size_combo.append("4", "4 字节")
        self.size_combo.set_active_id("2")
        top.pack_start(self.size_combo, False, False, 0)
        learn = Gtk.Button(label="学习并保存")
        learn.connect("clicked", lambda _b: self.learn())
        top.pack_start(learn, False, False, 0)
        box.pack_start(top, False, False, 0)

        caption = Gtk.Label(label="命令报文（十六进制，可直接粘贴 Wireshark 的 Hex Dump）", xalign=0)
        caption.get_style_context().add_class("hint")
        box.pack_start(caption, False, False, 0)
        self.view = Gtk.TextView()
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.view)
        box.pack_start(scroller, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("hint")
        box.pack_start(self.status, False, False, 0)

        self.saved = load_command_frames().get(device)
        if self.saved is not None:
            self.status.set_text("已保存的布局：帧长 {} 字节，命令地址在第 {} 字节，数值 {} 字节。"
                                 .format(self.saved.length, self.saved.address_offset + 1,
                                         self.saved.value_size))
        self.show_all()

    def text(self):
        buffer = self.view.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def learn(self):
        try:
            data = parse_hex_text(self.text())
            address = int(self.address_entry.get_text().strip(), 16)
            size = int(self.size_combo.get_active_id() or 2)
            template = CommandTemplate.learn(data, address, size)
        except (TypeError, ValueError) as error:
            self.status.set_text("无法学习：{}".format(error))
            return
        try:
            save_command_frame(self.device, template)
        except OSError as error:
            self.status.set_text("无法保存设置：{}".format(error))
            return
        self.template = template
        self.status.set_text(
            "已保存：帧长 {} 字节，命令地址在第 {} 字节，数值 {} 字节。\\n"
            "现在可以回到调试界面按下命令按钮，程序只替换序号、地址和数值。"
            .format(template.length, template.address_offset + 1, template.value_size))


class CommandConfirmDialog(Gtk.Dialog):
    """Show the exact frame that will be sent to a running converter."""

    def __init__(self, parent, label, device, address, value, template):
        Gtk.Dialog.__init__(self, title="下发命令 : {}".format(label), parent=parent, modal=True)
        self.set_default_size(620, 300)
        self.add_button("取消(&Cancel)", Gtk.ResponseType.CANCEL)
        self.add_button("发送(&Send)", Gtk.ResponseType.OK)
        self.packet = template.build(0, address, value)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        rows = (("命令", label), ("目标设备", device), ("命令地址", "0x{:04X}".format(address)),
                ("下发数值", str(value)), ("帧长度", "{} 字节".format(template.length)))
        for row, (name, text) in enumerate(rows):
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            value_label = Gtk.Label(label=text, xalign=0)
            value_label.get_style_context().add_class("value")
            grid.attach(value_label, 1, row, 1, 1)
        box.pack_start(grid, False, False, 0)

        frame = Gtk.Label(label=hex_bytes(self.packet), xalign=0)
        frame.set_line_wrap(True)
        frame.set_selectable(True)
        frame.get_style_context().add_class("value")
        box.pack_start(frame, False, False, 0)

        warning = Gtk.Label(xalign=0)
        warning.set_line_wrap(True)
        warning.set_text("这是对变频器实际下发的命令帧，请确认机组处于允许调试的状态。"
                         "序号在发送时随机生成，其余字节与校准学到的布局一致。")
        warning.get_style_context().add_class("hint")
        box.pack_start(warning, False, False, 0)
        self.show_all()


'''

# --- DebugWindow integration -------------------------------------------
INIT_OLD = """        self.diagram = DiagramView(self)
        self.schematic = SchematicView(self)
        self.panel = self.build_panel()
        stack = Gtk.Stack()
        stack.add_named(self.diagram, "diagram")"""
INIT_NEW = """        self.diagram = DiagramView(self)
        self.schematic = SchematicView(self)
        self.panel = self.build_panel()
        self.diagram_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.diagram_page.pack_start(self.diagram, True, True, 0)
        self.diagram_page.pack_start(self.build_actions(), False, False, 0)
        stack = Gtk.Stack()
        stack.add_named(self.diagram_page, "diagram")"""

PANEL_OLD = """            if actions:
                buttons = card("手动操作", "只读版本不执行")"""
PANEL_NEW = """            if actions:
                buttons = card("手动操作", "首次使用先校准命令帧")"""

PANEL_LOOP_OLD = """                for item in actions:
                    text = item.get("text") or item.get("name", "")
                    button = Gtk.Button(label=text)
                    button.set_sensitive(False)
                    button.set_tooltip_text("只读版本：不下发操作指令")
                    flow.add(button)"""
PANEL_LOOP_NEW = """                for item in actions:
                    text = item.get("text") or item.get("name", "")
                    button = Gtk.Button(label=text)
                    button.set_tooltip_text("下发“{}”；首次使用需要先校准命令帧".format(text))
                    button.connect("clicked", lambda _b, it=item: self.run_command(it))
                    flow.add(button)"""

# Methods inserted before "def description_for(self, device):"
METHODS = '''    # -- commands ---------------------------------------------------------
    def build_actions(self):
        """The original 调试界面 buttons, grouped by the device they command."""
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        bar.set_border_width(6)
        bar.get_style_context().add_class("toolbar")
        groups, order = {}, []
        for item in self.layout.items:
            if item["class"] not in ("button", "inputbutton"):
                continue
            device = item["device"].lower()
            if device not in groups:
                groups[device] = []
                order.append(device)
            groups[device].append(item)
        for device in order:
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            tag = Gtk.Label(label=self.description_for(device), xalign=0)
            tag.get_style_context().add_class("hint")
            tag.set_size_request(60, -1)
            line.pack_start(tag, False, False, 2)
            for item in groups[device]:
                text = item.get("text") or item.get("name", "")
                button = Gtk.Button(label=text)
                button.set_relief(Gtk.ReliefStyle.NONE)
                button.set_tooltip_text("下发“{}”；首次使用需要先校准命令帧".format(text))
                button.connect("clicked", lambda _b, it=item: self.run_command(it))
                line.pack_start(button, False, False, 0)
            calibrate = Gtk.Button(label="命令帧…")
            calibrate.set_relief(Gtk.ReliefStyle.NONE)
            calibrate.set_tooltip_text("用一帧原版程序的命令报文校准 {} 的命令帧格式".format(device))
            calibrate.connect("clicked", lambda _b, d=device: self.open_frame_dialog(d))
            line.pack_end(calibrate, False, False, 2)
            bar.pack_start(line, False, False, 0)
        return bar

    def open_frame_dialog(self, device):
        address = 0
        for item in self.layout.items:
            if item["device"].lower() == device and item["class"] in ("button", "inputbutton"):
                try:
                    address = int(str(item.get("name", "0")), 16)
                except ValueError:
                    address = 0
                break
        dialog = CommandFrameDialog(self.app, device, address)
        dialog.run()
        dialog.destroy()

    def run_command(self, item):
        device = item.get("device", "").lower()
        try:
            address = int(str(item.get("name", "")), 16)
        except ValueError:
            self.app.show_message("“{}”没有可用的命令地址。".format(item.get("text", "")))
            return
        label = item.get("text") or item.get("name")
        if item.get("class") == "inputbutton":
            value = self.ask_value(device, address, label)
            if value is None:
                return
        else:
            try:
                value = int(str(item.get("value", "1")))
            except ValueError:
                value = 1
        template = load_command_frames().get(device)
        if template is None:
            self.app.show_message("“{}”还不能下发：请先点“命令帧…”校准 {} 的写命令帧。"
                                  .format(label, device))
            self.open_frame_dialog(device)
            template = load_command_frames().get(device)
            if template is None:
                return
        dialog = CommandConfirmDialog(self.app, label, device, address, value, template)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self.send_and_report(label, address, value, template)

    def ask_value(self, device, address, label):
        """The original inputbutton writes the number typed next to it."""
        dialog = Gtk.Dialog(title="{} : {}".format(label, device), parent=self.app, modal=True)
        dialog.add_button("取消(&Cancel)", Gtk.ResponseType.CANCEL)
        dialog.add_button("确定(&OK)", Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        line.pack_start(Gtk.Label(label="下发数值", xalign=0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_width_chars(12)
        session = self.session_for(device)
        found = self._find_item(session, "0x{:04X}".format(address))
        current = "0"
        if session is not None and found is not None:
            raw = session.values.get(found["address"])
            if raw is not None:
                decoded = decode_value(raw, found, session.family)
                if decoded is not None:
                    current = DiagramView.brief(decoded * float(found.get("scale", 1) or 1))
        entry.set_text(current)
        line.pack_start(entry, False, False, 0)
        box.pack_start(line, False, False, 0)
        hint = Gtk.Label(label="按原版程序写入同一个命令地址，数值为整数（-32768…65535）。", xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        box.pack_start(hint, False, False, 0)
        entry.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        dialog.show_all()
        result = None
        if dialog.run() == Gtk.ResponseType.OK:
            try:
                result = int(float(entry.get_text().strip().replace("，", "")))
            except ValueError:
                result = None
        dialog.destroy()
        if result is None:
            return None
        if not -32768 <= result <= 65535:
            self.app.show_message("下发数值超出 16 位范围。")
            return None
        return result & 0xFFFF

    def send_and_report(self, label, address, value, template):
        packet = template.build(random.randrange(65536), address, value)
        self.app.show_message("正在下发“{}”…".format(label))

        def work():
            try:
                with NET:
                    reply = send_command(self.gateway, packet, timeout=1.5)
            except Exception as error:  # never take the window down on a send error
                reply, error_text = None, str(error)
            else:
                error_text = None
            GLib.idle_add(self.report, label, address, packet, reply, error_text)

        threading.Thread(target=work, daemon=True).start()

    def report(self, label, address, packet, reply, error):
        if error:
            text = ("“{}”（0x{:04X}）下发失败：{}\\n\\n发送帧：{}"
                    .format(label, address, error, hex_bytes(packet)))
        elif reply is None:
            text = ("“{}”（0x{:04X}）已发送，但 1.5 秒内没有收到设备回应。\\n\\n发送帧：{}\\n"
                    "请核对命令帧是否与原版抓包一致，或网关地址是否正确。"
                    .format(label, address, hex_bytes(packet)))
        else:
            text = ("“{}”（0x{:04X}）已发送。\\n\\n发送帧：{}\\n\\n设备回应（{} 字节）：\\n{}"
                    .format(label, address, hex_bytes(packet), len(reply), hex_bytes(reply)))
        self.app.show_message(text.splitlines()[0])
        dialog = Gtk.MessageDialog(parent=self.app, modal=True,
                                   message_type=Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.CLOSE, text="命令下发")
        dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()
        return False

'''


def main():
    source = PATH.read_text(encoding="utf-8")

    assert IMPORT_OLD in source
    source = source.replace(IMPORT_OLD, IMPORT_NEW)

    assert "class DebugWindow(MdiChild):" in source
    source = source.replace("class DebugWindow(MdiChild):", HELPERS + "class DebugWindow(MdiChild):", 1)

    assert INIT_OLD in source
    source = source.replace(INIT_OLD, INIT_NEW)

    assert PANEL_OLD in source
    source = source.replace(PANEL_OLD, PANEL_NEW)

    assert PANEL_LOOP_OLD in source
    source = source.replace(PANEL_LOOP_OLD, PANEL_LOOP_NEW)

    anchor = "    def description_for(self, device):"
    assert anchor in source
    source = source.replace(anchor, METHODS + anchor, 1)

    # random sequence numbers for command frames
    assert "import threading\nimport time" in source
    source = source.replace("import threading\nimport time", "import random\nimport threading\nimport time", 1)

    PATH.write_text(source, encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
