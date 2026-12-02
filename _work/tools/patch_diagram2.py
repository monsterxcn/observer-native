#!/usr/bin/env python3
"""Redraw the single-line diagram and move the side panels to GTK (one-off)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

HELPERS = r'''    # -- circuit drawing --------------------------------------------------
    PHASE = ((0.86, 0.62, 0.04), (0.10, 0.60, 0.30), (0.80, 0.20, 0.20))  # 黄 / 绿 / 红

    def phase_line(self, context, points, color, width=1.8):
        context.set_source_rgb(*color)
        context.set_line_width(width)
        moved = False
        for x, y in points:
            if not moved:
                context.move_to(x, y)
                moved = True
            else:
                context.line_to(x, y)
        context.stroke()

    def phase_bus(self, context, x1, x2, ys, width=1.8):
        for color, y in zip(self.PHASE, ys):
            self.phase_line(context, ((x1, y), (x2, y)), color, width)

    def pole_switch(self, context, x, ys, closed, breaker=False):
        """Three-pole breaker/contactor: one blade per phase plus a mechanical link."""
        for color, y in zip(self.PHASE, ys):
            context.set_source_rgb(*color)
            context.set_line_width(2)
            context.move_to(x, y)
            context.line_to(x + 26, y if closed else y - 9)
            context.stroke()
            context.set_source_rgb(*color)
            for dx in (x, x + 26):
                context.arc(dx, y, 2.4, 0, 2 * math.pi)
                context.fill()
        top, bottom = min(ys) - 10, max(ys) + 10
        context.set_line_width(1)
        context.set_source_rgb(*(self.LINE if not breaker else (0.45, 0.51, 0.58)))
        context.set_dash([3, 3] if not breaker else [])
        context.move_to(x - 7, top)
        context.line_to(x - 7, bottom)
        context.stroke()
        context.set_dash([])
        if breaker:
            context.rectangle(x - 13, top - 3, 52, bottom - top + 6)
            context.stroke()

    def capacitor(self, context, x1, x2, cy):
        context.set_line_width(2)
        context.set_source_rgb(0.30, 0.36, 0.44)
        context.move_to(x1 + 4, cy - 3)
        context.line_to(x2 - 4, cy - 3)
        context.move_to(x1 + 4, cy + 3)
        context.line_to(x2 - 4, cy + 3)
        context.stroke()

    def dc_bus(self, context, xp, xn, y1, y2):
        context.set_line_width(2.4)
        context.set_source_rgb(0.78, 0.24, 0.20)
        context.move_to(xp, y1)
        context.line_to(xp, y2)
        context.stroke()
        context.set_source_rgb(0.15, 0.38, 0.72)
        context.move_to(xn, y1)
        context.line_to(xn, y2)
        context.stroke()
        self.capacitor(context, xp, xn, y1 + 26)
        self.capacitor(context, xp, xn, y1 + 50)
        self.text(context, xp - 3, y1 - 14, "+", 10, bold=True, color=(0.78, 0.24, 0.20), anchor="center")
        self.text(context, xn + 3, y1 - 14, "−", 10, bold=True, color=(0.15, 0.38, 0.72), anchor="center")

    def generator(self, context, cx, cy, radius):
        # stator ring with three coil groups
        context.set_source_rgb(0.965, 0.975, 0.988)
        context.arc(cx, cy, radius, 0, 2 * math.pi)
        context.fill_preserve()
        context.set_line_width(1.6)
        context.set_source_rgb(0.58, 0.66, 0.76)
        context.stroke()
        context.set_line_width(3)
        for index, color in enumerate(self.PHASE):
            start = math.radians(150 + index * 40)
            context.set_source_rgb(*color)
            context.arc(cx, cy, radius - 9, start, start + 0.5)
            context.stroke()
            context.arc(cx, cy, radius - 17, start + 0.12, start + 0.40)
            context.stroke()
        # rotor with winding bars
        context.set_source_rgb(0.988, 0.925, 0.847)
        context.arc(cx, cy, radius - 26, 0, 2 * math.pi)
        context.fill_preserve()
        context.set_line_width(1.3)
        context.set_source_rgb(0.76, 0.55, 0.28)
        context.stroke()
        context.set_line_width(2)
        context.set_source_rgb(0.66, 0.42, 0.16)
        for offset in (-9, 0, 9):
            context.move_to(cx + offset - 3, cy - (radius - 34))
            context.line_to(cx + offset - 3, cy + (radius - 34))
            context.move_to(cx + offset + 3, cy - (radius - 34))
            context.line_to(cx + offset + 3, cy + (radius - 34))
        context.stroke()
        # shaft
        context.set_line_width(5)
        context.set_source_rgb(0.55, 0.60, 0.68)
        context.move_to(cx + radius - 4, cy)
        context.line_to(cx + radius + 36, cy)
        context.stroke()
        # three slip rings on the shaft
        for index in range(3):
            x = cx + radius + 12 + index * 9
            context.set_line_width(2)
            context.set_source_rgb(0.42, 0.47, 0.55)
            context.move_to(x, cy - 7)
            context.line_to(x, cy + 7)
            context.stroke()
            context.set_line_width(1)
            context.arc(x, cy - 9, 2.2, 0, 2 * math.pi)
            context.stroke()
        # brush feeding the rings
        context.set_source_rgb(0.30, 0.34, 0.40)
        context.rectangle(cx + radius + 18, cy + 14, 16, 6)
        context.fill()

'''

SCENE = r'''    def scene(self, context):
        # ---- geometry ---------------------------------------------------
        ys_up = (96, 106, 116)          # 并网支路 (定子)
        ys_mid = (176, 186, 196)        # 电网进线
        ys_down = (256, 266, 276)       # 主接触器支路 (转子)
        split_x = 148

        self.text(context, 400, 8, "双馈变流器调试界面", 16, bold=True, anchor="center")
        self.text(context, 400, 30, "网侧功率单元 AFE  ·  机侧功率单元 INU", 10,
                  color=self.MUTED, anchor="center")

        # ---- 电网 -------------------------------------------------------
        context.set_line_width(2)
        context.set_source_rgb(*self.LINE)
        for dx in (18, 26, 34):
            context.move_to(dx, 192)
            context.line_to(dx, 180)
        context.stroke()
        self.text(context, 26, 200, "电网", 11, bold=True, anchor="center")
        self.phase_bus(context, 40, 78, ys_mid)

        # ---- 框架断路器：电网进来的第一只断路器 -------------------------
        breaker = self.lamp_any(["框断状态位", "框断状态"], ("框断",))
        self.pole_switch(context, 78, ys_mid, bool(breaker), breaker=True)
        self.text(context, 64, 148, "框架断路器", 10, bold=True)
        self.lamp_dot(context, 70, 208, breaker, radius=4)
        self.text(context, 80, 212, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  9, color=self.MUTED)
        self.phase_bus(context, 104, split_x, ys_mid)

        # ---- 母线分成两路 ------------------------------------------------
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_up[index])), color)
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_down[index])), color)
        self.phase_bus(context, split_x, 188, ys_up)
        self.phase_bus(context, split_x, 188, ys_down)

        # ---- 并网接触器 -> 定子 ------------------------------------------
        closed = self.lamp_any(["io_feedback", "StatorBrkOnFlag"], ("并网",))
        self.pole_switch(context, 188, ys_up, bool(closed))
        self.text(context, 188, 72, "并网接触器", 10, bold=True)
        self.lamp_dot(context, 224, 96, closed, radius=4)
        self.text(context, 233, 100, "—" if closed is None else ("闭合" if closed else "断开"),
                  9, color=self.MUTED)
        self.phase_bus(context, 214, 552, ys_up)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((552 + index * 8, ys_up[index]),
                                      (552 + index * 8, 152 + index * 8),
                                      (598, 152 + index * 8)), color)

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 300, 30, 132, "定子电压", self.brief(stator_u), stator_unit)

        # ---- 主接触器 -> 网侧功率单元 ------------------------------------
        main = self.lamp_any(["主接触器状态位", "主接触器状态"], ("主接触器",))
        self.pole_switch(context, 188, ys_down, bool(main))
        self.text(context, 188, 232, "主接触器", 10, bold=True)
        self.lamp_dot(context, 224, 256, main, radius=4)
        self.text(context, 233, 260, "—" if main is None else ("闭合" if main else "断开"),
                  9, color=self.MUTED)
        self.phase_bus(context, 214, 250, ys_down)

        self.block(context, 250, 222, 108, 88, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 430, 222, 108, 88, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))

        # ---- 直流母线 ----------------------------------------------------
        self.dc_bus(context, 378, 410, 232, 300)
        self.text(context, 394, 208, "直流母线", 10, bold=True, anchor="center")
        self.phase_line(context, ((358, 250), (378, 250)), self.PHASE[2], 2)
        self.phase_line(context, ((358, 276), (378, 276)), self.PHASE[2], 2)
        self.phase_line(context, ((410, 250), (430, 250)), self.PHASE[0], 2)
        self.phase_line(context, ((410, 276), (430, 276)), self.PHASE[0], 2)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 330, 134, 128, "直流母线电压", self.brief(udc), udc_unit)

        # ---- 机侧功率单元 -> 滑环 -> 转子 --------------------------------
        self.phase_bus(context, 538, 560, ys_down)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((560 + index * 6, ys_down[index]),
                                      (560 + index * 6, 330 + index * 6),
                                      (760 + index * 6, 330 + index * 6),
                                      (760 + index * 6, 286 + index * 6),
                                      (724, 286 + index * 6),
                                      (724, 214)), color)

        # ---- 发电机 ------------------------------------------------------
        self.generator(context, 652, 168, 54)
        self.text(context, 652, 98, "定子", 9, color=self.MUTED, anchor="center")
        self.text(context, 640, 300, "转子", 9, color=self.MUTED, anchor="center")
        self.text(context, 736, 152, "滑环", 8, color=self.MUTED)
        speed, speed_unit, _item = self.value("inu", ["mpr_zhuansu"], ("转速",))
        self.chip(context, 688, 60, 96, "转速", self.brief(speed), speed_unit)

        # ---- 电网侧数值 --------------------------------------------------
        grid_u, grid_u_unit, _item = self.value("afe", ["npr_uglp_rms"], ("网侧", "电压"))
        power, power_unit, _item = self.value("inu", ["mpr_GridPower"], ("有功",))
        reactive, reactive_unit, _item = self.value("inu", ["mpr_GridRepower"], ("无功",))
        self.chip(context, 16, 56, 108, "电网电压", self.brief(grid_u), grid_u_unit)
        self.chip(context, 16, 196, 108, "有功功率", self.brief(power), power_unit)
        self.chip(context, 16, 240, 108, "无功功率", self.brief(reactive), reactive_unit)

        # ---- 两侧电流 ----------------------------------------------------
        afe_d, afe_d_unit, _item = self.value("afe", ["npr_ibdp_flt"], ("d轴",))
        afe_q, afe_q_unit, _item = self.value("afe", ["npr_ibqp_flt"], ("q轴",))
        inu_d, inu_d_unit, _item = self.value("inu", ["mpr_ibdp_flt"], ("d轴",))
        inu_q, inu_q_unit, _item = self.value("inu", ["mpr_ibqp_flt"], ("q轴",))
        self.chip(context, 250, 320, 64, "Id", self.brief(afe_d), afe_d_unit, height=40)
        self.chip(context, 320, 320, 64, "Iq", self.brief(afe_q), afe_q_unit, height=40)
        self.chip(context, 430, 320, 64, "Id", self.brief(inu_d), inu_d_unit, height=40)
        self.chip(context, 500, 320, 64, "Iq", self.brief(inu_q), inu_q_unit, height=40)

        # ---- 系统观测状态量 ----------------------------------------------
        self.card(context, 16, 372, 656, 176, "系统观测状态量", "每 0.7 秒刷新")
        sync = self.lamp_any(["tongbu_ok"], ("同步",))
        theta, theta_unit, _item = self.value("inu", ["mpr_errtheta"], ("相位差",))
        grid_state, _unit, _item = self.value("afe", ["npr_runstatus"], ("网侧", "状态"))
        machine_state, _unit, _item = self.value("inu", ["mpr_status"], ("机侧", "状态"))
        self.row(context, 34, 404, 290, "同步",
                 "—" if sync is None else ("已同步" if sync else "未同步"), lamp=sync)
        self.row(context, 34, 430, 290, "相位差", self.readout(theta, theta_unit))
        self.row(context, 34, 456, 290, "网侧状态", self.readout(grid_state))
        self.row(context, 34, 482, 290, "机侧状态", self.readout(machine_state))

        afe_hi, afe_unit, _item = self.value("afe", ["npr_temphigh"], ("网侧", "温度"))
        afe_lo, _unit, _item = self.value("afe", ["npr_templow"], ("网侧", "温度"))
        inu_hi, inu_unit, _item = self.value("inu", ["mpr_TempH"], ("机侧", "温度"))
        inu_lo, _unit, _item = self.value("inu", ["mpr_TempL"], ("机侧", "温度"))
        grid_f, grid_f_unit, _item = self.value("afe", ["npr_omegag"], ("网侧", "频率"))
        machine_f, machine_f_unit, _item = self.value("inu", ["mpr_omegag"], ("机侧", "频率"))
        self.row(context, 342, 404, 300, "网侧温度", self.pair(afe_hi, afe_lo, afe_unit))
        self.row(context, 342, 430, 300, "机侧温度", self.pair(inu_hi, inu_lo, inu_unit))
        self.row(context, 342, 456, 300, "网侧频率", self.readout(grid_f, grid_f_unit))
        self.row(context, 342, 482, 300, "机侧频率", self.readout(machine_f, machine_f_unit))
'''

SIDE = r'''    # -- side panel -------------------------------------------------------
    def build_side_panel(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.set_border_width(12)
        panel.pack_start(self.build_actions_card(), False, False, 0)
        power = card("功率控制", "给定值")
        self.side_values = {}
        self.side_values["转矩给定"] = self.side_row(power, "转矩给定")
        self.side_values["无功给定"] = self.side_row(power, "无功给定")
        panel.pack_start(power, False, False, 0)
        mode = card("控制方式", "本地 / 远程")
        self.side_values["控制方式"] = self.side_row(mode, "控制方式")
        panel.pack_start(mode, False, False, 0)
        info = Gtk.Label(xalign=0)
        info.set_line_wrap(True)
        info.get_style_context().add_class("hint")
        info.set_text("网关 {}　网侧 {}　机侧 {}".format(
            self.gateway,
            self.description_for("afe") if self.session_for("afe") else "—",
            self.description_for("inu") if self.session_for("inu") else "—"))
        panel.pack_start(info, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(panel)
        scroller.set_size_request(312, -1)
        return scroller

    def side_row(self, box, label):
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name = Gtk.Label(label=label, xalign=0)
        name.get_style_context().add_class("hint")
        value = Gtk.Label(label="—", xalign=1)
        value.get_style_context().add_class("value")
        line.pack_start(name, False, False, 0)
        line.pack_end(value, True, True, 0)
        box.pack_start(line, False, False, 0)
        return value

    def update_side_values(self):
        if not getattr(self, "side_values", None):
            return
        wanted = (("转矩给定", "inu", ["mpr_torque_ref"], ("转矩", "给定")),
                  ("无功给定", "inu", ["Q_given", "Q_givenMonitor"], ("无功", "给定")),
                  ("控制方式", "inu", ["ParTQControlMode"], ("控制", "方式")))
        for label, kind, names, keywords in wanted:
            value, unit, _item = self.diagram.value(kind, names, keywords)
            widget = self.side_values.get(label)
            if widget is None:
                continue
            if label == "控制方式":
                text = "—" if value is None else ("本地控制" if int(round(value)) == 0 else "远程控制")
            else:
                text = self.diagram.readout(value, unit)
            if widget.get_text() != text:
                widget.set_text(text)

    def build_actions_card(self):
        """The original 手动操作 buttons, grouped by the device they command."""
        box = card("手动操作", "原版按钮")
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
            tag = Gtk.Label(label=self.description_for(device), xalign=0)
            tag.get_style_context().add_class("hint")
            box.pack_start(tag, False, False, 2)
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_max_children_per_line(2)
            flow.set_column_spacing(6)
            flow.set_row_spacing(6)
            for item in groups[device]:
                text = item.get("text") or item.get("name", "")
                button = Gtk.Button(label=text)
                button.get_style_context().add_class("action")
                button.set_tooltip_text("下发“{}”；首次使用需要先校准命令帧".format(text))
                button.connect("clicked", lambda _b, it=item: self.run_command(it))
                flow.add(button)
            box.pack_start(flow, False, False, 0)
            calibrate = Gtk.Button(label="命令帧…")
            calibrate.set_relief(Gtk.ReliefStyle.NONE)
            calibrate.get_style_context().add_class("action")
            calibrate.set_tooltip_text("用一帧原版程序的命令报文校准 {} 的命令帧格式".format(device))
            calibrate.connect("clicked", lambda _b, d=device: self.open_frame_dialog(d))
            box.pack_start(calibrate, False, False, 0)
        return box
'''


def main():
    source = PATH.read_text(encoding="utf-8")

    # ---- diagram helpers: replace generator and insert new ones
    start = source.index("    def generator(self, context, cx, cy, radius):")
    end = source.index("    # -- scene ---", start)
    source = source[:start] + HELPERS + source[end:]

    # ---- scene
    start = source.index("    def scene(self, context):")
    end = source.index("class SchematicView(Gtk.ScrolledWindow):")
    source = source[:start] + SCENE + "\n\n" + source[end:]

    # ---- canvas size
    source = source.replace("        self.area.set_size_request(760, 420)",
                            "        self.area.set_size_request(800, 560)")
    source = source.replace("DIAGRAM_WIDTH = 1040\nDIAGRAM_HEIGHT = 600",
                            "DIAGRAM_WIDTH = 800\nDIAGRAM_HEIGHT = 560")

    # ---- debug window: side panel instead of bottom action bar
    old = """        self.diagram_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.diagram_page.pack_start(self.diagram, True, True, 0)
        self.diagram_page.pack_start(self.build_actions(), False, False, 0)"""
    new = """        self.diagram_page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.diagram_page.pack_start(self.diagram, True, True, 0)
        self.diagram_page.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL),
                                     False, False, 0)
        self.diagram_page.pack_start(self.build_side_panel(), False, False, 0)"""
    assert old in source
    source = source.replace(old, new, 1)

    # ---- replace build_actions() with the side panel helpers
    start = source.index("    # -- commands ---------------------------------------------------------\n    def build_actions(self):")
    end = source.index("    def open_frame_dialog(self, device):")
    source = source[:start] + SIDE + "\n" + source[end:]

    # ---- update side values from refresh()
    old = """        self.clock.set_text(time.strftime("%H:%M:%S"))"""
    new = """        self.clock.set_text(time.strftime("%H:%M:%S"))
        self.update_side_values()"""
    assert old in source
    source = source.replace(old, new, 1)

    # ---- window size
    source = source.replace('MdiChild.__init__(self, app.desktop, title, 1000, 660)',
                            'MdiChild.__init__(self, app.desktop, title, 1120, 700)')
    PATH.write_text(source, encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
