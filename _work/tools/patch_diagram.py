#!/usr/bin/env python3
"""Replace the diagram chip and scene in observer_ui.py (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

CHIP = '''    def text_width(self, context, value, size=12, bold=False):
        layout = PangoCairo.create_layout(context)
        font = Pango.FontDescription()
        font.set_family("Sans")
        font.set_size(int(round(size * Pango.SCALE)))
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_text(str(value), -1)
        return layout.get_pixel_size()[0]

    def fit_size(self, context, value, size, width, bold=True):
        """Largest of four sizes that keeps the value inside the box."""
        for candidate in (size, size - 1, size - 2, size - 3):
            if self.text_width(context, value, candidate, bold) <= width:
                return candidate
        return size - 4

    def ellipsis(self, context, value, size, width, bold=False):
        text = str(value)
        while text and self.text_width(context, text + "…", size, bold) > width:
            text = text[:-1]
        return text + "…" if text else ""

    def chip(self, context, x, y, width, label, value, unit="", alert=False, height=44):
        """A value box: the unit rides on the label line, the value gets its own."""
        self.round_rect(context, x, y, width, height, 6)
        context.set_source_rgb(1, 1, 1)
        context.fill_preserve()
        context.set_line_width(1)
        context.set_source_rgb(*(self.RED if alert else self.BORDER))
        context.stroke()
        unit_width = 0
        if unit:
            unit_width = self.text_width(context, unit, 9) + 8
            self.text(context, x + width - 8, y + 5, unit, 9, color=self.MUTED, anchor="end")
        label_width = width - 18 - unit_width
        if self.text_width(context, label, 9) > label_width:
            label = self.ellipsis(context, label, 9, max(16, label_width))
        self.text(context, x + 9, y + 5, label, 9, color=self.MUTED)
        size = self.fit_size(context, value, 15, width - 18)
        self.text(context, x + 9, y + 20, value, size, bold=True,
                  color=(self.RED if alert else self.INK))

'''

SCENE = '''    def scene(self, context):
        stator_y, rotor_y = 110, 352
        split_x = 200
        gen_x, gen_y, gen_r = 806, 208, 60

        # 电网 -> 框架断路器 -> 母线，母线上再分成定子、转子两路
        self.ac_source(context, 56, rotor_y, 16)
        self.text(context, 56, rotor_y + 30, "电网", 12, bold=True, anchor="center")
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(72, rotor_y)
        context.line_to(122, rotor_y)
        context.stroke()

        breaker = self.lamp_any(["框断状态位", "框断状态"], ("框断",))
        self.switch(context, 122, 176, rotor_y, bool(breaker), breaker=True)
        self.text(context, 122, rotor_y - 38, "框架断路器", 10, bold=True)
        self.lamp_dot(context, 124, rotor_y + 25, breaker, radius=4.5)
        self.text(context, 133, rotor_y + 30,
                  "—" if breaker is None else ("闭合" if breaker else "断开"),
                  10, color=self.MUTED)

        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(176, rotor_y)
        context.line_to(split_x, rotor_y)
        context.move_to(split_x, stator_y)
        context.line_to(split_x, rotor_y)
        context.stroke()

        # 上支路：并网接触器 -> 定子
        closed = self.lamp_any(["io_feedback", "StatorBrkOnFlag"], ("并网",))
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(split_x, stator_y)
        context.line_to(252, stator_y)
        context.stroke()
        self.switch(context, 252, 302, stator_y, bool(closed))
        self.text(context, 252, stator_y - 30, "并网接触器", 10, bold=True)
        self.lamp_dot(context, 314, stator_y, closed, radius=4.5)
        self.text(context, 323, stator_y + 5,
                  "—" if closed is None else ("闭合" if closed else "断开"),
                  10, color=self.MUTED)
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(302, stator_y)
        context.line_to(gen_x, stator_y)
        context.line_to(gen_x, gen_y - gen_r)
        context.stroke()

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 420, 52, 156, "定子电压", self.brief(stator_u), stator_unit)

        # 下支路：主接触器 -> 网侧功率单元 -> 直流母线 -> 机侧功率单元 -> 转子
        main = self.lamp_any(["主接触器状态位", "主接触器状态"], ("主接触器",))
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(split_x, rotor_y)
        context.line_to(252, rotor_y)
        context.stroke()
        self.switch(context, 252, 302, rotor_y, bool(main))
        self.text(context, 252, rotor_y - 38, "主接触器", 10, bold=True)
        self.lamp_dot(context, 314, rotor_y, main, radius=4.5)
        self.text(context, 323, rotor_y + 5,
                  "—" if main is None else ("闭合" if main else "断开"),
                  10, color=self.MUTED)
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(302, rotor_y)
        context.line_to(352, rotor_y)
        context.stroke()

        self.block(context, 352, rotor_y - 48, 168, 96, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 578, rotor_y - 48, 168, 96, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))

        # 直流母线
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(520, rotor_y)
        context.line_to(540, rotor_y)
        context.move_to(556, rotor_y)
        context.line_to(578, rotor_y)
        context.stroke()
        context.set_line_width(3)
        context.move_to(540, rotor_y - 16)
        context.line_to(540, rotor_y + 16)
        context.move_to(556, rotor_y - 16)
        context.line_to(556, rotor_y + 16)
        context.stroke()
        self.text(context, 548, rotor_y - 30, "直流母线", 9, bold=True, anchor="center")

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 478, 240, 150, "直流母线电压", self.brief(udc), udc_unit)

        # 转子回到发电机
        context.set_line_width(2.2)
        context.set_source_rgb(*self.LINE)
        context.move_to(746, rotor_y)
        context.line_to(gen_x, rotor_y)
        context.line_to(gen_x, gen_y + gen_r)
        context.stroke()

        # 发电机
        self.generator(context, gen_x, gen_y, gen_r)
        self.text(context, gen_x + 10, stator_y + 4, "定子", 9, color=self.MUTED)
        self.text(context, gen_x + 10, gen_y + gen_r + 10, "转子", 9, color=self.MUTED)
        speed, speed_unit, _item = self.value("inu", ["mpr_zhuansu"], ("转速",))
        self.chip(context, 884, 176, 132, "转速", self.brief(speed), speed_unit)

        # 电网侧数值
        grid_u, grid_u_unit, _item = self.value("afe", ["npr_uglp_rms"], ("网侧", "电压"))
        power, power_unit, _item = self.value("inu", ["mpr_GridPower"], ("有功",))
        reactive, reactive_unit, _item = self.value("inu", ["mpr_GridRepower"], ("无功",))
        self.chip(context, 20, 150, 120, "电网电压", self.brief(grid_u), grid_u_unit)
        self.chip(context, 20, 202, 120, "有功功率", self.brief(power), power_unit)
        self.chip(context, 20, 254, 120, "无功功率", self.brief(reactive), reactive_unit)

        # 两侧电流
        afe_d, afe_d_unit, _item = self.value("afe", ["npr_ibdp_flt"], ("d轴",))
        afe_q, afe_q_unit, _item = self.value("afe", ["npr_ibqp_flt"], ("q轴",))
        inu_d, inu_d_unit, _item = self.value("inu", ["mpr_ibdp_flt"], ("d轴",))
        inu_q, inu_q_unit, _item = self.value("inu", ["mpr_ibqp_flt"], ("q轴",))
        self.chip(context, 352, 408, 82, "Id", self.brief(afe_d), afe_d_unit, height=42)
        self.chip(context, 440, 408, 82, "Iq", self.brief(afe_q), afe_q_unit, height=42)
        self.chip(context, 578, 408, 82, "Id", self.brief(inu_d), inu_d_unit, height=42)
        self.chip(context, 666, 408, 82, "Iq", self.brief(inu_q), inu_q_unit, height=42)

        # 系统观测状态量
        self.card(context, 24, 458, 520, 132, "系统观测状态量", "每 0.7 秒刷新")
        sync = self.lamp_any(["tongbu_ok"], ("同步",))
        theta, theta_unit, _item = self.value("inu", ["mpr_errtheta"], ("相位差",))
        grid_state, _unit, _item = self.value("afe", ["npr_runstatus"], ("网侧", "状态"))
        machine_state, _unit, _item = self.value("inu", ["mpr_status"], ("机侧", "状态"))
        self.row(context, 40, 494, 228, "同步",
                 "—" if sync is None else ("已同步" if sync else "未同步"), lamp=sync)
        self.row(context, 40, 520, 228, "相位差", self.readout(theta, theta_unit))
        self.row(context, 40, 546, 228, "网侧状态", self.readout(grid_state))
        self.row(context, 40, 572, 228, "机侧状态", self.readout(machine_state))

        afe_hi, afe_unit, _item = self.value("afe", ["npr_temphigh"], ("网侧", "温度"))
        afe_lo, _unit, _item = self.value("afe", ["npr_templow"], ("网侧", "温度"))
        inu_hi, inu_unit, _item = self.value("inu", ["mpr_TempH"], ("机侧", "温度"))
        inu_lo, _unit, _item = self.value("inu", ["mpr_TempL"], ("机侧", "温度"))
        grid_f, grid_f_unit, _item = self.value("afe", ["npr_omegag"], ("网侧", "频率"))
        machine_f, machine_f_unit, _item = self.value("inu", ["mpr_omegag"], ("机侧", "频率"))
        self.row(context, 292, 494, 228, "网侧温度", self.pair(afe_hi, afe_lo, afe_unit))
        self.row(context, 292, 520, 228, "机侧温度", self.pair(inu_hi, inu_lo, inu_unit))
        self.row(context, 292, 546, 228, "网侧频率", self.readout(grid_f, grid_f_unit))
        self.row(context, 292, 572, 228, "机侧频率", self.readout(machine_f, machine_f_unit))

        # 功率控制
        self.card(context, 560, 458, 456, 62, "功率控制")
        torque, torque_unit, _item = self.value("inu", ["mpr_torque_ref"], ("转矩", "给定"))
        qref, qref_unit, _item = self.value("inu", ["Q_given", "Q_givenMonitor"], ("无功", "给定"))
        mode, _unit, _item = self.value("inu", ["ParTQControlMode"], ("控制", "方式"))
        self.row(context, 576, 516, 134, "转矩给定", self.readout(torque, torque_unit))
        self.row(context, 726, 516, 134, "无功给定", self.readout(qref, qref_unit))
        if mode is None:
            mode_text = "—"
        else:
            mode_text = "本地控制" if int(round(mode)) == 0 else "远程控制"
        self.row(context, 876, 516, 124, "控制方式", mode_text)

        # 设备信息只占一行
        self.card(context, 560, 528, 456, 58, "设备信息", "只读")
        self.text(context, 576, 566,
                  "网关 {}　网侧 {}　机侧 {}".format(
                      self.window.gateway,
                      self._device("afe") or "—",
                      self._device("inu") or "—"),
                  9, color=self.MUTED)
'''


def main():
    source = PATH.read_text(encoding="utf-8")

    start = source.index("    def chip(self, context")
    end = source.index("    def card(self, context")
    source = source[:start] + CHIP + source[end:]

    start = source.index("    def scene(self, context):")
    end = source.index("class SchematicView(Gtk.ScrolledWindow):")
    source = source[:start] + SCENE + "\n\n" + source[end:]

    old = "        context.line_to(cx + radius + 24, cy)"
    new = "        context.line_to(cx + radius + 10, cy)"
    if old in source:
        source = source.replace(old, new)
    PATH.write_text(source, encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
