#!/usr/bin/env python3
"""Final diagram stage: every tag inside the canvas (one-off patch)."""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent.parent / "observer_ui.py"

SCENE = r'''    def scene(self, context):
        # ---- geometry ---------------------------------------------------
        ys_up = (72, 82, 92)            # 并网支路 (定子)
        ys_mid = (126, 136, 146)        # 电网进线
        ys_down = (198, 208, 218)       # 主接触器支路 (转子)
        split_x = 158

        self.text(context, 330, 6, "双馈变流器调试界面", 15, bold=True, anchor="center")
        self.text(context, 330, 26, "网侧功率单元 AFE  ·  机侧功率单元 INU", 9,
                  color=self.MUTED, anchor="center")

        # ---- 电网 -------------------------------------------------------
        context.set_line_width(2)
        context.set_source_rgb(*self.LINE)
        for dx in (14, 22, 30):
            context.move_to(dx, 142)
            context.line_to(dx, 130)
        context.stroke()
        self.text(context, 22, 150, "电网", 10, bold=True, anchor="center")
        self.phase_bus(context, 34, 110, ys_mid)

        # ---- 框架断路器：电网进来的第一只断路器 -------------------------
        breaker = self.lamp_any(["框断状态位", "框断状态"], ("框断",))
        self.pole_switch(context, 110, ys_mid, bool(breaker), breaker=True)
        self.text(context, 102, 96, "框架断路器", 9, bold=True)
        self.lamp_dot(context, 106, 160, breaker, radius=3.5)
        self.text(context, 115, 164, "—" if breaker is None else ("闭合" if breaker else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 136, split_x, ys_mid)

        # ---- 母线分成两路 ------------------------------------------------
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_up[index])), color)
            self.phase_line(context, ((split_x, ys_mid[index]), (split_x, ys_down[index])), color)
        self.phase_bus(context, split_x, 200, ys_up)
        self.phase_bus(context, split_x, 200, ys_down)

        # ---- 并网接触器 -> 定子 ------------------------------------------
        closed = self.lamp_any(["io_feedback", "StatorBrkOnFlag"], ("并网",))
        self.pole_switch(context, 200, ys_up, bool(closed))
        self.text(context, 198, 52, "并网接触器", 9, bold=True)
        self.lamp_dot(context, 234, 72, closed, radius=3.5)
        self.text(context, 242, 76, "—" if closed is None else ("闭合" if closed else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 226, 470, ys_up)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((470 + index * 6, ys_up[index]),
                                      (470 + index * 6, 108 + index * 6),
                                      (498, 108 + index * 6)), color)

        stator_u, stator_unit, _item = self.value("inu", ["mpr_ugqp_flt"], ("定子", "电压"))
        self.chip(context, 330, 34, 104, "定子电压", self.brief(stator_u), stator_unit, height=38)

        # ---- 主接触器 -> 网侧功率单元 ------------------------------------
        main = self.lamp_any(["主接触器状态位", "主接触器状态"], ("主接触器",))
        self.pole_switch(context, 200, ys_down, bool(main))
        self.text(context, 198, 178, "主接触器", 9, bold=True)
        self.lamp_dot(context, 234, 198, main, radius=3.5)
        self.text(context, 242, 202, "—" if main is None else ("闭合" if main else "断开"),
                  8, color=self.MUTED)
        self.phase_bus(context, 226, 254, ys_down)

        self.block(context, 254, 164, 96, 82, "网侧功率单元 AFE", "afe",
                   ["NPR_Fault_Word"], ("网侧", "故障"))
        self.block(context, 396, 164, 96, 82, "机侧功率单元 INU", "inu",
                   ["mpr_SystemFault"], ("机侧", "故障"))

        # ---- 直流母线 ----------------------------------------------------
        self.dc_bus(context, 362, 390, 172, 238)
        self.text(context, 376, 152, "直流母线", 9, bold=True, anchor="center")
        self.phase_line(context, ((350, 192), (362, 192)), self.PHASE[2], 2)
        self.phase_line(context, ((350, 216), (362, 216)), self.PHASE[2], 2)
        self.phase_line(context, ((390, 192), (396, 192)), self.PHASE[0], 2)
        self.phase_line(context, ((390, 216), (396, 216)), self.PHASE[0], 2)

        udc, udc_unit, _item = self.value("afe", ["npr_udc_sample"], ("母线", "电压"))
        self.chip(context, 340, 110, 112, "直流母线电压", self.brief(udc), udc_unit, height=38)

        # ---- 机侧功率单元 -> 滑环 -> 转子 --------------------------------
        self.phase_bus(context, 492, 510, ys_down)
        for index, color in enumerate(self.PHASE):
            self.phase_line(context, ((510 + index * 5, ys_down[index]),
                                      (510 + index * 5, 268 + index * 5),
                                      (626 + index * 5, 268 + index * 5),
                                      (626 + index * 5, 232 + index * 5),
                                      (592, 232 + index * 5),
                                      (592, 190)), color)

        # ---- 发电机 ------------------------------------------------------
        self.generator(context, 540, 118, 36)
        self.text(context, 540, 70, "定子", 8, color=self.MUTED, anchor="center")
        self.text(context, 530, 210, "转子", 8, color=self.MUTED, anchor="center")
        self.text(context, 604, 150, "滑环", 7, color=self.MUTED)
        speed, speed_unit, _item = self.value("inu", ["mpr_zhuansu"], ("转速",))
        self.chip(context, 548, 18, 84, "转速", self.brief(speed), speed_unit, height=38)

        # ---- 电网侧数值 --------------------------------------------------
        grid_u, grid_u_unit, _item = self.value("afe", ["npr_uglp_rms"], ("网侧", "电压"))
        power, power_unit, _item = self.value("inu", ["mpr_GridPower"], ("有功",))
        reactive, reactive_unit, _item = self.value("inu", ["mpr_GridRepower"], ("无功",))
        self.chip(context, 12, 122, 86, "电网电压", self.brief(grid_u), grid_u_unit, height=38)
        self.chip(context, 12, 168, 86, "有功功率", self.brief(power), power_unit, height=38)
        self.chip(context, 12, 214, 86, "无功功率", self.brief(reactive), reactive_unit, height=38)

        # ---- 两侧电流 ----------------------------------------------------
        afe_d, afe_d_unit, _item = self.value("afe", ["npr_ibdp_flt"], ("d轴",))
        afe_q, afe_q_unit, _item = self.value("afe", ["npr_ibqp_flt"], ("q轴",))
        inu_d, inu_d_unit, _item = self.value("inu", ["mpr_ibdp_flt"], ("d轴",))
        inu_q, inu_q_unit, _item = self.value("inu", ["mpr_ibqp_flt"], ("q轴",))
        self.chip(context, 254, 254, 46, "Id", self.brief(afe_d), afe_d_unit, height=36)
        self.chip(context, 304, 254, 46, "Iq", self.brief(afe_q), afe_q_unit, height=36)
        self.chip(context, 396, 254, 46, "Id", self.brief(inu_d), inu_d_unit, height=36)
        self.chip(context, 446, 254, 46, "Iq", self.brief(inu_q), inu_q_unit, height=36)

        # ---- 系统观测状态量 ----------------------------------------------
        self.card(context, 12, 316, 628, 178, "系统观测状态量", "每 0.7 秒刷新")
        sync = self.lamp_any(["tongbu_ok"], ("同步",))
        theta, theta_unit, _item = self.value("inu", ["mpr_errtheta"], ("相位差",))
        grid_state, _unit, _item = self.value("afe", ["npr_runstatus"], ("网侧", "状态"))
        machine_state, _unit, _item = self.value("inu", ["mpr_status"], ("机侧", "状态"))
        self.row(context, 28, 348, 274, "同步",
                 "—" if sync is None else ("已同步" if sync else "未同步"), lamp=sync)
        self.row(context, 28, 374, 274, "相位差", self.readout(theta, theta_unit))
        self.row(context, 28, 400, 274, "网侧状态", self.readout(grid_state))
        self.row(context, 28, 426, 274, "机侧状态", self.readout(machine_state))

        afe_hi, afe_unit, _item = self.value("afe", ["npr_temphigh"], ("网侧", "温度"))
        afe_lo, _unit, _item = self.value("afe", ["npr_templow"], ("网侧", "温度"))
        inu_hi, inu_unit, _item = self.value("inu", ["mpr_TempH"], ("机侧", "温度"))
        inu_lo, _unit, _item = self.value("inu", ["mpr_TempL"], ("机侧", "温度"))
        grid_f, grid_f_unit, _item = self.value("afe", ["npr_omegag"], ("网侧", "频率"))
        machine_f, machine_f_unit, _item = self.value("inu", ["mpr_omegag"], ("机侧", "频率"))
        self.row(context, 310, 348, 314, "网侧温度", self.pair(afe_hi, afe_lo, afe_unit))
        self.row(context, 310, 374, 314, "机侧温度", self.pair(inu_hi, inu_lo, inu_unit))
        self.row(context, 310, 400, 314, "网侧频率", self.readout(grid_f, grid_f_unit))
        self.row(context, 310, 426, 314, "机侧频率", self.readout(machine_f, machine_f_unit))
'''


def main():
    source = PATH.read_text(encoding="utf-8")
    start = source.index("    def scene(self, context):")
    end = source.index("class SchematicView(Gtk.ScrolledWindow):")
    source = source[:start] + SCENE + "\n\n" + source[end:]
    source = source.replace("DIAGRAM_WIDTH = 652\nDIAGRAM_HEIGHT = 506",
                            "DIAGRAM_WIDTH = 652\nDIAGRAM_HEIGHT = 502")
    source = source.replace("        self.area.set_size_request(652, 506)",
                            "        self.area.set_size_request(652, 502)")
    PATH.write_text(source, encoding="utf-8")
    print("patched", PATH)


if __name__ == "__main__":
    main()
